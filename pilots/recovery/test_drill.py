"""Offline P7-05 guard tests. No Docker or live database required."""

import importlib.util
import sys
import time
from pathlib import Path

import pytest


@pytest.fixture
def drill(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["drill.py", "test705", "verify"])
    spec = importlib.util.spec_from_file_location(
        "drill", Path(__file__).with_name("drill.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.out.mkdir(parents=True)
    mod.save.mkdir(parents=True)
    monkeypatch.setattr(
        mod, "run", lambda *a, **kw: pytest.fail("unexpected Docker action")
    )
    return mod


def test_nonempty_database_refused(drill, monkeypatch):
    monkeypatch.setattr(drill, "sql", lambda side, stmt: "1")
    with pytest.raises(RuntimeError, match="non-empty"):
        drill.blank(drill.dst)
    assert not (drill.out / "restore-blank.json").exists()


@pytest.mark.parametrize("name", ["database.dump", "failure.png", "trace.zip"])
def test_corruption_blocks_restore_before_docker(drill, name):
    file = drill.save / name
    file.write_bytes(b"original")
    manifest = drill.files(drill.save)
    for path in [drill.save, drill.out]:
        drill.write(path / "manifest.json", manifest)
    file.write_bytes(b"altered!")
    with pytest.raises(RuntimeError, match="checksum"):
        drill.restore({"incident_clock": time.monotonic()})


def test_existing_target_refused(drill, monkeypatch):
    from types import SimpleNamespace

    for path in [drill.save, drill.out]:
        drill.write(path / "manifest.json", {})

    def existing(side, *args, **kwargs):
        assert side == drill.dst and args == ("ps", "-aq")
        return SimpleNamespace(stdout=b"occupied")

    monkeypatch.setattr(drill, "dc", existing)
    with pytest.raises(RuntimeError, match="must be new"):
        drill.restore({"incident_clock": time.monotonic()})


def test_second_backup_does_not_overwrite(drill):
    drill.write(drill.out / "samples.json", [])
    with pytest.raises(FileExistsError):
        drill.backup()
