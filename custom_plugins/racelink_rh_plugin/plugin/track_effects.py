"""Soft tint at start/finish in the colour of the pilot's seat.

RaceLink_Host sends the seats' colours to the nodes when a race is staged and
one packet per crossing. The nodes mix the colour into the running effect and
fade it out by themselves. It is off until the operator chooses the group that
stands at start/finish.

The colours come from RotorHazard: by default every seat has its own, and
"Color Mode" on the Format page can switch to the pilot's or the frequency's.
"""

from __future__ import annotations

from typing import Any

from RHUI import UIField, UIFieldSelectOption, UIFieldType

from .group_numbers import OPT_START_GROUP, exists

OPT_STRENGTH = "rl_fx_strength"
OPT_DURATION_MS = "rl_fx_duration_ms"

OFF = 0
MAX_GROUP_ID = 254
# WLED applies its gamma correction after the tint: 40 % would reach the LEDs
# as 13 %, 80 % as 61 %.
DEFAULT_STRENGTH_PCT = 80
DEFAULT_DURATION_MS = 1600
# The packet carries the duration in one byte, in steps of 50 ms.
MIN_DURATION_MS = 50
MAX_DURATION_MS = 12750


class TrackEffects:
    """Settings and race events of the start/finish tint."""

    def __init__(self, service: Any, controller: Any, rhapi: Any) -> None:
        """Store the host service and the RotorHazard API."""
        self._service = service
        self._controller = controller
        self._rhapi = rhapi
        self._bootstrapped = False

    # -- race events ---------------------------------------------------------

    def on_race_stage(self, args: dict[str, Any] | None) -> None:
        """Send the seats' colours before the race."""
        group = self._start_group()
        if group == OFF:
            return
        colors = (args or {}).get("race_node_colors")
        if colors is None:
            colors = self._rhapi.race.seat_colors
        self._service.send_seat_colors(colors, groups=[group])

    def on_crossing_enter(self, args: dict[str, Any]) -> None:
        """Tint the start/finish gate when a pilot arrives."""
        group = self._start_group()
        if group == OFF:
            return
        strength = self._int_option(OPT_STRENGTH, DEFAULT_STRENGTH_PCT, 0, 100)
        self._service.send_track_fx(
            int(args["nodeIndex"]),
            groups=[group],
            level=round(strength * 255 / 100),
            duration_ms=self._int_option(
                OPT_DURATION_MS, DEFAULT_DURATION_MS, MIN_DURATION_MS, MAX_DURATION_MS
            ),
        )

    # -- settings ------------------------------------------------------------

    def register_ui(self, panel: str) -> None:
        """Register the settings; refresh the group list on every call."""
        options = [UIFieldSelectOption(OFF, "Off")]
        options += [
            UIFieldSelectOption(gid, group.name)
            for gid, group in enumerate(self._controller.group_repository.list())
            if 1 <= gid <= MAX_GROUP_ID and exists(group) and not group.static_group
        ]
        self._rhapi.fields.register_option(
            UIField(
                OPT_START_GROUP,
                "Start/finish tint: group",
                UIFieldType.SELECT,
                options=options,
                value=OFF,
                desc="Gates that glow softly in the seat's colour at each crossing",
            ),
            panel,
        )
        if self._bootstrapped:
            return
        self._rhapi.fields.register_option(
            UIField(
                OPT_STRENGTH,
                "Start/finish tint: strength (%)",
                UIFieldType.BASIC_INT,
                value=DEFAULT_STRENGTH_PCT,
                desc="How much of the seat's colour is mixed into the running effect",
            ),
            panel,
        )
        self._rhapi.fields.register_option(
            UIField(
                OPT_DURATION_MS,
                "Start/finish tint: duration (ms)",
                # BASIC_INT ends at 999 and would mark the default as wrong.
                UIFieldType.NUMBER,
                value=DEFAULT_DURATION_MS,
                html_attributes={"min": MIN_DURATION_MS, "max": MAX_DURATION_MS},
                desc="Including fading in and out; the nodes fade for at least 800 ms",
            ),
            panel,
        )
        self._bootstrapped = True

    def _start_group(self) -> int:
        return self._int_option(OPT_START_GROUP, OFF, OFF, MAX_GROUP_ID)

    def _int_option(self, key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(self._rhapi.db.option(key, default))
        except (TypeError, ValueError):
            return default
        return max(low, min(high, value))
