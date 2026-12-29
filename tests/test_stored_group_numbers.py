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

    @property
    def present(self) -> list[Any]:
        return list(self.controller.group_repository.list())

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
    assert rig.actions[0]["rl_special_rl_preset_group"] == "none"


def test_a_loaded_configuration_is_followed_by_name() -> None:
    """All group objects are new then, for example after restoring a backup."""
    rig = _ActionsRig(_preset("2"), _preset("3"), rl_fx_start_group="1")
    names = ["All WLED Nodes", "Gate 1", "Other", "Start"]
    rig.change_groups([_FakeGroup(n, int(n == names[0])) for n in names])
    assert [a["rl_special_rl_preset_group"] for a in rig.actions] == ["3", "none"]
    assert rig.rhapi.db.options["rl_fx_start_group"] == "1"


def _group(name: str, uid: str | None) -> _FakeGroup:
    group = _FakeGroup(name, int(name == "All WLED Nodes"))
    if uid:
        group.uid = uid
    return group


def _loaded(*names: str, uids: str = "") -> list[_FakeGroup]:
    """Build the groups of a configuration that has just been loaded."""
    return [
        _group(name, f"{uids}{name}" if uids else None)
        for name in ("All WLED Nodes", *names)
    ]


_HOME = ("Gate 1", "Start", "Gate 3")


def _in_use(**more: Any) -> _ActionsRig:
    """All five places that store a group, each with "Start" or "Gate 3"."""
    rig = _ActionsRig(
        _preset("2", rl_action_group="3"),
        {"event": "heatSet", "effect": "gcaction", "rl_action_group": "2"},
        rl_quickset_group="3",
        rl_assignToGroup="2",
        rl_fx_start_group="2",
        **more,
    )
    rig.change_groups(_loaded(*_HOME, uids="home "))
    return rig


def _settings(rig: _ActionsRig) -> list[str]:
    options, (preset, colour) = rig.rhapi.db.options, rig.actions
    return [
        str(value)
        for value in (
            preset["rl_special_rl_preset_group"],
            preset["rl_action_group"],
            colour["rl_action_group"],
            options["rl_quickset_group"],
            options["rl_assignToGroup"],
            options["rl_fx_start_group"],
        )
    ]


_WITHOUT = ["none", "none", "none", "none", "0", "0"]


@pytest.mark.parametrize("uids", ["home ", ""])
@pytest.mark.parametrize("other", [(), ("Gate A", "Gate B", "Gate C")])
def test_settings_return_with_the_configuration(
    other: tuple[str, ...], uids: str
) -> None:
    """Start an empty or another configuration, then load the first again.

    A snapshot from before the groups had an id is recognised by their names.
    """
    rig = _in_use()
    before, stored = _settings(rig), rig.stored
    rig.change_groups(_loaded(*other, uids="other "))
    assert _settings(rig) == _WITHOUT
    rig.rhapi.ui.messages.clear()
    rig.change_groups(_loaded(*_HOME, uids=uids))
    assert _settings(rig) == before == ["2", "3", "2", "3", "2", "2"]
    assert rig.actions == json.loads(stored)
    messages = " ".join(rig.rhapi.ui.messages)
    assert "Start is back" in messages
    assert "Gate 3 is back" in messages
    assert rig.rhapi.ui.sent[-1] == ("event_actions", {"actions": rig.stored})


def test_a_returned_group_may_have_another_name_and_number() -> None:
    """The id counts. The group that has the old name now is another one."""
    rig = _in_use()
    rig.change_groups(_loaded())
    everyone = _loaded()[0]
    rig.change_groups(
        [
            everyone,
            _group("Start", "home Gate 1"),
            _group("Gate 3", "new"),
            _group("Podium", "home Start"),
        ]
    )
    assert _settings(rig)[0] == "3"
    assert rig.rhapi.db.options["rl_fx_start_group"] == 3


def test_settings_return_after_a_restart_of_rotorhazard() -> None:
    """Which group was lost is stored with the settings."""
    rig = _in_use()
    rig.change_groups(_loaded())
    restarted = _ActionsRig(*rig.actions, **rig.rhapi.db.options)
    assert _settings(restarted) == _WITHOUT
    restarted.change_groups(_loaded(*_HOME, uids="home "))
    assert _settings(restarted) == ["2", "3", "2", "3", "2", "2"]


def test_a_choice_made_in_between_stays() -> None:
    """Also after the group is back, and also when it is lost again."""
    rig = _in_use()
    rig.change_groups(_loaded("Gate A", uids="other "))
    actions = rig.actions
    actions[1]["rl_action_group"] = "1"
    rig.stored = json.dumps(actions)
    rig.rhapi.db.options["rl_fx_start_group"] = 1
    rig.change_groups([*rig.present, _group("Gate B", "other Gate B")])
    rig.change_groups([*rig.present, _group("Start", "home Start")])
    assert _settings(rig) == ["3", "none", "1", "none", "3", "1"]


def test_a_new_group_of_the_same_name_is_another_one() -> None:
    """Deleting a group and creating one of its name is not loading it."""
    rig = _in_use()
    everyone, gate1, _start, gate3 = rig.present
    rig.change_groups([everyone, gate1, _gap(), gate3])
    rig.change_groups([everyone, gate1, _gap(), gate3, _group("Start", "new")])
    assert rig.rhapi.db.options["rl_fx_start_group"] == 0
    assert rig.actions[0]["rl_special_rl_preset_group"] == "none"


def test_a_renamed_group_is_not_taken_for_another() -> None:
    """In the loaded state Gate 1 is called Start, and Start is not there."""
    rig = _in_use()
    everyone = _loaded()[0]
    rig.change_groups([everyone, _group("Start", "home Gate 1")])
    assert _settings(rig) == _WITHOUT


@pytest.mark.parametrize("stored", ["no json", "[1]", '{"rl_fx_start_group": 5}'])
def test_unreadable_notes_do_no_harm(stored: str) -> None:
    """They come from the database, which other versions write as well."""
    rig = _in_use(rl_lost_groups=stored)
    assert _settings(rig) == ["2", "3", "2", "3", "2", "2"]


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


@pytest.mark.parametrize("racing", [True, False])
def test_no_other_configuration_is_imported_during_a_race(*, racing: bool) -> None:
    """The import goes past the web page, which refuses it as well."""
    rig = _ActionsRig(rl_device_config="before")
    rig.controller.race_active = lambda: racing
    rig.controller.load_from_db = MagicMock()
    source = json.dumps({"rl_devices": [{"addr": "3C84279EBFE4", "groupId": 2}]})
    done = rig.adapter.rl_import_json(
        None, rig.rhapi, source, {"rl_import_devices": True}
    )
    assert done is not racing
    assert (rig.rhapi.db.options["rl_device_config"] == "before") is racing
    assert rig.controller.load_from_db.called is not racing
    assert any("race is running" in m for m in rig.rhapi.ui.messages) is racing
