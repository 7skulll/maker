import json
import subprocess

import pytest
from playwright.sync_api import sync_playwright
from typer.testing import CliRunner

from maker.director.workflow import write
from maker.maker1 import compose
from maker.maker1.cli import app


@pytest.fixture
def project(tmp_path, monkeypatch):
    director = tmp_path / "director"
    director.mkdir()
    write(
        director / "storyboard.json",
        {
            "plan": {
                "sequences": [
                    {
                        "shots": [
                            dict(shot_id=k, start_frame=i * 30, end_frame=i * 30 + 30)
                            for i, k in enumerate("AB")
                        ]
                    }
                ]
            }
        },
    )
    monkeypatch.setattr(
        compose,
        "motion_sheet",
        lambda board: dict(timing="audio_locked", unplanned=[], fps=30),
    )

    def stage(d, b):
        write(
            b / "actions.json",
            dict(
                beats=[
                    dict(
                        act_id=k,
                        shot_id=k,
                        frames=[1, 15, 28],
                        before="蓝色",
                        action="向右移动",
                        consequence="移到右侧",
                        benchmark="relay",
                        mechanism="移动",
                        camera="固定",
                        handoff="右边",
                    )
                    for k in "AB"
                ]
            ),
        )

    monkeypatch.setattr(compose, "stage_actions", stage)
    write(tmp_path / "ink.js", "const blue='blue'")
    write(tmp_path / "x.js", "window.seen=api.frame;api.box(api.u*200,30,60,60,blue)")
    write(tmp_path / "alt.js", "api.box(100,api.u*180,60,60,'red')")
    (tmp_path / "test.wav").touch()
    recipe = tmp_path / "film.json"
    write(
        recipe,
        dict(
            slug="test_demo",
            title="演示",
            width=480,
            height=270,
            common="ink.js",
            audio="test.wav",
            shots={k: dict(script="x.js") for k in "AB"},
            variants={"other": {"A": {"script": "alt.js"}}},
        ),
    )
    return director, recipe


def test_preview_clock(project):
    root = compose.compile_shots(*project)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=240, height=135))
        page.goto((root / "scenes/B.html").as_uri())
        page.evaluate("seekFrame(14,15)")
        assert page.evaluate("seen") == 58
        page.evaluate("seekFrame(14,30)")
        assert page.evaluate("seen") == 44
        browser.close()


def test_audition_lock(project):
    from pathlib import Path

    d, recipe = project
    cli = CliRunner()
    res = cli.invoke(app, ["audition", str(d), str(recipe), "--shot", "A"])
    assert res.exit_code == 0, (res.output, res.exception)
    data = json.loads(res.output)
    board = Path(data["board"])
    assert "other" not in board.read_text()
    label = next(k for k, v in data["candidates"].items() if v["variant"] == "other")
    pick = board.with_name(label + ".json")
    assert not any(v["identical_samples"] for v in data["candidates"].values())
    assert not list(recipe.parent.rglob(".motion-review.json"))
    args = ["compose", str(d), str(recipe), "--variant", "other", "--pick", str(pick)]
    assert cli.invoke(app, args).exit_code == 0
    write(recipe.parent / "alt.js", "api.box(0,0,30,30,'red')")
    assert cli.invoke(app, args).exit_code != 0


def test_scan_cli(project, tmp_path):
    from maker.maker2.cli import app as maker2
    from maker.protocol.media import sha256

    root = compose.compile_shots(*project)
    # Small synthetic decoder fixture, hard cut at 15, no motion in shot B.
    video = tmp_path / "fixture.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=240x134:r=15:d=2,drawbox=color=white:t=fill:enable='between(n,12,14)'",
            "-c:v",
            "ffv1",
            str(video),
        ],
        check=True,
    )
    out = tmp_path / "scan"
    result = CliRunner().invoke(
        maker2, ["motion-scan", str(root), str(video), str(out)]
    )
    assert result.exit_code == 0, (result.output, result.exception)
    report = json.loads((out / "motion_scan.json").read_text())
    a, b = report["events"]
    assert report["frames"] == 30 and report["video_sha256"] == sha256(video)
    assert a["peak"] == 12 and a["status"] == "offset" and a["planned"] == 8
    assert a["sample_frames"] == [10, 11, 12, 13, 14]
    assert b["status"] == "low_change" and b["peak"] is None and b["planned"] == 23
    assert report["sheet_sha256"] == sha256(out / report["sheet"])
    from maker.maker1.git_sync import compute_bundle_digest
    from maker.maker1.motion_feedback import feedback

    state = dict(
        status="succeeded",
        job_slug="test_demo_main",
        render_mode="preview",
        git_artifacts=dict(qa_report="qa_report.json", motion_peaks=report["sheet"]),
        bundle_sha256=compute_bundle_digest(root),
    )
    write(
        out / "qa_report.json",
        dict(job_slug="test_demo_main", render_mode="preview", motion_scan=report),
    )
    assert feedback(root, out, state)["inspect"] == [a, b]
    (out / report["sheet"]).write_bytes(b"stale")
    assert feedback(root, out, state)["status"] == "stale"


def test_scan_cut_and_crop():
    from io import BytesIO
    from maker.maker2.motion_scan import measure, region

    size = (10, 10)
    box = region(size, (0.5, 0.5, 0.2))
    frames = [bytes(100), b"\xff" + bytes(99), b"\xff" * 100]
    values, samples = measure(BytesIO(b"".join(frames)), size, box, 3, {2})
    assert not any(values) and not samples
    with pytest.raises(ValueError, match="incomplete"):
        measure(BytesIO(b""), size, box, 1, set())


def test_track_geometry_and_aliased_frames():
    from io import BytesIO
    from PIL import Image
    from maker.maker2.motion_scan import measure, observations
    from maker.protocol.trajectory import Track

    data = dict(
        points=[
            [0, 0.25, 0.25],
            [2, 0.75, 0.75],
            [4, 0.5, 0.5],
            [6, 0.75, 0.5],
            [7, 0.75, 0.5],
        ],
        threshold=200,
        tolerance=0.05,
    )
    track = Track.for_act(data, 8)
    plan = observations(track, 0.5, 4, 9)
    im = Image.new("L", (100, 100))
    im.paste(255, (20, 20, 30, 30))
    buf = BytesIO(im.tobytes() * 2 + bytes(20000))
    measure(buf, im.size, (0, 0, 100, 100), 4, set(), track, plan)
    assert [r["status"] for rows in plan.values() for r in rows] == [
        "within",
        "deviation",
        "missing",
        "aliased",
        "aliased",
    ]
    assert plan[1][0]["frame"] == 10
    with pytest.raises(ValueError):
        Track.for_act(data, 7)


def test_mechanics_random_access(project):
    root = compose.compile_shots(*project)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto((root / "scenes/A.html").as_uri())
        values = page.evaluate("""()=>{
          const {drop,path,spring}=MakerMechanics;
          return [1.5,1,0,1.5,3].map(t=>drop(t,5,10,.5))
             .concat([spring(0),spring(20),path([[0,0,0],[10,1,1]],5)]);
        }""")
        assert values[0] == values[3]
        assert values[1]["velocity"] == -5 and values[1]["y"] == 5
        assert values[0]["y"] == 3.75 and values[4]["rest"]
        assert values[5:] == [0, 1, [0.5, 0.5]]
        browser.close()


def test_multiple_bursts():
    from io import BytesIO
    from maker.maker2.motion_scan import measure

    frames = [bytes([v]) * 16 for v in (0, 0, 255, 255, 255, 255, 0, 0, 0)]
    values, bursts = measure(
        BytesIO(b"".join(frames)), (4, 4), (0, 0, 4, 4), 9, set(), boundaries={5}
    )
    assert list(bursts) == [2, 6]
    assert [i for i, _ in bursts[6]] == [4, 5, 6, 7, 8]


def test_external_images_and_track(project):
    from PIL import Image

    d, recipe = project
    data = json.loads(recipe.read_text())
    Image.new("RGB", (32, 32)).save(recipe.parent / "test.png")
    data["images"] = {"art": "test.png"}
    data["shots"]["A"]["trajectory"] = dict(
        points=[[0, 0.1, 0.3], [28, 0.8, 0.3]], threshold=190, tolerance=0.05
    )
    write(recipe, data)
    root = compose.compile_shots(d, recipe)
    act = json.loads((root / "render_manifest.json").read_text())["acts"][0]
    assert act["props"]["trajectory"]["points"][0] == [0, 0.1, 0.3]
    assert (
        "images/art.png" in act["extra_assets"] and (root / "images/art.png").is_file()
    )
