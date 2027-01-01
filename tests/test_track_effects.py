# ruff: noqa: S101
"""Tests for the start/finish tint in the seats' colours."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from .test_ui_scope_routing import (
    _FakeController,
    _FakeDevice,
    _FakeFields,
    _FakeGroup,
    _FakeUi,
    _import_adapter,
)

COLORS = [0xFF0000, 0x00FF00]


class _Db:
    def __init__(self, options: dict[str, Any]) -> None:
        self.options = options

    def option(self, key: str, default: Any = None) -> Any:
        return self.options.get(key, default)

    def option_set(self, key: str, value: Any) -> None:
        self.options[key] = value


class _Fields(_FakeFields):
    def __init__(self) -> None:
        super().__init__()
        self.fields: dict[str, Any] = {}

    def register_option(self, field: Any, panel: str) -> None:
        super().register_option(field, panel)
        self.fields[field.name] = field


class _Ui(_FakeUi):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def message_notify(self, message: str) -> None:
        self.messages.append(message)


class _RhApi:
    def __init__(self, options: dict[str, Any]) -> None:
        self.db = _Db(options)
        self.ui = _Ui()
        self.fields = _Fields()


class _Service:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def send_seat_colors(self, colors: Any, *, groups: Any) -> bool:
        self.calls.append(("colors", list(colors), list(groups)))
        return True

    def send_track_fx(
        self, seat: int, *, groups: Any, level: int, duration_ms: int
    ) -> bool:
        self.calls.append(("fx", seat, list(groups), level, duration_ms))
        return True


class _Rig:
    """The adapter with the track effects attached, as bootstrap builds it."""

    def __init__(self, **options: Any) -> None:
        ui_module = _import_adapter()
        self.state_scope = sys.modules["racelink.domain"].state_scope
        self.groups = [
            _FakeGroup("All WLED Nodes", static_group=1),
            _FakeGroup("Gate 1"),
            _FakeGroup("Start"),
            _FakeGroup("Gate 3"),
        ]
        self.controller = _FakeController([_FakeDevice("AA00", "Node A")], self.groups)
        self.rhapi = _RhApi(dict(options))
        self.adapter = ui_module.RotorHazardUIAdapter(self.controller, self.rhapi)
        self.service = _Service()
        self.fx = self.adapter.enable_track_effects(self.service)
        self.adapter.sync_rotorhazard_ui()

    def change_groups(self, groups: list[Any]) -> None:
        self.controller.group_repository = type(self.controller.group_repository)(
            groups
        )
        self.adapter.apply_scoped_update({self.state_scope.GROUPS})

    @property
    def start_group(self) -> Any:
        return self.rhapi.db.options.get("rl_fx_start_group")


def test_nothing_is_sent_until_a_start_group_is_chosen() -> None:
    """The feature is off by default, so an update adds no radio traffic."""
    rig = _Rig()
    rig.fx.on_race_stage({"race_node_colors": COLORS})
    rig.fx.on_crossing_enter({"nodeIndex": 1, "color": 0x00FF00})
    assert rig.service.calls == []
    field = rig.rhapi.fields.fields["rl_fx_start_group"]
    assert field.kwargs["value"] == 0


def test_colours_go_out_at_staging_and_a_tint_at_every_crossing() -> None:
    """RotorHazard stores the options as text."""
    rig = _Rig(rl_fx_start_group="2")
    rig.fx.on_race_stage({"race_node_colors": COLORS})
    rig.fx.on_crossing_enter({"nodeIndex": 1, "color": 0x00FF00})
    assert rig.service.calls == [("colors", COLORS, [2]), ("fx", 1, [2], 204, 1600)]


@pytest.mark.parametrize(
    ("strength", "duration", "expected"),
    [
        ("25", "3000", (64, 3000)),
        ("250", "99999", (255, 12750)),
        ("0", "-5", (0, 50)),
        ("", "abc", (204, 1600)),
    ],
)
def test_strength_and_duration_come_from_the_settings(
    strength: str, duration: str, expected: tuple[int, int]
) -> None:
    """Percent becomes 0..255; unusable entries fall back to the defaults."""
    rig = _Rig(rl_fx_start_group=2, rl_fx_strength=strength, rl_fx_duration_ms=duration)
    rig.fx.on_crossing_enter({"nodeIndex": 0})
    assert rig.service.calls == [("fx", 0, [2], *expected)]


def test_select_offers_off_and_the_groups_a_node_can_be_in() -> None:
    """Static groups and group 0 cannot be addressed."""
    rig = _Rig()
    options = rig.rhapi.fields.fields["rl_fx_start_group"].kwargs["options"]
    assert [(o.value, o.label) for o in options] == [
        (0, "Off"),
        (1, "Gate 1"),
        (2, "Start"),
        (3, "Gate 3"),
    ]


def test_start_group_follows_a_reordered_list() -> None:
    """Reordering renumbers the groups; the choice stays with the group."""
    rig = _Rig(rl_fx_start_group="2")
    everyone, gate1, start, gate3 = rig.groups
    rig.change_groups([everyone, start, gate1, gate3])
    assert rig.start_group == 1
    options = rig.rhapi.fields.fields["rl_fx_start_group"].kwargs["options"]
    assert options[1].label == "Start"

    rig.rhapi.db.option_set("rl_fx_start_group", "3")  # operator picks Gate 3
    rig.change_groups([everyone, gate3, start, gate1])
    assert rig.start_group == 1


def test_deleting_the_start_group_turns_the_tint_off() -> None:
    """The next group moves into the free number and must not light up."""
    rig = _Rig(rl_fx_start_group="2")
    everyone, gate1, _start, gate3 = rig.groups
    rig.change_groups([everyone, gate1, gate3])
    assert rig.start_group == 0
    assert "Start" in rig.rhapi.ui.messages[0]
    rig.fx.on_crossing_enter({"nodeIndex": 0})
    assert rig.service.calls == []


def test_reloading_the_same_groups_keeps_the_choice() -> None:
    """A restored configuration has new group objects with the same names."""
    rig = _Rig(rl_fx_start_group="2")
    rig.change_groups([_FakeGroup(g.name, g.static_group) for g in rig.groups])
    assert rig.start_group == "2"
    assert rig.rhapi.ui.messages == []


def test_all_settings_are_in_one_panel() -> None:
    """RotorHazard draws the fields in this order, the buttons below them."""
    rig = _Rig()
    assert rig.rhapi.ui.panels == ["rl_settings", "rl_quickset"]
    registered = rig.rhapi.fields.registered
    assert [name for name, panel in registered if panel == "rl_settings"] == [
        "rl_fx_start_group",
        "rl_fx_strength",
        "rl_fx_duration_ms",
        "rl_assignToGroup",
        "rl_assignToNewGroup",
    ]


def test_the_default_duration_is_allowed() -> None:
    """RotorHazard limits BASIC_INT to 999 and draws a red frame above it."""
    field = _Rig().rhapi.fields.fields["rl_fx_duration_ms"]
    assert field.field_type == "NUMBER"
    limits = field.kwargs["html_attributes"]
    assert limits["min"] <= field.value <= limits["max"]


def test_settings_are_registered_once() -> None:
    """Only the group list changes; everything else stays registered."""
    rig = _Rig()
    rig.rhapi.fields.registered.clear()
    rig.adapter.sync_rotorhazard_ui()
    names = [name for name, _panel in rig.rhapi.fields.registered]
    assert rig.rhapi.ui.panels.count("rl_settings") == 1
    assert "rl_fx_start_group" in names
    assert "rl_fx_strength" not in names


def test_adapter_works_without_track_effects() -> None:
    """An older RaceLink_Host has no such service."""
    ui_module = _import_adapter()
    controller = _FakeController([], [_FakeGroup("Gate 1")])
    rhapi = _RhApi({})
    ui_module.RotorHazardUIAdapter(controller, rhapi).sync_rotorhazard_ui()
    names = [name for name, _panel in rhapi.fields.registered]
    assert "rl_assignToGroup" in names
    assert not [name for name in names if name.startswith("rl_fx_")]
