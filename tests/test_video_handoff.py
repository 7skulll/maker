"""Metadata, job bus and cache tests without rendering pixels."""

import json
from pathlib import Path
import subprocess
import shutil

import pytest

from maker.protocol.render_bundle import ActRenderSpec, RenderManifest, VideoClipSpec
from maker.protocol.media import sha256, check_media
from maker.maker1.git_sync import push_bundle_to_git, compute_bundle_digest
from maker.maker2.git_sync import staged_job, WaitingMedia
from maker.maker2.config import Maker2Settings
from maker.maker2.engine import HardwareRenderEngine
from maker.maker2.video import clip_graph, check_frames
from maker.assets.footage import scan
from maker.director.compiler import compile_edit


def clip(h="a", n=41):
    return VideoClipSpec(
        media_path=f"media/{h * 64}.mp4",
        duration_frames=n,
        fit="crop",
        source_in_ms=250,
    )


def act(key="A", h="a"):
    return ActRenderSpec(
        act_id=key,
        html_path="scene.html",
        mode="hybrid_overlay",
        duration_frames=90,
        video_clips=[clip(h), clip(h, 49)],
        transition_in="hard_cut",
    )


def test_versions():
    with pytest.raises(ValueError):
        RenderManifest(project_name="p", job_slug="p", acts=[act()])
    for patch in [
        dict(plate_path="plate.png"),
        dict(mode="opaque_html"),
        dict(duration_frames=91),
        dict(video_clips=[]),
    ]:
        with pytest.raises(ValueError):
            ActRenderSpec.model_validate({**act().model_dump(), **patch})
    for path in ["../media/x.mp4", "C:/abc.mp4", "media/bad.mp4"]:
        with pytest.raises(ValueError):
            VideoClipSpec.model_validate({**clip().model_dump(), "media_path": path})
    for mode in ("opaque_html", "hybrid_overlay"):
        a = ActRenderSpec(
            act_id="old",
            html_path="scene.html",
            duration_frames=90,
            mode=mode,
            plate_path="still.png" if mode == "hybrid_overlay" else None,
        )
        assert (
            RenderManifest(project_name="old", job_slug="old", acts=[a]).schema_version
            == 1
        )


def test_graph_and_short(monkeypatch, tmp_path):
    clips = act().video_clips
    clips[1].fit = "pad"
    graph = clip_graph(clips, 960, 540, 30)
    assert "concat=n=2:v=1:a=0" in graph and "crop=" in graph and "pad=" in graph
    assert (
        graph.index("PTS-STARTPTS-250")
        < graph.index("fps=")
        < graph.index("trim=end_frame=41")
    )
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **k: "89")
    with pytest.raises(ValueError, match="expected 90"):
        check_frames(tmp_path / "base.mp4", 90, Maker2Settings())


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    root = tmp_path / "lab"
    folder = root / "incoming/A"
    folder.mkdir(parents=True)
    (folder / "one.mp4").write_bytes(b"take")
    (folder / "renamed.mp4").write_bytes(b"take")
    (folder / "two.mp4").write_bytes(b"other")
    (folder / "bad.mp4").write_bytes(b"bad")

    def probe(file):
        if file.name == "bad.mp4":
            raise ValueError("bad")
        return dict(sha256=sha256(file), duration_ms=4000, extension=".mp4")

    monkeypatch.setattr("maker.assets.footage.probe", probe)
    (root / "scene.html").write_text("overlay")
    (root / "master.m4a").write_text("master")
    edit = dict(
        job_slug="probe",
        fps=30,
        master_audio_path="master.m4a",
        acts=[
            dict(
                act_id="A",
                html_path="scene.html",
                cuts=[
                    dict(
                        shot_id="S",
                        task_id="A",
                        source_in_ms=250,
                        duration_frames=90,
                        fit="pad",
                        asset_sha256=sha256(folder / "one.mp4"),
                    )
                ],
            )
        ],
    )
    (root / "edit.json").write_text(json.dumps(edit))
    return root


def test_inbox(inbox):
    info = scan(inbox)
    assert len(info["takes"]) == 2 and len(info["errors"]) == 1
    assert len(list((compile_edit(inbox) / "media").iterdir())) == 1
    with pytest.raises(ValueError, match="not approved"):
        compile_edit(inbox, mode="final")
    path = inbox / "edit.json"
    data = json.loads(path.read_text())
    cut = data["acts"][0]["cuts"][0]
    cut["source_in_ms"] = 2000
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="short by 30"):
        compile_edit(inbox)
    cut["asset_sha256"] = None
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="explicit selection"):
        compile_edit(inbox)


@pytest.mark.usefixtures("transport_only")
def test_wait_hash_recovery(inbox, tmp_path):
    bundle = compile_edit(inbox)
    repo = tmp_path / "bus"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name, value in [
        ("user.name", "tester"),
        ("user.email", "test@example.invalid"),
    ]:
        subprocess.run(["git", "-C", str(repo), "config", name, value], check=True)
    pushed = push_bundle_to_git(bundle, repo, push_remote=False)
    job = Path(pushed["repo_job_dir"])
    assert not (job / "media").exists()
    sig = compute_bundle_digest(job)
    assert sig == pushed["bundle_sha256"]

    def stage():
        with staged_job(job, sig, repo, tmp_path) as temp:
            assert temp != job
            assert not check_media(
                temp,
                RenderManifest.model_validate_json(
                    (temp / "render_manifest.json").read_text()
                ),
            )

    with pytest.raises(WaitingMedia):
        stage()
    shutil.copytree(bundle / "media", repo / "media")
    path = next((repo / "media").iterdir())
    path.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="SHA-256"):
        stage()
    shutil.copy2(bundle / "media" / path.name, path)
    stage()
    path.unlink()
    path.symlink_to(inbox / "incoming/A/one.mp4")
    with pytest.raises(ValueError, match="Outside"):
        stage()


def test_cache_isolation(tmp_path, monkeypatch):
    import maker.maker2.engine as module

    cfg = Maker2Settings(data_dir=tmp_path / "data", overlap_hybrid=False)
    engine = HardwareRenderEngine(cfg)
    (tmp_path / "scene.html").write_text("overlay")
    monkeypatch.setattr(module, "video_base", lambda *args: None)
    monkeypatch.setattr(module, "render_html_frames", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        module,
        "overlay_visual_layer",
        lambda a, b, path, **kw: path.write_bytes(b"stub"),
    )
    monkeypatch.setattr(module, "check_frames", lambda *args: 90)

    def run(a):
        return engine._render_single_act(
            act=a,
            bundle_dir=tmp_path,
            work_dir=tmp_path,
            width=960,
            height=540,
            fps=30,
            duration_frames=90,
            encoder="cpu",
            alpha_codec="qtrle",
            crf=26,
            preset="ultrafast",
            workers=1,
        )[1]

    a, b = act(), act("B", "b")
    assert [run(a), run(b)] == [False, False]
    assert [run(a), run(b)] == [True, True]
    assert [run(a), run(act("B", "c"))] == [True, False]
    a.video_clips[0].source_in_ms += 1
    assert not run(a)
    a.video_clips[0].fit = "pad"
    assert not run(a)


@pytest.mark.usefixtures("transport_only")
def test_old_job_bus_and_waiting(inbox, tmp_path, monkeypatch):
    from maker.maker2.git_sync import process_git_jobs_once
    from maker.maker1.git_sync import pull_result_from_git

    repo = tmp_path / "jobs"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for key, value in [("name", "test"), ("email", "test@example.invalid")]:
        subprocess.run(
            ["git", "-C", str(repo), "config", "user." + key, value], check=True
        )
    bundle = compile_edit(inbox)
    push_bundle_to_git(bundle, repo, push_remote=False)
    cfg = Maker2Settings(data_dir=tmp_path / "cache")

    def run():
        return process_git_jobs_once(
            repo, settings=cfg, sync_remote=False, only_job="probe"
        )[0]

    assert run()["status"] == "waiting_media"
    assert not pull_result_from_git("probe", repo, pull_remote=False)["ready"]
    shutil.copytree(bundle / "media", repo / "media")
    from types import SimpleNamespace

    def fake(self, folder, out, **kwargs):
        assert list((folder / "media").glob("*.mp4"))
        return SimpleNamespace(
            artifacts={},
            encoder_used="test",
            cache_hits=0,
            total_acts=1,
            elapsed_sec=1,
            mp4_path=out / "test.mp4",
            qa_summary={"ok": True},
        )

    monkeypatch.setattr(HardwareRenderEngine, "execute_bundle", fake)
    assert run()["status"] == "succeeded"
    assert not process_git_jobs_once(
        repo, settings=cfg, sync_remote=False, only_job="probe"
    )


def test_vfr_probe_and_rotation(monkeypatch, tmp_path):
    from maker.assets.footage import probe
    from types import SimpleNamespace

    path = tmp_path / "sample.mp4"
    path.write_bytes(b"test")
    payload = {
        "format": {"format_name": "mov,mp4", "duration": "2"},
        "streams": [
            {
                "codec_type": "video",
                "width": 800,
                "height": 600,
                "avg_frame_rate": "241/10",
                "r_frame_rate": "30/1",
                "side_data_list": [{"rotation": 90}],
                "start_time": "0.125",
            },
            {"codec_type": "audio"},
        ],
    }
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(payload)),
    )
    info = probe(path)
    assert (
        info["rotation"] == 90
        and info["has_audio"]
        and info["avg_fps"] != info["nominal_fps"]
        and info["start_time"] == "0.125"
    )
