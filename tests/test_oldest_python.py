# ruff: noqa: S101
"""The plugin has to load with the oldest Python that RotorHazard runs with."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# MIN_PYTHON_MAJOR_VERSION and MIN_PYTHON_MINOR_VERSION in RotorHazard's server.py.
OLDEST_PYTHON = (3, 10)


class OldestPythonTests(unittest.TestCase):
    """RotorHazard leaves out a plugin that does not load and only logs it."""

    def test_the_oldest_python_can_read_the_plugin(self) -> None:
        """No file has syntax that came later, whichever Python runs this test.

        A name that a later Python added to its library shows only in a run with
        the oldest one, see the job "Tests" in linting.yaml.
        """
        files = sorted((ROOT / "custom_plugins").rglob("*.py"))
        assert files
        for path in files:
            with self.subTest(path.name):
                ast.parse(
                    path.read_text(encoding="utf-8"),
                    filename=str(path),
                    feature_version=OLDEST_PYTHON,
                )


if __name__ == "__main__":
    unittest.main()
