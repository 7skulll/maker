import pytest
from typer.testing import CliRunner
from maker.director.export import read
from maker.director.workflow import write, direct
from maker.director.review import review, cut_checks
from maker.contracts.director import DirectorPlan
from maker.maker1.cli import app
from pathlib import Path

BASE = Path(__file__).parent / "fixtures/director"


def produce(out, topic="lunar_phases", style="cinematic_science/v1", change=None):
    folder = BASE / topic
    brief = folder / "brief.json"
    raw = read(folder / "creative.json")
    if topic == "lunar_phases":
        data = read(brief)
        data["available_assets"] = []
        brief = out / "brief.json"
        write(brief, data)
        (out / "subtitles.srt").write_bytes((folder / "subtitles.srt").read_bytes())
        for seq in raw["sequences"]:
            seq["shots"][0].pop("asset_id")
            raw["concepts"][seq["sequence_id"]]["chosen"]["availability"] = "按坐标绘制"
    req = direct(brief, output=out, style=style)
    if style == "ink_archive/v1":
        raw["art_direction"] = (
            "白底墨线，保留原始颜色，朱红只标观察位置。尺寸与时间按示意压缩，虚构材料不作史实。"
        )
        for seq in raw["sequences"]:
            shot = seq["shots"][0]
            shot["camera_angle"] = "正投影"
            shot["beats"][0]["action"] += "，在左栏保留整体位置，右栏以墨线定位细节"
    if change:
        change(raw)
    raw["request_id"] = read(req)["request_id"]
    response = req.parent / "response.json"
    write(response, raw)
    return direct(brief, response, out, style).parent


def decide(root, action, target, reason):
    r = read(root / "review.json")
    path = root / "decisions.json"
    write(
        path,
        dict(
            stamp=r["stamp"],
            history_id=r["history_id"],
            actions=[dict(action=action, target=target, reason=reason)],
        ),
    )
    return path


@pytest.mark.parametrize("topic", ["lunar_phases", "old_letter"])
@pytest.mark.parametrize("style", ["cinematic_science/v1", "ink_archive/v1"])
def test_two_topics(tmp_path, topic, style):
    root = produce(tmp_path, topic, style)
    result = CliRunner().invoke(
        app, ["review-plan", str(root), "--assets", str(BASE / topic)]
    )
    r = read(root / "review.json")
    assert "pending-media" in {f["finding_id"] for f in r["findings"]}
    assert result.exit_code == (1 if topic == "old_letter" else 0)
    if topic == "old_letter":
        assert r["errors"] == ["timing"]
        assert [
            f["start_frame"]
            for f in r["findings"]
            if f["finding_id"].startswith("gap-")
        ] == [135, 285]
        assert "data:image/png;base64," in (root / "review.html").read_text()
    else:
        assert not r["budget"]["jobs"]
        assert all(s["source"] == "diagram" for s in r["budget"]["routes"].values())
        assert "月食" in (root / "review.html").read_text()


def test_cut_adapter(tmp_path):
    plan = DirectorPlan.model_validate(
        read(produce(tmp_path) / "storyboard.json")["plan"]
    )
    shots = plan.iter_shots()
    for shot in shots:
        shot.shot_scale = "同景别"
    cuts, var, slides = cut_checks(shots, {}, plan.fps)
    assert cuts["ok"] and cuts["total_duration_sec"] == 15
    assert not var["ok"] and not slides["warnings"]


def test_return_verify(tmp_path):
    def inject(raw):
        s = raw["sequences"][1]["shots"][0]
        s["shot_scale"] = "全景"
        raw["staging"]["S2"]["axis"] = "反向"

    root = produce(tmp_path, change=inject)
    f = next(f for f in review(root)["findings"] if f["finding_id"] == "cut-120")
    assert "True" in f["message"] and "axis" in f["message"]
    path = decide(root, "keep", "cut-120", "保留相同景别作对照")
    assert any(f.get("kept") for f in review(root, path)["findings"])
    with pytest.raises(ValueError, match="Stale"):
        review(root, path)
    review(root, decide(root, "return", "S2", "修正方向"))
    assert CliRunner().invoke(app, ["export-tasks", str(root)]).exit_code != 0
    with pytest.raises(ValueError, match="unrevised"):
        review(root, decide(root, "verify", "S2", "复核"))
    produce(tmp_path)
    assert "修正方向" in read(root / "request.json")["feedback"]
    assert review(root)["pending"] == ["S2"]
    assert not review(root, decide(root, "verify", "S2", "运动轴已统一"))["errors"]
    assert CliRunner().invoke(app, ["export-tasks", str(root)]).exit_code == 0


def test_evidence_and_estimated(tmp_path):
    root = produce(tmp_path, "old_letter")
    runner = CliRunner()
    args = ["export-tasks", str(root)]
    assert runner.invoke(app, args).exit_code != 0
    assert runner.invoke(app, args + ["--draft"]).exit_code == 0
    pkg = read(root / "storyboard.json")
    pkg["plan"]["overlays"][1]["content"] = "自行推断路线"
    write(root / "storyboard.json", pkg)
    assert runner.invoke(app, args + ["--draft"]).exit_code != 0
    assert "gap-1" in read(root / "review.json")["errors"]
    assert "missing-S2" in review(root, assets=tmp_path)["errors"]


def test_budget_error(tmp_path):
    def inject(raw):
        s = raw["sequences"][2]["shots"][0]
        s.update(
            visual_source="diffusion_video",
            authenticity_label="simulation",
            task_id="X",
        )
        raw["generation"] = {
            "X": dict(
                mode="text",
                prompt="测试",
                avoid="无文字",
                acceptance="稳定",
                duration_seconds=10,
                cost_usd="3",
            )
        }

    root = produce(tmp_path, change=inject)
    assert review(root)["errors"] == ["budget-225"]
    assert CliRunner().invoke(app, ["export-tasks", str(root)]).exit_code != 0
    assert not (root / "generation/cards/X.md").exists()


def test_checked_inventory_cannot_be_skipped(tmp_path):
    root = produce(tmp_path, "old_letter")
    assert "missing-S1" in review(root, assets=tmp_path)["errors"]
    result = CliRunner().invoke(app, ["export-tasks", str(root), "--draft"])
    assert result.exit_code != 0
    assert not (root / "generation/manifest.json").exists()


def test_embedded_text_escapes_script(tmp_path):
    def inject(raw):
        raw["art_direction"] = "</script><script>alert(1)</script>"

    root = produce(tmp_path, change=inject)
    review(root)
    assert "</script><script>alert" not in (root / "review.html").read_text()


def test_unchanged_shot_cannot_close_return(tmp_path):
    root = produce(tmp_path)
    review(root)
    review(root, decide(root, "return", "S1", "重新标明焦点"))
    produce(tmp_path)
    review(root)
    with pytest.raises(ValueError, match="unchanged"):
        review(root, decide(root, "verify", "S1", "原样提交"))


def test_repeated_outcome_and_unmapped_art(tmp_path):
    from maker.director.review import inspect

    root = produce(tmp_path)
    pkg = read(root / "storyboard.json")
    seq, *others = pkg["plan"]["sequences"]
    seq["end_frame"] = others[-1]["end_frame"]
    for other in others:
        seq["shots"].extend(other["shots"])
    pkg["plan"]["sequences"] = [seq]
    pkg["brief"]["available_assets"] = [dict(asset_id="art", kind="image")]
    for shot in seq["shots"]:
        beat = shot["beats"][0]
        beat["action"] = beat["focus_target"]
        beat["state_change"] = "回到同一个结论"

    def warnings():
        return {f["finding_id"] for f in inspect(root, pkg)[0] if f["severity"] == "warning"}

    key = f"motion-{seq['start_frame']}"
    assert {key, "unmapped-images"} <= warnings()
    beat["state_change"] = "暗面移动到右侧"
    pkg["brief"]["available_assets"] = []
    assert not {key, "unmapped-images"} & warnings()


def test_motion_from_lunar_plan_to_bundle(tmp_path):
    from maker.director.motion import stage_actions
    from maker.maker1.action_review import parse_beats

    def arrange(raw):
        shot = raw["sequences"][1]["shots"][0]
        raw["staging"][shot["shot_id"]]["motion"] = [dict(
            beat_id="BS2", frames=[120, 159, 220], before="地球挡光的猜测",
            camera="固定光线后沿交界线推进", sound="第159帧停声",
            presenter="指向亮面，150帧退出",
        )]

    root = produce(tmp_path, change=arrange)
    sheet = read(root / "motion_plan.json")
    assert sheet["samples"][0]["focus"] == "明暗交界线"
    report = review(root)
    ids = {f["finding_id"] for f in report["findings"]}
    assert "sample-0" in ids and "sample-120" not in ids
    assert "指向亮面" in (root / "review.html").read_text()
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    manifest = dict(job_slug="lunar", project_name="月相", fps=sheet["fps"], acts=[
        dict(act_id=key, duration_frames=duration, html_path="scene.html",
             transition_in="hard_cut", mode="opaque_html")
        for key, duration in [("A", 120), ("B", sheet["frames"] - 120)]
    ])
    write(bundle / "render_manifest.json", manifest)
    result = CliRunner().invoke(app, ["stage-actions", str(root), str(bundle)])
    assert result.exit_code == 0, result.output or result.exception
    path = stage_actions(root, bundle)
    sample = parse_beats(path.read_bytes(), {"B": 330})[0]
    assert sample.frames == (0, 39, 100) and sample.act_id == "B"
    assert read(path)["beats"][0]["global_frames"] == [120, 159, 220]
    write(path, {"manual": True})
    with pytest.raises(ValueError, match="已有"):
        stage_actions(root, bundle)
    assert read(path) == {"manual": True}
    manifest["fps"] += 1
    write(bundle / "render_manifest.json", manifest)
    with pytest.raises(ValueError, match="帧率"):
        stage_actions(root, bundle)


@pytest.mark.parametrize("frames", [[0, 4, 120], [3, 3, 6], [1, 111, 116]])
def test_motion_rejects_wrong_shot_or_hold(tmp_path, frames):
    def arrange(raw):
        shot = raw["sequences"][0]["shots"][0]
        raw["staging"][shot["shot_id"]]["motion"] = [
            dict(beat_id="BS1", frames=frames, before="地影", camera="固定", sound="静默")
        ]
    with pytest.raises(ValueError, match="动作三帧"):
        produce(tmp_path, change=arrange)
