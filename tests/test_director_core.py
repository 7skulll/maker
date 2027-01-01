import json
from pathlib import Path

import pytest
from typer.testing import CliRunner
from maker.maker1.cli import app
from maker.director.core import prepare, compile_plan

BASE = Path(__file__).parent / "fixtures/director"


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


@pytest.mark.parametrize(
    "topic,mode", [("old_letter", "estimated"), ("lunar_phases", "audio_locked")]
)
def test_direct(tmp_path, topic, mode):
    folder = BASE / topic
    args = ["direct", str(folder / "brief.json"), "--output", str(tmp_path)]
    runner = CliRunner()

    def run(*extra):
        result = runner.invoke(app, args + list(extra))
        assert result.exit_code == 0, result.output or result.exception
        return Path(result.output.strip())

    path = run()
    data = read(folder / "creative.json")
    response = tmp_path / "response.json"

    def publish():
        data["request_id"] = read(path)["request_id"]
        response.write_text(json.dumps(data))
        return read(run("--response", str(response)))

    assert (path.parent / read(path)["benchmarks"]["swap"]["strip"]).is_file()
    if mode == "audio_locked":
        data["request_id"] = read(path)["request_id"]
        response.write_text(json.dumps(data))
        denied = runner.invoke(app, args + ["--response", str(response)])
        assert denied.exit_code != 0 and "staging.motion" in denied.output
        assert not (path.parent / "storyboard.json").exists()
        for key, frames, ref, mechanism in [
            ("S1", [0, 55, 104], "relay", "跟随月球沿轨道离开地影"),
            ("S2", [120, 155, 209], "scale", "推近球面，平行光保持在左侧"),
            ("S3", [225, 310, 434], "trace", "观察窗亮面随轨道位置变化"),
        ]:
            data["staging"][key]["motion"] = [dict(
                beat_id="B" + key, frames=frames, before="地月轨道保持可见",
                camera="俯视轨道，跟随月球中心", sound="仅旁白",
                benchmark=ref, mechanism=mechanism)]
        response.write_text(json.dumps(data))
        denied = runner.invoke(app, args + ["--response", str(response)])
        assert denied.exit_code != 0 and "跨镜" in denied.output
        data["staging"]["S3"]["motion"][0]["continuity"] = dict(
            from_shot="S1", anchor="地影边界与轨道交点", baseline="月球远离地影",
            trigger="沿同一轨道移至上弦", result="观察窗亮起半圆",
            camera_path="从月表后退到轨道小图，再停在观察窗", media="程序绘制同步双视角")
    first = publish()
    events = (path.parent / "production_time.jsonl").read_text().splitlines()
    assert [json.loads(line)["step"] for line in events] == ["request", "storyboard"]
    if mode == "audio_locked":
        assert read(path.parent / "pilot_plan.json")["target"]["shot_id"] == "S3"
        sheet = read(path.parent / "motion_plan.json")
        assert sheet["samples"][-1]["cut_frame"] == 225
    assert first["plan"]["timing_mode"] == mode
    assert len(first["links"]) == 2 and len(first["rhythm"]) == 3
    assert (path.parent / "art_direction.md").exists()
    assert read(path.parent / "narrative.json")[0]["decision"]["rationale"]
    args.extend(["--style", "ink_archive/v1", "--feedback", "保留坐标，改用墨线"])
    run()
    assert runner.invoke(app, args + ["--response", str(response)]).exit_code != 0
    data["art_direction"] = "白底墨线，朱红标出当前观察位置，原件保留原色和上下文"
    data["sequences"][0]["shots"][0]["beats"][0]["action"] += "，在边栏绘制定位墨线"
    second = publish()
    assert second["plan"]["revision"] == 2
    assert second["brief"]["script"] == first["brief"]["script"]
    assert second["plan"]["audio_timeline"] == first["plan"]["audio_timeline"]
    assert second["plan"]["sequences"] != first["plan"]["sequences"]
    assert read(path.parent / "revisions/0001.json") == first


@pytest.mark.parametrize(
    "failure", ["duplicate", "sync", "lock", "focus", "cue", "style", "continuity"]
)
def test_review(failure):
    folder = BASE / "old_letter"
    req = prepare(folder / "brief.json")
    raw = read(folder / "creative.json")
    raw["request_id"] = req["request_id"]
    shot = raw["sequences"][0]["shots"][0]
    if failure == "duplicate":
        d = raw["concepts"]["S1"]
        d["chosen"] = d["rejected"]
    if failure == "sync":
        raw["sound_events"][0].update(kind="sfx_sync", start_frame=3)
    if failure == "focus":
        shot["beats"][0]["focus_target"] = " "
    if failure == "cue":
        shot["cue_ids"] = []
    if failure == "continuity":
        raw["staging"]["S2"]["axis"] = "反转"
        assert (
            compile_plan(req, raw)["plan"]["review_findings"][0]["start_frame"] == 135
        )
        return
    if failure in ("lock", "style"):
        shot.update(locked=True, lock_reason="保留")
        prev = compile_plan(req, raw)
        req = prepare(folder / "brief.json", "ink_archive/v1", prev)
        raw["request_id"] = req["request_id"]
        if failure == "lock":
            shot["subject"] = "替换"
    with pytest.raises(ValueError):
        compile_plan(req, raw)


@pytest.mark.parametrize(
    "style,title",
    [
        ("paper_stage/v1", "纸模剧场"),
        ("dusk_cel/v1", "暮色手绘"),
        ("riso_cut/v1", "双色套印"),
    ],
)
def test_style_handbook_in_director_request(style, title):
    folder = BASE / "old_letter"
    req = prepare(folder / "brief.json", style, None)
    book = req["handbook"]
    assert book.index("# cinematic_science/v1") < book.index("# " + style)
    assert title in book
    raw = read(folder / "creative.json")
    raw["request_id"] = req["request_id"]
    assert compile_plan(req, raw)["plan"]["style_version"] == style
