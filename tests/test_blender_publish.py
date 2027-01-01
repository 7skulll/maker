"""Windows scene staging regression. No GPU or running Blender is required."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from maker.maker2 import blender_jobs


def locked_rename(tmp_path, monkeypatch, *, code, failures):
    draft, dest = tmp_path / "draft", tmp_path / "published"
    draft.mkdir()
    (draft / "scene.blend").write_bytes(b"keep this version")
    delays = []
    monkeypatch.setattr(blender_jobs, "sleep", delays.append)
    rename = Path.rename

    def rename_with_lock(src, target):
        if src == draft and len(delays) < failures:
            error = OSError("locked")
            error.winerror = code
            raise error
        return rename(src, target)

    monkeypatch.setattr(Path, "rename", rename_with_lock)
    return draft, dest, delays


@pytest.mark.parametrize("code", [32, 33])
def test_windows_lock_clears_before_atomic_publish(tmp_path, monkeypatch, code):
    draft, dest, delays = locked_rename(tmp_path, monkeypatch, code=code, failures=2)
    blender_jobs._publish_candidate(draft, dest)
    assert delays == [0.1, 0.2]
    assert not draft.exists()
    assert (dest / "scene.blend").read_bytes() == b"keep this version"
    assert not (dest / "frozen.json").exists()


@pytest.mark.parametrize("code,occupied,retries", [(32, False, 6), (32, True, 0), (5, False, 0)])
def test_publish_never_swallows_failure(tmp_path, monkeypatch, code, occupied, retries):
    draft, dest, delays = locked_rename(tmp_path, monkeypatch, code=code, failures=10)
    if occupied:
        dest.mkdir()
        (dest / "scene.blend").write_bytes(b"existing")
    with pytest.raises(OSError, match="locked"):
        blender_jobs._publish_candidate(draft, dest)
    assert len(delays) == retries
    assert (draft / "scene.blend").is_file()
    assert dest.exists() == occupied
    if occupied:
        assert (dest / "scene.blend").read_bytes() == b"existing"


def test_prepare_process_does_not_hold_the_draft(tmp_path, monkeypatch):
    blender = tmp_path / "blender.exe"
    blender.touch()
    cfg = SimpleNamespace(data_dir=tmp_path, blender_path=blender, blender_timeout_sec=30)
    work = blender_jobs.vault(cfg) / "tmp" / "draft"
    work.mkdir(parents=True)
    calls = []

    def fake(args, **options):
        calls.append((args, options["cwd"]))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(blender_jobs.subprocess, "run", fake)
    blender_jobs.run(cfg, "prepare", work, work, 288, 512, 4)
    assert calls[0][1] == blender_jobs.vault(cfg)
    assert calls[0][0].count(str(work.resolve())) == 2
