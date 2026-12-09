"""Regression coverage for the public RotorHazard entrypoint."""

# Keep assertions consistent with the repository's unittest-based tests.
# ruff: noqa: PT009

import unittest
from types import SimpleNamespace
from unittest.mock import patch, sentinel

from custom_plugins import racelink_rh_plugin


class TestEntrypoint(unittest.TestCase):
    """Keep host setup ahead of the lazy bootstrap import and initialization."""

    def test_initialize_prepares_host_then_forwards_rhapi(self) -> None:
        """Preserve lazy startup and the bootstrap result with the RHAPI signature."""
        calls = []

        def prepare_host() -> None:
            calls.append("host")

        def bootstrap(rhapi: object) -> object:
            self.assertIs(rhapi, sentinel.rhapi)
            calls.append("initialize")
            return sentinel.plugin

        def load_bootstrap(name: str, *, package: str) -> SimpleNamespace:
            self.assertEqual(name, ".plugin.bootstrap")
            self.assertEqual(package, racelink_rh_plugin.__package__)
            calls.append("import")
            return SimpleNamespace(initialize=bootstrap)

        with (
            patch.object(
                racelink_rh_plugin, "_ensure_host_runtime_available", prepare_host
            ),
            patch.object(racelink_rh_plugin.importlib, "import_module", load_bootstrap),
        ):
            result = racelink_rh_plugin.initialize(sentinel.rhapi)

        self.assertIs(result, sentinel.plugin)
        self.assertEqual(calls, ["host", "import", "initialize"])
