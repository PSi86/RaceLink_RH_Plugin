# ruff: noqa: S101
"""Stored group numbers follow their group when the numbers change."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import pytest

from .test_track_effects import _Rig, _Ui
from .test_ui_scope_routing import _FakeGroup

EVERYONE, GATE_1, START, GATE_3 = range(4)


def _gap() -> _FakeGroup:
    group = _FakeGroup("(deleted)")
    group.deleted = True
    return group


class _Page(_Ui):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[tuple[str, Any]] = []

    def socket_broadcast(self, message: str, data: Any) -> None:
        self.sent.append((message, data))

    message_alert = _Ui.message_notify


class _ActionsRig(_Rig):
    """Adds RotorHazard's event actions, which live in its config file."""

    def __init__(self, *actions: dict[str, Any], **options: Any) -> None:
        super().__init__(**options)
        self.stored = json.dumps(list(actions))
        self.saves = True
        self.rhapi.ui = _Page()
        self.rhapi.events = MagicMock()
        self.rhapi.config = MagicMock()
        self.rhapi.config.get.side_effect = lambda *_key: self.stored
        self.rhapi.config.set.side_effect = self._set

    def _set(self, section: str, key: str, value: str) -> bool:
        assert (section, key) == ("USER", "actions")
        if self.saves:
            self.stored = value
        return self.saves

    @property
    def actions(self) -> list[dict[str, Any]]:
        return json.loads(self.stored)

    def options_of(self, field: str) -> list[Any]:
        return [o.value for o in self.rhapi.fields.fields[field].kwargs["options"]]


def _preset(group: str, **more: Any) -> dict[str, Any]:
    return {
        "event": "raceStage",
        "effect": "rl_special_rl_preset_group",
        "rl_special_rl_preset_group": group,
        **more,
    }


def test_settings_and_event_actions_follow_a_new_order() -> None:
    """The scenario of "Manage groups": Gate 1 is deleted, the gap closed."""
    rig = _ActionsRig(
        _preset("2", rl_action_group="3", rl_action_brightness="2"),
        {"event": "heatSet", "effect": "gcaction", "rl_action_group": "3"},
        rl_quickset_group="3",
        rl_assignToGroup="2",
        rl_fx_start_group="2",
    )
    everyone, _gate1, start, gate3 = rig.groups
    rig.change_groups([everyone, start, gate3])
    assert rig.actions == [
        _preset("1", rl_action_group="2", rl_action_brightness="2"),
        {"event": "heatSet", "effect": "gcaction", "rl_action_group": "2"},
    ]
    options = rig.rhapi.db.options
    assert options["rl_quickset_group"] == 2
    assert options["rl_assignToGroup"] == 1
    assert options["rl_fx_start_group"] == 1
    assert rig.rhapi.ui.messages == []


def test_rotorhazard_and_its_open_pages_get_the_changed_actions() -> None:
    """Without the event it goes on with the old list until the next start."""
    rig = _ActionsRig(_preset("3"))
    everyone, gate1, start, gate3 = rig.groups
    rig.change_groups([everyone, gate3, gate1, start])
    event, args = rig.rhapi.events.trigger.call_args.args
    assert event == "configSet"
    assert args == {"section": "USER", "key": "actions", "value": rig.stored}
    assert rig.rhapi.ui.sent == [("event_actions", {"actions": rig.stored})]


def test_a_deleted_group_leaves_its_settings_without_a_group() -> None:
    """Neither the group that comes next nor all groups may take its place."""
    rig = _ActionsRig(
        _preset("2"),
        {"event": "heatSet", "effect": "gcaction", "rl_action_group": "2"},
        _preset("3", rl_action_group="2"),
        rl_quickset_group="2",
        rl_assignToGroup="2",
        rl_fx_start_group="2",
    )
    everyone, gate1, _start, gate3 = rig.groups
    rig.change_groups([everyone, gate1, _gap(), gate3])
    assert [a.get("rl_special_rl_preset_group") for a in rig.actions] == [
        "none",
        None,
        "3",
    ]
    assert [a.get("rl_action_group") for a in rig.actions] == [None, "none", "none"]
    options = rig.rhapi.db.options
    assert options["rl_quickset_group"] == "none"
    assert options["rl_assignToGroup"] == 0
    assert options["rl_fx_start_group"] == 0
    (message,) = rig.rhapi.ui.messages
    assert "Start is gone" in message
    assert message.count("event action") == 2


def test_gaps_are_not_offered() -> None:
    """The entry for "no group" is there, so the page can show it."""
    rig = _ActionsRig()
    everyone, gate1, _start, gate3 = rig.groups
    rig.change_groups([everyone, gate1, _gap(), gate3])
    assert rig.options_of("rl_quickset_group") == [255, 1, 3, "none"]
    assert rig.options_of("rl_assignToGroup") == [0, 1, 3]
    assert rig.options_of("rl_fx_start_group") == [0, 1, 3]


def test_everything_else_stays_untouched() -> None:
    """All groups (255), other actions, and lists that did not change."""
    rig = _ActionsRig(
        _preset("255"),
        {"event": "raceStart", "effect": "rl_scene_action", "rl_action_scene": "2"},
        {"event": "heatSet", "effect": "rl_special_startblock_control_group"},
        {},
        rl_quickset_group="255",
    )
    before = rig.stored
    everyone, gate1, start, gate3 = rig.groups
    rig.change_groups([everyone, gate1, start, gate3])
    rig.change_groups([everyone, start, _gap(), gate3])
    rig.change_groups([everyone, start, _gap(), gate3, _FakeGroup("New")])
    assert rig.stored == before
    assert rig.rhapi.db.options["rl_quickset_group"] == "255"
    rig.rhapi.config.set.assert_not_called()


def test_two_groups_of_the_same_name() -> None:
    """The one that is left must not inherit the settings of the other."""
    rig = _ActionsRig(_preset("3"))
    everyone, gate1, start, _gate3 = rig.groups
    start.name = "Gate 3"
    rig.change_groups([everyone, gate1, start, _gap()])
    assert rig.actions == [_preset("none")]


def test_a_loaded_configuration_is_followed_by_name() -> None:
    """All group objects are new then, for example after restoring a backup."""
    rig = _ActionsRig(_preset("2"), _preset("3"), rl_fx_start_group="1")
    names = ["All WLED Nodes", "Gate 1", "Other", "Start"]
    rig.change_groups([_FakeGroup(n, int(n == names[0])) for n in names])
    assert rig.actions == [_preset("3"), _preset("none")]
    assert rig.rhapi.db.options["rl_fx_start_group"] == "1"


def test_actions_that_cannot_be_saved_are_reported() -> None:
    """They still have the old numbers, so the operator has to know."""
    rig = _ActionsRig(_preset("3"), rl_quickset_group="3")
    rig.saves = False
    everyone, gate1, start, gate3 = rig.groups
    rig.change_groups([everyone, gate3, gate1, start])
    assert rig.rhapi.db.options["rl_quickset_group"] == 1
    assert "could not" in rig.rhapi.ui.messages[0]


def test_without_a_config_api_the_options_still_follow() -> None:
    """RotorHazard versions before the config API."""
    rig = _ActionsRig(rl_quickset_group="3")
    del rig.rhapi.config
    everyone, gate1, start, gate3 = rig.groups
    rig.change_groups([everyone, gate3, gate1, start])
    assert rig.rhapi.db.options["rl_quickset_group"] == 1
    assert rig.rhapi.ui.messages == []


@pytest.mark.parametrize("fn_key", ["rl_preset", "startblock_control"])
def test_an_action_without_a_group_sends_nothing(fn_key: str) -> None:
    """Start block control without a target would go to all start blocks."""
    rig = _ActionsRig()
    for name in ("sendRlPreset", "sendStartblockControl", "sendRlPresetById"):
        setattr(rig.controller, name, MagicMock(name=name))
    rig.adapter.specialAction({f"rl_special_{fn_key}_group": "none"}, fn_key, "group")
    rig.controller.sendRlPreset.assert_not_called()
    rig.controller.sendStartblockControl.assert_not_called()
    assert "no group" in rig.rhapi.ui.messages[0]

    rig.adapter.specialAction({f"rl_special_{fn_key}_group": "2"}, fn_key, "group")
    calls = (
        rig.controller.sendRlPreset.call_args_list
        + rig.controller.sendStartblockControl.call_args_list
    )
    assert [c.kwargs["targetGroup"] for c in calls] == [2]


def test_group_action_and_quickset_without_a_group_send_nothing() -> None:
    """Both used to stop with an error that only the log showed."""
    rig = _ActionsRig(
        rl_quickset_group="none", rl_quickset_brightness="70", rl_quickset_preset="1"
    )
    rig.controller.sendRlPresetById = MagicMock()
    rig.adapter.groupSwitch({"rl_action_group": "none", "rl_action_preset": "1"})
    rig.adapter.groupSwitch({"manual": True})
    rig.controller.sendRlPresetById.assert_not_called()
    assert len(rig.rhapi.ui.messages) == 2
