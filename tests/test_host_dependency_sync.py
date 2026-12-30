# ruff: noqa: S101
"""A release sets the host version everywhere, the baseline included."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from scripts import sync_racelink_host_dependency as sync

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("DEPS_PATH", "PYPROJECT_PATH", "MANIFEST_PATH", "README_PATH")


@pytest.fixture
def copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Let the script work on a copy of the repository files."""
    for name in NAMES:
        source = getattr(sync, name)
        target = tmp_path / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target)
        monkeypatch.setattr(sync, name, target)
    monkeypatch.setattr(sync, "REPO_ROOT", tmp_path)
    return tmp_path


def _run(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["sync", *args])
    return sync.main()


def test_the_repository_is_in_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """What the check on every push asks."""
    assert _run(monkeypatch, "--check") == 0


def test_after_a_release_the_check_still_passes(
    copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release names a version, the check on the next push does not."""
    assert _run(monkeypatch, "--host-version", "v9.8.7") == 0
    assert _run(monkeypatch, "--check") == 0
    assert _run(monkeypatch, "--check", "--host-version", "9.8.7") == 0

    deps = json.loads((copy / "build" / "deps.json").read_text(encoding="utf-8"))
    assert deps["racelink_host"]["development_version"] == "9.8.7"
    assert deps["racelink_host"]["release_selection"] == "latest"
    assert "/v9.8.7/racelink_host-9.8.7-" in sync.PYPROJECT_PATH.read_text("utf-8")
    assert "@v9.8.7" in sync.MANIFEST_PATH.read_text(encoding="utf-8")


def test_a_check_changes_nothing(copy: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only a run without --check writes."""
    before = {name: getattr(sync, name).read_bytes() for name in NAMES}

    assert _run(monkeypatch, "--check", "--host-version", "9.8.7") == 1
    assert {name: getattr(sync, name).read_bytes() for name in NAMES} == before
    assert copy.is_dir()
