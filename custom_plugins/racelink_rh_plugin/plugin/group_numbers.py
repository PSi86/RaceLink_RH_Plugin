"""Keep RotorHazard's settings on the same RaceLink group.

RotorHazard stores the number of a group: in the options of this plugin and in
the event actions. RaceLink_Host gives groups other numbers when the operator
applies a new order or closes gaps. The previous group list tells which group a
stored number stood for, so the settings move along. A setting whose group is
deleted ends up with no group, never with another one or with all of them.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from eventmanager import Evt

logger = logging.getLogger(__name__)

# Stored in place of a number. Not an empty text: RotorHazard's page takes that
# for "not set" and shows the first group of the list.
NO_GROUP = "none"

OPT_QUICKSET_GROUP = "rl_quickset_group"
OPT_ASSIGN_GROUP = "rl_assignToGroup"
OPT_START_GROUP = "rl_fx_start_group"
# Option -> value without a group, and what that means for the operator.
_OPTIONS = {
    OPT_QUICKSET_GROUP: (NO_GROUP, "the quickset has no group"),
    OPT_ASSIGN_GROUP: (0, "discovered devices go to a new group"),
    OPT_START_GROUP: (0, "the start/finish tint is off"),
}

_ACTION_EFFECT = "gcaction"
_ACTION_FIELD = "rl_action_group"


def exists(group: Any) -> bool:
    """Tell a group from the gap a deleted one leaves in the list."""
    return not getattr(group, "deleted", False)


def group_number(value: Any) -> int | None:
    """Read a stored group number; ``None`` if no group is chosen."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def number_changes(previous: list[Any], now: list[Any]) -> dict[int, int | None]:
    """Map old to new numbers where they differ, deleted groups to ``None``."""
    place = {id(group): number for number, group in enumerate(now)}
    # Loading a configuration replaces all group objects; then the name counts.
    reloaded = not any(id(group) in place for group in previous)
    changes: dict[int, int | None] = {}
    for number, group in enumerate(previous):
        if number == 0 or not exists(group):
            continue
        new = place.get(id(group))
        if new is None and reloaded:
            same_name = [
                n for n, g in enumerate(now) if exists(g) and g.name == group.name
            ]
            if number in same_name:
                new = number
            elif len(same_name) == 1:
                new = same_name[0]
        if new != number:
            changes[number] = new
    return changes


class GroupNumbers:
    """Watches the group list and corrects the stored numbers."""

    def __init__(self, controller: Any, rhapi: Any) -> None:
        """Store the controller and the RotorHazard API."""
        self._controller = controller
        self._rhapi = rhapi
        self._known: list[Any] = []

    def follow(self) -> None:
        """Compare the group list with the last one and move the settings along."""
        previous = self._known
        self._known = list(self._controller.group_repository.list())
        changes = number_changes(previous, self._known)
        if not changes:
            return
        # group number -> what has lost it
        lost: dict[int, list[str]] = {}
        self._follow_options(changes, lost)
        try:
            self._follow_event_actions(changes, lost)
        except Exception:
            logger.exception("RL: the event actions could not follow the groups")
            self._rhapi.ui.message_alert(
                "RaceLink groups have new numbers, but the event actions could not"
                " be updated. Check the groups they use."
            )
        for number, effects in lost.items():
            message = (
                f"RaceLink group {previous[number].name} is gone: {', '.join(effects)}."
            )
            logger.warning(message)
            self._rhapi.ui.message_notify(message)

    def _follow_options(
        self, changes: dict[int, int | None], lost: dict[int, list[str]]
    ) -> None:
        for option, (without, meaning) in _OPTIONS.items():
            number = group_number(self._rhapi.db.option(option, None))
            if number not in changes:
                continue
            new = changes[number]
            self._rhapi.db.option_set(option, without if new is None else new)
            if new is None:
                lost.setdefault(number, []).append(meaning)

    def _follow_event_actions(
        self, changes: dict[int, int | None], lost: dict[int, list[str]]
    ) -> None:
        config = getattr(self._rhapi, "config", None)
        stored = config.get("USER", "actions") if config is not None else None
        if not stored:
            return
        actions = json.loads(stored)
        changed = False
        for action in actions:
            effect = action.get("effect")
            in_use = _ACTION_FIELD if effect == _ACTION_EFFECT else effect
            # An action keeps the fields of the effects it had before.
            for field in [name for name in action if _names_a_group(name)]:
                number = group_number(action[field])
                if number not in changes:
                    continue
                new = changes[number]
                action[field] = NO_GROUP if new is None else str(new)
                changed = True
                if new is None and field == in_use:
                    lost.setdefault(number, []).append(
                        f'the event action for "{action.get("event")}" does nothing'
                    )
        if not changed:
            return
        value = json.dumps(actions)
        if config.set("USER", "actions", value) is False:
            msg = "RotorHazard did not save the event actions"
            raise RuntimeError(msg)
        # RotorHazard reads its list again on this event only.
        self._rhapi.events.trigger(
            Evt.CONFIG_SET, {"section": "USER", "key": "actions", "value": value}
        )
        # An open settings page saves its whole list with the next edit.
        self._rhapi.ui.socket_broadcast("event_actions", {"actions": value})


def _names_a_group(field: str) -> bool:
    return field == _ACTION_FIELD or (
        field.startswith("rl_special_") and field.endswith("_group")
    )
