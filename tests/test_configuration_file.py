# ruff: noqa: S101
"""RotorHazard's data export and import hand a snapshot of the host on."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from .test_stored_group_numbers import _ActionsRig

TICKED = {"rl_import_replace": True}


def _rig() -> _ActionsRig:
    rig = _ActionsRig()
    rig.controller.config_backup_service = MagicMock()
    return rig


def test_the_exported_file_is_what_the_import_gives_to_the_host() -> None:
    """Nothing is added or taken away on the way."""
    rig = _rig()
    service = rig.controller.config_backup_service
    service.export.return_value = {"backup_format": 1, "state": "{}", "scenes": {}}
    file = rig.adapter.rl_write_json(rig.adapter.rl_config_json_output(rig.rhapi))
    assert (file["ext"], file["encoding"]) == ("json", "application/json")
    assert rig.adapter.rl_import_json(None, rig.rhapi, file["data"].encode(), TICKED)
    (source,), _ = service.import_file.call_args
    assert json.loads(source) == service.export.return_value
    assert rig.rhapi.ui.messages == []


def test_an_import_that_is_refused_says_why() -> None:
    """RotorHazard itself only points to the log."""
    from racelink.services.config_backup_service import (  # noqa: PLC0415
        ConfigBackupError,
    )

    rig = _rig()
    service = rig.controller.config_backup_service
    service.import_file.side_effect = ConfigBackupError("A race is running.")
    assert rig.adapter.rl_import_json(None, rig.rhapi, "{}", TICKED) is False
    assert rig.rhapi.ui.messages == ["RaceLink: nothing imported. A race is running."]


@pytest.mark.parametrize("args", [{}, {"rl_import_replace": False}])
def test_nothing_is_replaced_without_the_tick(args: dict[str, bool]) -> None:
    """The import takes the place of the whole configuration."""
    rig = _rig()
    assert rig.adapter.rl_import_json(None, rig.rhapi, "{}", args) is False
    rig.controller.config_backup_service.import_file.assert_not_called()
    assert "Tick" in rig.rhapi.ui.messages[0]
