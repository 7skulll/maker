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

    first = publish()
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
