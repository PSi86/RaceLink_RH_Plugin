"""RaceLink in RotorHazard's data export and import.

The file is a snapshot of the configuration, the same as in the Network Manager of
the RaceLink page. The host does all the work, this module only hands it on: see
``racelink.services.config_backup_service``.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from data_export import DataExporter
from data_import import DataImporter
from racelink.services.config_backup_service import ConfigBackupError
from RHUI import UIField, UIFieldType

logger = logging.getLogger(__name__)

ExportPayload = dict[str, str]
JSONPayload = dict[str, Any]
RegisterArgs = dict[str, Any]

LABEL = "RaceLink Config JSON"
REPLACE_FIELD = "rl_import_replace"
REPLACE_LABEL = "Replace the present RaceLink configuration"


class RotorHazardDataIOMixin:
    """Provide RotorHazard import/export integration helpers."""

    def register_rl_dataimporter(self, args: RegisterArgs) -> None:
        """Register the RaceLink config importer."""
        importer = DataImporter(
            LABEL,
            self.rl_import_json,
            None,
            [
                UIField(
                    REPLACE_FIELD,
                    REPLACE_LABEL,
                    UIFieldType.CHECKBOX,
                    value=False,
                    desc="All devices, groups, networks and scenes. The present ones "
                    "are saved first: RaceLink page, Network Manager, "
                    "Configuration snapshots.",
                ),
            ],
        )
        args["register_fn"](importer)

    def register_rl_dataexporter(self, args: RegisterArgs) -> None:
        """Register the RaceLink config exporter."""
        exporter = DataExporter(
            LABEL,
            self.rl_write_json,
            self.rl_config_json_output,
        )
        args["register_fn"](exporter)

    def rl_write_json(self, data: Any) -> ExportPayload:
        """Serialize exported RaceLink data as JSON."""
        payload = json.dumps(data, indent="\t")
        return {
            "data": payload,
            "encoding": "application/json",
            "ext": "json",
        }

    def rl_config_json_output(self, _rhapi: Any = None) -> JSONPayload:
        """Return the present configuration as a snapshot."""
        return self.controller.config_backup_service.export()

    def rl_import_json(
        self,
        _importer_class: Any,
        rhapi: Any,
        source: str | bytes | bytearray | None,
        args: RegisterArgs,
    ) -> bool:
        """Put the configuration from a file in place of the present one."""
        if not source:
            return False
        problem = ""
        if args.get(REPLACE_FIELD):
            try:
                self.controller.config_backup_service.import_file(source)
            except ConfigBackupError as ex:
                problem = str(ex)
        else:
            problem = f'Tick "{REPLACE_LABEL}" in the import window.'
        if problem:
            logger.warning("RaceLink: nothing imported. %s", problem)
            rhapi.ui.message_alert(f"RaceLink: nothing imported. {problem}")
        return not problem
