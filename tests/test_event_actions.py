# ruff: noqa: S101
"""An event action does what RotorHazard's page shows, start blocks included."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from .test_stored_group_numbers import _ActionsRig
from .test_ui_scope_routing import _FakeDevice

START_BLOCK = "rl_special_startblock_control_group"
PRESET = "rl_special_rl_preset_group"
ALL_START_BLOCKS = 255


class _EventRig(_ActionsRig):
    """Runs the actions like RotorHazard does, through what was registered."""

    def __init__(self, *devices: _FakeDevice) -> None:
        super().__init__()
        self.controller.device_repository._items[:] = devices  # noqa: SLF001
        self.controller.sendStartblockControl = MagicMock(return_value=_shown_on("A"))
        self.controller.sendRlPreset = MagicMock(return_value=True)
        self.controller.sendRlPresetById = MagicMock(return_value=True)
        self.adapter.sync_rotorhazard_ui()

    def effect(self, name: str) -> Any:
        calls = self.controller.action_reg_fn.call_args_list
        return [c.args[0] for c in calls if c.args[0].name == name][-1]

    def fire(self, name: str, **saved: Any) -> None:
        action = {"event": "heatSet", "effect": name, **saved}
        self.effect(name).callback(action, {"node_index": 0})

    @property
    def messages(self) -> list[str]:
        return self.rhapi.ui.messages


def _shown_on(*names: str, missed: dict[str, list[int]] | None = None) -> dict:
    """Build the result of the host: these start blocks were asked."""
    missed = missed or {}
    return {
        "devices": [{"device": name} for name in names],
        "sent": [{}],
        "unconfirmed": [
            {"device": name, "name": f"Start {name}", "slots": slots}
            for name, slots in missed.items()
        ],
        "problem": "no confirmation" if missed else None,
    }


def _start_blocks() -> _EventRig:
    return _EventRig(_FakeDevice("A", "Start A", 50, 2), _FakeDevice("B", "B", 51, 3))


# -- fields nobody has changed ------------------------------------------------


def test_the_first_entry_for_start_blocks_are_all_of_them() -> None:
    """The page shows the first entry until another one is chosen."""
    (field,) = _start_blocks().effect(START_BLOCK).fields
    entries = [(o.value, o.label) for o in field.kwargs["options"]]
    assert entries == [
        (ALL_START_BLOCKS, "All start blocks"),
        (2, "Start"),
        (3, "Gate 3"),
        ("none", "— no group —"),
    ]
    assert field.value == ALL_START_BLOCKS


@pytest.mark.parametrize(
    ("saved", "group"),
    [({}, ALL_START_BLOCKS), ({START_BLOCK: "255"}, 255), ({START_BLOCK: "2"}, 2)],
)
def test_a_start_block_action_names_its_group(saved: dict, group: int) -> None:
    """Without one the host sends every slot to a single start block only."""
    rig = _start_blocks()
    rig.fire(START_BLOCK, **saved)
    sent = rig.controller.sendStartblockControl.call_args.kwargs
    assert (sent["targetDevice"], sent["targetGroup"]) == (None, group)


def test_an_untouched_group_action_does_what_the_page_shows() -> None:
    """It did nothing, without a word."""
    rig = _start_blocks()
    fields = {f.name: f.value for f in rig.effect("gcaction").fields}
    rig.fire("gcaction")
    call = rig.controller.sendRlPresetById.call_args
    assert call.args == (int(fields["rl_action_preset"]),)
    assert call.kwargs == {"targetGroup": 255, "brightness_override": 70}


def test_an_untouched_special_preset_goes_to_the_group_shown() -> None:
    """It went to no group at all."""
    rig = _EventRig(_FakeDevice("A", "Gate", 10, 3))
    rig.fire(PRESET)
    shown = rig.effect(PRESET).fields[0].value
    assert rig.controller.sendRlPreset.call_args.kwargs["targetGroup"] == shown


def test_an_untouched_scene_action_runs_the_scene_shown() -> None:
    """It did nothing, without a word."""
    rig = _start_blocks()
    rig.fire("rl_scene_action")
    rig.controller.runScene.assert_called_once_with("start")


def test_saved_values_stay() -> None:
    """Also a zero, and the entry for no group."""
    rig = _start_blocks()
    saved = {"rl_action_group": "2", "rl_action_brightness": "0"}
    rig.fire("gcaction", **saved)
    call = rig.controller.sendRlPresetById.call_args.kwargs
    assert call == {"targetGroup": 2, "brightness_override": 0}
    rig.fire(START_BLOCK, **{START_BLOCK: "none"})
    rig.controller.sendStartblockControl.assert_not_called()
    assert "no group chosen" in rig.messages[0]


def test_an_action_for_a_device_that_is_gone_sends_nothing() -> None:
    """Without a target the host would address all start blocks."""
    rig = _start_blocks()
    rig.controller.getDeviceFromAddress = lambda _addr: None
    name = "rl_special_startblock_control_device"
    rig.fire(name, **{name: "GONE"})
    rig.controller.sendStartblockControl.assert_not_called()
    assert rig.messages == ["RaceLink: device GONE is not known, nothing was sent."]


# -- start blocks that do not confirm -----------------------------------------


def _fire_all(rig: _EventRig, *results: dict) -> list[int]:
    """Run the action once per result; return the number of messages after each."""
    counts = []
    for result in results:
        rig.controller.sendStartblockControl.return_value = result
        rig.fire(START_BLOCK)
        counts.append(len(rig.messages))
    return counts


def test_the_message_names_the_start_block_and_that_it_comes_once() -> None:
    """Read by somebody who has no log at hand."""
    rig = _start_blocks()
    _fire_all(rig, _shown_on("A", "B", missed={"A": [1], "B": [2, 3]}))
    assert rig.messages == [
        "RaceLink: the pilots are not confirmed by start block Start A (slot 1),"
        " Start B (slots 2, 3). Is it switched on and in reach?"
        " Shown once, until it confirms again."
    ]


def test_a_second_start_block_that_fails_is_shown_too() -> None:
    """It was hidden as long as the first one was off."""
    rig = _start_blocks()
    one = _shown_on("A", "B", missed={"A": [1]})
    both = _shown_on("A", "B", missed={"A": [1], "B": [2]})
    assert _fire_all(rig, one, one, both, both) == [1, 1, 2, 2]
    assert "Start B" in rig.messages[1]
    assert "Start A" not in rig.messages[1]


def test_a_start_block_is_shown_again_after_it_has_confirmed() -> None:
    """Also while another one stays off."""
    rig = _start_blocks()
    both = _shown_on("A", "B", missed={"A": [1], "B": [2]})
    only_b = _shown_on("A", "B", missed={"B": [2]})
    assert _fire_all(rig, both, only_b, both) == [1, 1, 2]
    assert "Start B" not in rig.messages[1]


def test_an_action_for_other_start_blocks_changes_nothing() -> None:
    """Two actions for one event, one start block each."""
    rig = _start_blocks()
    a, b = _shown_on("A", missed={"A": [1]}), _shown_on("B")
    assert _fire_all(rig, a, b, a, b) == [1, 1, 1, 1]


def test_no_gateway_and_no_start_block() -> None:
    """Neither has anything to do with a preset."""
    rig = _start_blocks()
    none = {"devices": [], "sent": [], "problem": "there is no start block"}
    assert _fire_all(rig, {}, none) == [1, 2]
    assert rig.messages == [
        "RaceLink: start block control failed, no gateway has sent it.",
        "RaceLink: start block control failed, there is no start block",
    ]


@pytest.mark.parametrize(
    ("error", "said"),
    [
        ("send_failed", "the gateway did not send it"),
        ("preset_not_found: 'p1'", "its preset does not exist any more"),
        ("A is off", "A is off"),
    ],
)
def test_a_failed_scene_is_named_as_on_the_page(error: str, said: str) -> None:
    """Neither its key nor a code of the host."""
    rig = _start_blocks()
    scene = {"key": "start", "label": "Race Start"}
    rig.controller.scenes_service.list = lambda: [scene]
    steps = [MagicMock(ok=True), MagicMock(ok=False, error=error)]
    rig.controller.runScene = MagicMock(return_value=MagicMock(ok=False, actions=steps))
    rig.fire("rl_scene_action")
    assert rig.messages == [f'RaceLink: scene "Race Start" failed, step 2: {said}']


def test_another_reason_for_a_failed_scene_is_shown() -> None:
    """The first one may stay for the whole day."""
    rig = _start_blocks()
    rig.controller.runScene = MagicMock()
    counts = []
    for reason in ("A is off", "A is off", "B is off", "A is off"):
        step = MagicMock(ok=False, error=reason)
        rig.controller.runScene.return_value = MagicMock(ok=False, actions=[step])
        rig.fire("rl_scene_action")
        counts.append(len(rig.messages))
    assert counts == [1, 1, 2, 2]
