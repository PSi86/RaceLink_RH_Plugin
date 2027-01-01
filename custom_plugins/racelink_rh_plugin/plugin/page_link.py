"""The ways from RotorHazard to the page of RaceLink."""

from __future__ import annotations

from typing import Any

from flask import Blueprint

PAGE_URL = "/racelink/"
# The arrow is RotorHazard's own sign for a link that opens in a new tab.
PANEL_LINK = f'<a href="{PAGE_URL}" target="_blank">Open RaceLink &#10132;&#xFE0E;</a>'
_STATIC_URL = "/racelink_rh_plugin"


def add_to_menu(rhapi: Any) -> bool:
    """Add RaceLink to the extended menu, if this RotorHazard can do that.

    RotorHazard has no function for menu entries. From 4.6 on (RHAPI 1.13) a
    plugin may load a script on every page, and ``static/menu.js`` adds it.
    """
    register_script = getattr(rhapi.ui, "register_script", None)
    if register_script is None:
        return False
    rhapi.ui.blueprint_add(
        Blueprint(
            "racelink_rh_plugin",
            __name__,
            static_folder="static",
            static_url_path=_STATIC_URL,
        )
    )
    register_script("*", f"{_STATIC_URL}/menu.js")
    return True
