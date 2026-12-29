"""Keep RotorHazard's settings on the same RaceLink group.

RotorHazard stores the number of a group: in the options of this plugin and in
the event actions. RaceLink_Host gives groups other numbers when the operator
applies a new order or closes gaps. The previous group list tells which group a
stored number stood for, so the settings move along. A setting whose group is
deleted ends up with no group, never with another one or with all of them.

The setting remembers which group it had. When the group is there again, for
example because the configuration was loaded again, the setting gets it back,
unless the operator has chosen another one in the meantime.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from eventmanager import Evt

logger = logging.getLogger(__name__)

# Stored in place of a number. Not an empty text: RotorHazard's page takes that
# for "not set" and shows the first group of the list.
NO_GROUP = "none"

OPT_QUICKSET_GROUP = "rl_quickset_group"
OPT_ASSIGN_GROUP = "rl_assignToGroup"
OPT_START_GROUP = "rl_fx_start_group"
# Option -> value without a group, what that means for the operator, and what
# it means when the group is back.
_OPTIONS = {
    OPT_QUICKSET_GROUP: (
        NO_GROUP,
        "the quickset has no group",
        "the quickset uses it again",
    ),
    OPT_ASSIGN_GROUP: (
        0,
        "discovered devices go to a new group",
        "discovered devices go to it again",
    ),
    OPT_START_GROUP: (
        0,
        "the start/finish tint is off",
        "the start/finish tint uses it again",
    ),
}
# The groups that were lost, as {<setting>: {"id": ..., "name": ...}}. The
# options share one entry of this name, an event action carries its own.
LOST_GROUPS = "rl_lost_groups"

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


def _uid(group: Any) -> str | None:
    """Read what tells a group from all others. An older RaceLink_Host has none."""
    return getattr(group, "uid", None)


def _is_reload(previous: list[Any], now: list[Any]) -> bool:
    """Tell a loaded configuration, in which all group objects are new."""
    known = {id(group) for group in now}
    return bool(previous) and not any(id(group) in known for group in previous)


def _by_name(
    name: str, now: list[Any], number: int | None, taken: set[Any]
) -> int | None:
    """Find a group in a loaded configuration that does not have its id."""
    same_name = [
        n
        for n, g in enumerate(now)
        if exists(g) and g.name == name and _uid(g) not in taken
    ]
    if number in same_name:
        return number
    return same_name[0] if len(same_name) == 1 else None


def number_changes(previous: list[Any], now: list[Any]) -> dict[int, int | None]:
    """Map old to new numbers where they differ, deleted groups to ``None``."""
    place = {id(group): number for number, group in enumerate(now)}
    place_of_uid = {_uid(g): n for n, g in enumerate(now) if exists(g) and _uid(g)}
    reloaded = _is_reload(previous, now)
    # These groups are known by their id. None of them is another one renamed.
    taken = {_uid(group) for group in previous} - {None}
    changes: dict[int, int | None] = {}
    for number, group in enumerate(previous):
        if number == 0 or not exists(group):
            continue
        new = place.get(id(group), place_of_uid.get(_uid(group)))
        if new is None and reloaded:
            new = _by_name(group.name, now, number, taken)
        if new != number:
            changes[number] = new
    return changes


@dataclass
class _Step:
    """One change of the group list, and what it does to the settings."""

    previous: list[Any]
    now: list[Any]
    changes: dict[int, int | None] = field(init=False)
    # name of the group -> what has lost it, what has it again
    lost: dict[str, list[str]] = field(default_factory=dict)
    back: dict[str, list[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.changes = number_changes(self.previous, self.now)

    def _find(self, note: dict[str, Any]) -> int | None:
        for number, group in enumerate(self.now):
            if note.get("id") and exists(group) and _uid(group) == note["id"]:
                return number
        if _is_reload(self.previous, self.now):
            return _by_name(note.get("name", ""), self.now, None, set())
        return None

    def follow(
        self, value: Any, without: Any, note: dict[str, Any] | None, texts: tuple | None
    ) -> tuple[Any, dict[str, Any] | None]:
        """Return the new value of a setting and the group it has lost."""
        number = group_number(value)
        if number in self.changes:
            new = self.changes[number]
            if new is not None:
                return new, None
            group = self.previous[number]
            if texts:
                self.lost.setdefault(group.name, []).append(texts[0])
            return without, {"id": _uid(group), "name": group.name}
        if not note or str(value) != str(without):
            # Nothing was lost, or the operator has chosen a group since.
            return value, None
        new = self._find(note)
        if new is None:
            return value, note
        if texts:
            self.back.setdefault(self.now[new].name, []).append(texts[1])
        return new, None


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
        step = _Step(previous, self._known)
        self._follow_options(step)
        try:
            self._follow_event_actions(step)
        except Exception:
            logger.exception("RL: the event actions could not follow the groups")
            self._rhapi.ui.message_alert(
                "RaceLink groups have new numbers, but the event actions could not"
                " be updated. Check the groups they use."
            )
        for state, groups in (("gone", step.lost), ("back", step.back)):
            for name, effects in groups.items():
                message = f"RaceLink group {name} is {state}: {', '.join(effects)}."
                logger.warning(message)
                self._rhapi.ui.message_notify(message)

    def _follow_options(self, step: _Step) -> None:
        notes = _notes(self._rhapi.db.option(LOST_GROUPS, None))
        kept: dict[str, Any] = {}
        for option, (without, *texts) in _OPTIONS.items():
            value = self._rhapi.db.option(option, None)
            new, note = step.follow(value, without, notes.get(option), tuple(texts))
            if new != value:
                self._rhapi.db.option_set(option, new)
            if note:
                kept[option] = note
        if kept != notes:
            self._rhapi.db.option_set(LOST_GROUPS, json.dumps(kept))

    def _follow_event_actions(self, step: _Step) -> None:
        config = getattr(self._rhapi, "config", None)
        stored = config.get("USER", "actions") if config is not None else None
        if not stored or not (step.changes or LOST_GROUPS in stored):
            return
        actions = json.loads(stored)
        for action in actions:
            _follow_event_action(action, step)
        if actions == json.loads(stored):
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


def _follow_event_action(action: dict[str, Any], step: _Step) -> None:
    effect = action.get("effect")
    in_use = _ACTION_FIELD if effect == _ACTION_EFFECT else effect
    what = f'the event action for "{action.get("event")}"'
    texts = (f"{what} does nothing", f"{what} uses it again")
    notes = _notes(action.pop(LOST_GROUPS, None))
    kept: dict[str, Any] = {}
    # An action keeps the fields of the effects it had before.
    for name in [name for name in action if _names_a_group(name)]:
        value = action[name]
        new, note = step.follow(
            value, NO_GROUP, notes.get(name), texts if name == in_use else None
        )
        if new != value:
            action[name] = str(new)
        if note:
            kept[name] = note
    if kept:
        action[LOST_GROUPS] = kept


def _notes(stored: Any) -> dict[str, Any]:
    """Read the lost groups; anything else than that counts as none."""
    if isinstance(stored, str):
        try:
            stored = json.loads(stored)
        except ValueError:
            return {}
    if not isinstance(stored, dict):
        return {}
    return {k: note for k, note in stored.items() if isinstance(note, dict)}


def _names_a_group(field: str) -> bool:
    return field == _ACTION_FIELD or (
        field.startswith("rl_special_") and field.endswith("_group")
    )
