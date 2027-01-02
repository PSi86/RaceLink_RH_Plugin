# ruff: noqa: S101
"""What an event action could not do is shown in RotorHazard, but only once."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from .test_stored_group_numbers import _ActionsRig


def _scene(*steps: str | None) -> Any:
    """Build a result; every step is its error or ``None``."""
    actions = [SimpleNamespace(ok=not e, error=e) for e in steps]
    return SimpleNamespace(ok=not any(steps), error=None, actions=actions)


def test_a_scene_names_the_step_that_failed() -> None:
    """The first one counts, the others may only be left out because of it."""
    rig = _ActionsRig()
    rig.controller.runScene = MagicMock(
        return_value=_scene(None, "send_failed", "skipped: aborted")
    )
    rig.adapter.applyScene({"rl_action_scene": "start"})
    (message,) = rig.rhapi.ui.messages
    assert 'scene "Start"' in message
    assert "step 2: the gateway did not send it" in message


def test_a_scene_that_was_stopped_has_not_failed() -> None:
    """Somebody has pressed Stop on the page. What failed before that still counts."""
    rig = _ActionsRig()
    for failed, messages in ((None, 0), ("send_failed", 1)):
        result = _scene(failed, None, "skipped: stopped")
        result.stopped_at_index = 1
        rig.controller.runScene = MagicMock(return_value=result)
        rig.adapter.applyScene({"rl_action_scene": "start"})
        assert len(rig.rhapi.ui.messages) == messages
    assert "step 1: the gateway did not send it" in rig.rhapi.ui.messages[0]


def test_the_same_failure_is_shown_once_until_it_works_again() -> None:
    """An action may run at every pass of a race."""
    rig = _ActionsRig()
    bad, good = _scene("send_failed"), _scene(None)
    rig.controller.runScene = MagicMock(side_effect=[bad, bad, good, bad, bad])
    for _ in range(5):
        rig.adapter.applyScene({"rl_action_scene": "start"})
    assert len(rig.rhapi.ui.messages) == 2


@pytest.mark.parametrize(
    ("run", "action"),
    [
        ("groupSwitch", {"rl_action_group": "2", "rl_action_preset": "1"}),
        ("nodeSwitch", {"rl_action_device": "AA00", "rl_action_preset": "1"}),
        ("groupSwitch", {"manual": True}),
    ],
)
def test_a_preset_that_was_not_sent(run: str, action: dict[str, Any]) -> None:
    """The host returns whether a gateway has sent it."""
    rig = _ActionsRig(
        rl_quickset_group="2", rl_quickset_brightness="70", rl_quickset_preset="1"
    )
    rig.controller.getDeviceFromAddress = lambda _addr: SimpleNamespace(name="Node A")
    rig.controller.sendRlPresetById = MagicMock(return_value=True)
    getattr(rig.adapter, run)(action)
    assert rig.rhapi.ui.messages == []
    rig.controller.sendRlPresetById.return_value = False
    getattr(rig.adapter, run)(action)
    assert "no gateway has sent it" in rig.rhapi.ui.messages[0]


def test_a_special_action_that_was_not_sent() -> None:
    """The start blocks are in test_event_actions."""
    rig = _ActionsRig()
    rig.controller.sendRlPreset = MagicMock(return_value=False)
    action = {"rl_special_rl_preset_group": "2"}
    rig.adapter.specialAction(action, "rl_preset", "group")
    (message,) = rig.rhapi.ui.messages
    assert "rl_preset" in message
