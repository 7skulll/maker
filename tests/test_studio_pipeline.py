import json
import io
import subprocess
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from pydantic import ValidationError
from maker.maker2 import blender_jobs as bj
from maker.maker2.engine import HardwareRenderEngine
from maker.maker2.git_sync import process_git_jobs_once
from maker.maker2.config import Maker2Settings
from maker.maker2.server import create_maker2_app
from maker.maker1 import crew, compose
from maker.director.workflow import write
from maker.protocol.render_bundle import RenderManifest

SPEC = dict(
    objects=[
        dict(
            shape="sphere",
            size=[1, 1, 1],
            color=[0.4, 0.7, 1],
            poses=[
                dict(frame=0, position=[0, 0, 0]),
                dict(frame=5, position=[1, 0, 0]),
            ],
        )
    ]
)


@pytest.fixture
def scene(tmp_path, monkeypatch):
    cfg = Maker2Settings(data_dir=tmp_path / "local", api_key="test", gpu_browser=False)
    manifest = RenderManifest.model_validate(
        dict(
            project_name="test",
            job_slug="demo",
            render_mode="preview",
            width=160,
            height=90,
            fps=30,
            acts=[
                dict(
                    mode="blender_scene",
                    act_id="A",
                    html_path="a.html",
                    duration_frames=6,
                    blender_scene=SPEC,
                )
            ],
        )
    )
    bundle = tmp_path / "repo" / "jobs" / "demo"
    bundle.mkdir(parents=True)
    (bundle / "a.html").write_text("static")
    (bundle / "render_manifest.json").write_text(manifest.model_dump_json())

    def driver(cfg, action, folder, output, w, h, samples, source):
        if action == "prepare":
            (folder / "scene.blend").write_bytes(b"mock")
        for i in range(3 if action == "prepare" else 6):
            path = output / (
                f"probe{i}.png" if action == "prepare" else f"frame_{i + 1:06d}.png"
            )
            Image.new("RGBA", (w, h), (12, 34, 56, 128)).save(path)

    monkeypatch.setattr(bj, "run", driver)
    return cfg, manifest, bundle


def test_scene_freeze(scene, tmp_path):
    cfg, m, bundle = scene
    with pytest.raises(bj.WaitingBlender) as e:
        bj.prepare(cfg, m, tmp_path)
    item = e.value.pending[0]
    with pytest.raises(ValueError):
        bj.freeze(cfg, item["id"], "0" * 64)
    bj.freeze(cfg, item["id"], item["blend"])
    record = bj.prepare(cfg, m, tmp_path)["A"]
    layer = tmp_path / "alpha.mov"
    bj.render_layer(cfg, record, tmp_path, 160, 90, 30, 6, "preview", layer)
    assert layer.stat().st_size > 0
    assert "argb" in subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=pix_fmt", str(layer)],
        text=True,
    )
    (bj.folder_for(cfg, item["id"]) / "scene.blend").write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash"):
        bj.prepare(cfg, m, tmp_path)


@pytest.mark.parametrize(
    "bad",
    [
        dict(python="no"),
        dict(source_sha256="../bad"),
        dict(
            objects=[
                dict(SPEC["objects"][0], poses=[dict(frame=9, position=[1, 0, 0])])
            ]
        ),
    ],
)
def test_refuse_scene_inputs(scene, bad):
    cfg, m, _ = scene
    data = m.model_dump()
    data["acts"][0]["blender_scene"] = bad
    with pytest.raises(ValidationError):
        RenderManifest.model_validate(data)


def simulated_engine(self, bundle, output, **kwargs):
    m = RenderManifest.model_validate_json(
        (bundle / "render_manifest.json").read_bytes()
    )
    frozen = bj.prepare(self.settings, m, output)
    qa = dict(ok=True, blender_scenes=frozen)
    write(output / "qa_report.json", qa)
    return SimpleNamespace(
        qa_summary=qa,
        artifacts={"qa_report": output / "qa_report.json"},
        encoder_used="fake",
        elapsed_sec=0.1,
        cache_hits=0,
        total_acts=1,
        mp4_path=output / "fixture.mp4",
    )


def test_git_resume(scene, monkeypatch):
    cfg, m, bundle = scene
    repo = bundle.parents[1]
    for args in (
        ["init"],
        ["config", "user.name", "fixture"],
        ["config", "user.email", "fixture@example.invalid"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    monkeypatch.setattr(HardwareRenderEngine, "execute_bundle", simulated_engine)

    def poll():
        return process_git_jobs_once(repo, settings=cfg, sync_remote=False)

    state = poll()[0]
    assert state["status"] == "waiting_blender"
    item = state["scenes"][0]
    assert (repo / "results" / "demo" / item["preview"]).exists()
    assert poll()[0]["scenes"] == state["scenes"]
    bj.freeze(cfg, item["id"], item["blend"])
    assert poll()[0]["status"] == "succeeded"
    assert poll() == []


def test_http_resume(scene, monkeypatch):
    cfg, m, bundle = scene
    monkeypatch.setattr(HardwareRenderEngine, "execute_bundle", simulated_engine)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for file in bundle.iterdir():
            z.write(file, file.name)
    with TestClient(create_maker2_app(cfg), headers={"X-API-Key": "test"}) as client:
        job = client.post(
            "/v1/jobs", files={"bundle": ("a.zip", buf.getvalue())}
        ).json()
        path = "/v1/jobs/" + job["job_id"]

        def wait(goal):
            for _ in range(100):
                data = client.get(path).json()
                if data["status"] == goal:
                    return
                time.sleep(0.05)
            pytest.fail(str(data))

        wait("waiting_blender")
        item = client.get(path + "/artifacts/blender_pending.json").json()[0]
        bj.freeze(cfg, item["id"], item["blend"])
        wait("succeeded")
        assert (
            client.get(path + "/artifacts/qa_report.json").json()["blender_scenes"][
                "A"
            ]["blend"]
            == item["blend"]
        )


def test_crew_schedule(tmp_path, monkeypatch):
    d = tmp_path / "director"
    d.mkdir()
    ids = "ABCD"
    write(
        d / "storyboard.json",
        {
            "plan": {
                "sequences": [
                    {
                        "shots": [
                            dict(shot_id=k, start_frame=i * 30, end_frame=i * 30 + 30)
                            for i, k in enumerate(ids)
                        ]
                    }
                ]
            }
        },
    )
    rows = [
        dict(
            shot_id=k,
            frames=[1, 15, 28],
            before="before",
            action="move",
            consequence="stop",
            benchmark="relay",
            mechanism="shift",
            camera="wide",
            handoff="stop",
        )
        for k in ids
    ]
    sheet = dict(timing="audio_locked", unplanned=[], fps=30, samples=rows)
    for mod in (crew, compose):
        monkeypatch.setattr(mod, "motion_sheet", lambda board: sheet)
    monkeypatch.setattr(
        compose,
        "stage_actions",
        lambda d, b: write(
            b / "actions.json", dict(beats=[dict(r, act_id=r["shot_id"]) for r in rows])
        ),
    )
    write(tmp_path / "common.js", "const color='red'")
    (tmp_path / "master.m4a").touch()
    recipe = tmp_path / "film.json"
    write(
        recipe,
        dict(
            slug="crew",
            title="mock",
            width=320,
            height=180,
            common="common.js",
            audio="master.m4a",
            shots={k: dict(script=k + ".js") for k in ids},
        ),
    )
    calls = []

    def invoke(prompt, timeout):
        calls.append(prompt)
        job = json.loads(prompt.splitlines()[-1])
        out = {
            "摄影作者": json.dumps(
                dict(camera=[[0, 160, 90, 1]], contact=[0.5, 0.5, 0.5])
            ),
            "三维作者": json.dumps(SPEC),
            "动作作者": "api.box(30+api.u*110,30,40,40,'red')",
        }[job["role"]]
        return str(len(calls)), crew.Answer(content=out, handoff="right")

    monkeypatch.setattr(crew, "invoke", invoke)
    from maker.maker1 import independent

    monkeypatch.setattr(
        independent, "review", lambda *args: dict(ok=True, decision="test-only")
    )

    def run(**kw):
        return crew.schedule(d, recipe, shot="B", blender=True, **kw)

    assert len(run(plan_only=True)["tasks"]) == 4 and not calls
    result = run(critique=True)
    assert len(calls) == 8
    dest = Path(result["board"]).parent
    full = run(expand=dest / "A.json")
    bundle = Path(full["bundle"])
    assert len(calls) == 9 and (bundle / "scenes/D.html").exists()
    assert (
        json.loads((bundle / "render_manifest.json").read_text())["acts"][1]["mode"]
        == "blender_scene"
    )
    assert not (bundle / ".motion-review.json").exists()
    assert not (tmp_path / "B.js").exists()


def test_crew_partial_retry(tmp_path, monkeypatch):
    calls = []

    def invoke(prompt, timeout):
        calls.append(prompt)
        if len(calls) == 2:
            raise ValueError("retry")
        return "thread", crew.Answer(
            content="api.box(0,0,30,30,'blue')", handoff="right"
        )

    monkeypatch.setattr(crew, "invoke", invoke)
    tasks = {k: ("paint", dict(duration=30, shot=k)) for k in "AB"}
    with pytest.raises(ValueError, match="retry"):
        crew.batch(tmp_path, tasks, 1, 60)
    assert len(crew.batch(tmp_path, tasks, 1, 60)) == 2
    assert len(calls) == 3


def test_alpha_composite_cache_and_rate(scene, tmp_path, monkeypatch):
    """Synthetic six-frame codec fixture. No browser rendering or Blender on Mac."""
    from maker.maker2 import engine as module

    cfg, m, bundle = scene

    def base(html, out, **kw):
        assert kw["fps"] == 30 and kw["duration_frames"] == 6
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=red:size=160x90:rate=30",
                "-frames:v",
                "6",
                "-c:v",
                "libx264",
                str(out),
            ],
            check=True,
        )

    monkeypatch.setattr(module, "render_html_frames", base)
    engine = HardwareRenderEngine(cfg)
    with pytest.raises(bj.WaitingBlender) as pending:
        engine.execute_bundle(bundle, tmp_path / "render")
    item = pending.value.pending[0]
    frozen = bj.freeze(cfg, item["id"], item["blend"])

    def render():
        return engine._render_single_act(
            act=m.acts[0],
            bundle_dir=bundle,
            work_dir=tmp_path,
            width=160,
            height=90,
            fps=30,
            duration_frames=6,
            render_mode="preview",
            encoder="cpu",
            alpha_codec="qtrle",
            crf=18,
            preset="ultrafast",
            workers=1,
            frozen_scene=frozen,
        )

    path, hit = render()
    assert not hit
    rgb = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    assert 105 < rgb[0] < 155 and 10 < rgb[2] < 48
    assert render()[1]


def test_watch_git_one_job(scene, monkeypatch):
    """Use the real CLI and a local Git repo, with the fixture scene driver."""
    import hashlib
    from typer.testing import CliRunner
    from maker.maker2.cli import app
    from maker.maker2 import git_sync

    cfg, _, bundle = scene
    repo = bundle.parents[1]
    for args in (["init", "-q"], ["config", "user.name", "fixture"],
                 ["config", "user.email", "fixture@example.invalid"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    unrelated = repo / "jobs" / "aaa_old"
    unrelated.mkdir()
    (unrelated / "render_manifest.json").write_text("invalid legacy job")

    def render(self, path, output, **kwargs):
        assert path == bundle
        result = simulated_engine(self, path, output, **kwargs)
        result.mp4_path.write_bytes(b"preview fixture")
        return result

    monkeypatch.setattr(HardwareRenderEngine, "execute_bundle", render)
    args = ["watch-git", str(repo), "--data-dir", str(cfg.data_dir), "--no-sync", "--only-job"]
    run = CliRunner().invoke
    for slug in ("", " ", "../demo", "d*"):
        assert run(app, [*args, slug, "--once"]).exit_code == 2
    assert not (repo / "results").exists()
    assert run(app, [*args, "absent", "--once"]).exit_code == 0
    assert not (repo / "results/demo").exists()
    cmd = [*args, "demo"]
    first = run(app, [*cmd, "--once"])
    assert first.exit_code == 0, first.output
    state = repo / "results/demo/rendered_state.json"
    pending = json.loads(state.read_bytes())
    assert pending["status"] == "waiting_blender"
    assert pending["received_at"] <= pending["blender_preview_at"]
    assert run(app, [*cmd, "--once"]).exit_code == 0
    assert json.loads(state.read_bytes()) == pending
    item = pending["scenes"][0]
    bj.freeze(cfg, item["id"], item["blend"])
    # Stop the continuous watcher after two polls, including the cached result.
    calls = []

    def pause(seconds):
        calls.append(seconds)
        if len(calls) == 2:
            raise SystemExit(0)

    monkeypatch.setattr(git_sync, "time", SimpleNamespace(sleep=pause))
    result = run(app, [*cmd, "--poll-sec", "3"])
    assert result.exit_code == 0, result.output
    assert calls == [3, 3]
    done = json.loads(state.read_bytes())
    assert done["status"] == "succeeded"
    assert done["received_at"] == pending["received_at"]
    assert done["blender_preview_at"] == pending["blender_preview_at"]
    assert done["blender_preview_at"] <= done["render_started_at"] <= done["render_finished_at"] <= done["completed_at"]
    assert done["mp4_sha256"] == hashlib.sha256(b"preview fixture").hexdigest()
    assert done["mp4_size_bytes"] == len(b"preview fixture")
    assert not (repo / "results/aaa_old").exists()


def test_only_job_skips_stale_clone(tmp_path, monkeypatch):
    from maker.maker2 import git_sync

    cfg = Maker2Settings(data_dir=tmp_path / "data")
    repo = tmp_path / "jobs-repo"
    job = repo / "jobs" / "demo"
    job.mkdir(parents=True)
    (job / "render_manifest.json").write_text("stale")
    monkeypatch.setattr(git_sync, "_run_git", lambda *a, **k: SimpleNamespace(returncode=1, stderr="offline"))
    assert process_git_jobs_once(repo, only_job="demo", settings=cfg) == []
    assert not (repo / "results" / "demo").exists()
