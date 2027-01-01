"""Exercise real maker1 commands with an isolated, short Canvas scene."""
import json

from typer.testing import CliRunner

from maker.director.workflow import write
from maker.maker1.cli import app
from maker.maker1.motion_gate import evaluate, require_review
from maker.maker1.bundler import load_manifest


def fixture(root, moving):
    root.mkdir()
    write(root / "render_manifest.json", dict(
        job_slug="motion_demo", project_name="动作样片", width=480, height=270,
        fps=30, render_mode="preview",
        acts=[dict(act_id="A", duration_frames=121, html_path="scene.html")]))
    write(root / "actions.json", dict(beats=[dict(
        act_id="A", frames=[0,60,120], before="方块居左", action="方块向右移动",
        consequence="方块抵达右端", benchmark="relay", mechanism="沿水平轨迹到达右侧",
        camera="固定全景保留起点和终点", handoff="右边缘接下镜")]))
    write(root / "scene.html", """<style>*{margin:0}</style><canvas width="480" height="270"></canvas>
    <script>window.seekFrame=f=>{
      let c=document.querySelector('canvas').getContext('2d');
      c.fillStyle='navy';c.fillRect(0,0,480,270);
      c.fillStyle='orange';c.fillRect(60+STEP,110,46,46);
      c.font='28px sans-serif';c.fillText(String(f),110,180)
    }; seekFrame(0)</script>""".replace("STEP", "f*2.5" if moving else "0"))


def test_real_motion_and_stale_receipt(tmp_path, monkeypatch):
    from maker.maker1 import independent
    calls = []

    def reviewer(images):
        calls.append(len(images))
        return "separate-thread", independent.Verdict(
            decision="pass", action=4, continuity=4, discovery=3,
            opening="左起的橙色方块位置清晰", middle="方块越过中间区域",
            ending="方块停在右侧边缘", reference_gap="保留参照路径没有立体感",
            history_gap="没有历史镜头的变形反馈", recommendation="保持主体落点可辨认")
    monkeypatch.setattr(independent, "judge", reviewer)
    root = tmp_path / "bundle"
    fixture(root, True)
    run = CliRunner().invoke
    audit = ["audit", str(root)]
    result = run(app, audit)
    assert result.exit_code == 1, result.output or result.exception
    report = json.loads(result.output)
    assert report["technical_ok"] and not report["ok"]
    assert not run(app, ["pack", str(root)]).exit_code == 0
    form = root / "_layer1_stills/motion_review.json"
    data = json.loads(form.read_text())
    row = data["shots"]["000-A"]
    assert not row["risks"]
    row.update(observed="橙色方块从左侧经过中间停在右侧", comparison="与射线案例相同可追踪单一主体",
               handoff_observed="结尾方块停在右边，末镜无需接续", inspection="recorded")
    write(form, data)
    result = run(app, audit + ["--review", str(form)])
    assert result.exit_code == 0, result.output or result.exception
    assert run(app, ["pack", str(root)]).exit_code == 0
    archive = tmp_path / "motion_demo_bundle.zip"
    require_review(archive, "preview")
    assert len(calls) == 2
    # Even a previous pass on unchanged bytes cannot override the release reviewer.
    def reject(images):
        thread, verdict = reviewer(images)
        return thread, verdict.model_copy(update={"discovery": 1})
    monkeypatch.setattr(independent, "judge", reject)
    assert run(app, ["pack", str(root)]).exit_code == 2
    from maker.maker1.motion_gate import verify_release
    import pytest
    with pytest.raises(ValueError, match="独立"):
        verify_release(archive, "preview")
    archive.write_bytes(b"changed")
    assert run(app, ["submit", str(archive)]).exit_code == 2
    (root / "scene.html").write_text("changed")
    assert run(app, ["pack", str(root)]).exit_code == 2
    assert run(app, ["push-git", str(root), "--repo", str(tmp_path / "jobs")]).exit_code == 2
    assert not (tmp_path / "jobs").exists()


def test_only_changing_text_fails_even_with_matching_form(tmp_path):
    root = tmp_path / "bundle"
    fixture(root, False)
    result = CliRunner().invoke(app, ["audit", str(root)])
    assert result.exit_code == 1, result.output or result.exception
    report = json.loads(result.output)
    row = report["action_review"]["rows"][0]
    assert not row["repeated_frame"]
    assert row["changes"] == [0,0] and row["holds"]
    report["ok"] = True
    form, _ = evaluate(load_manifest(root), report, "test")
    form["shots"]["000-A"].update(inspection="recorded", observed="数字不断变化中",
        comparison="判断与参考片相符", handoff_observed="数字变化到片尾", risk_resolution="用文字说明全部变化")
    _, errors = evaluate(load_manifest(root), report, "test", form)
    assert any("去字后无变化" in e for e in errors)


def test_return_strip_and_review(tmp_path):
    from maker.director.continuity import link_errors
    from PIL import Image

    root = tmp_path / "bundle"
    fixture(root, True)
    data = json.loads((root / "actions.json").read_text())
    first = data["beats"][0]
    first.update(shot_id="S1", frames=[0, 12, 28])
    other = dict(first, shot_id="S2", frames=[30, 41, 59])
    last = dict(first, shot_id="S3", frames=[61, 90, 120], cut_frame=60)
    rows = [first, other, last]
    assert link_errors(rows)
    last["continuity"] = dict(
        from_shot="S3", anchor="橙色方块", baseline="在左侧",
        trigger="沿水平线移动", result="到达右侧", camera_path="固定广角", media="代码绘制")
    assert link_errors(rows)
    last["continuity"]["from_shot"] = "S1"
    assert not link_errors(rows)
    write(root / "actions.json", dict(beats=rows))
    result = CliRunner().invoke(app, ["audit", str(root)])
    assert result.exit_code == 1, result.output or result.exception
    audit = json.loads(result.output)
    row = audit["action_review"]["rows"][-1]
    assert row["cut_pair"] == [["A",59],["A",60]]
    out = root / "_layer1_stills"
    with Image.open(out / row["comparison_strip"]) as strip:
        assert strip.width == 4*416
        assert strip.getpixel((120,110))[0] > 180
        assert strip.getpixel((3*416+330,110))[0] > 180
    assert row["comparison_strip"] in (out / "motion_review.html").read_text()
    form = json.loads((out / "motion_review.json").read_text())
    audit["ok"] = True
    manifest = load_manifest(root)
    _, errors = evaluate(manifest, audit, form["input"], form)
    assert any("anchor_observed" in error for error in errors)
    assert any("change_observed" in error for error in errors)
    for key, answer in form["shots"].items():
        answer["inspection"] = "recorded"
        for field in ("observed", "comparison", "handoff_observed", "risk_resolution",
                      "anchor_observed", "change_observed"):
            answer[field] = f"fixture {key} {field}"
    assert not evaluate(manifest, audit, form["input"], form)[1]


def test_nonwaivable_floor():
    from types import SimpleNamespace as NS
    from maker.maker1.independent import floors
    m = NS(acts=[NS(act_id="A", duration_frames=1650, mode="opaque_html")], fps=30)
    rows = [dict(act_id="A", changes=[.1,.2], risks=[], holds={str(a): b},
                 hold_reason="必须阅读", risk_resolution="我已批准")
            for a,b in [(90,210),(240,360),(1200,1320),(1380,1470)]]
    result = floors(m, rows)
    assert result["held_seconds"] == 15 and result["errors"]
    assert not floors(m, rows[:1])["errors"]
    for row in rows:
        row.update(holds={}, changes=[0,.001], risks=["连续重复套版"])
    assert len(floors(m, rows)["errors"]) == 2


def test_independent_rejects_same_session_and_unavailable(monkeypatch):
    from maker.maker1 import independent
    from types import SimpleNamespace as NS
    m = NS(acts=[NS(act_id="A", duration_frames=90, mode="opaque_html")], fps=30)
    row = dict(act_id="A", changes=[.1,.1], risks=[], holds={})
    audit = {"action_review": {"rows":[row]}}
    monkeypatch.setenv("CODEX_THREAD_ID", "author")
    monkeypatch.setattr(independent, "evidence", lambda *args: [])
    monkeypatch.setattr(independent, "judge", lambda images: ("author", None))
    assert independent.check(m, audit, None, True)
    def unavailable(images):
        raise FileNotFoundError("no reviewer")
    monkeypatch.setattr(independent, "judge", unavailable)
    assert independent.check(m, audit, None, True)
    assert audit["independent_review"]["decision"] == "unavailable"


def test_incremental_cli(tmp_path):
    root = tmp_path / "bundle"
    fixture(root, True)
    manifest = root / "render_manifest.json"
    actions = root / "actions.json"
    m = json.loads(manifest.read_text())
    b = json.loads(actions.read_text())["beats"][0]
    ids = "ABCDE"
    for key in ids:
        (root / f"{key}.html").write_bytes((root / "scene.html").read_bytes())
    m["acts"] = [dict(m["acts"][0], act_id=k, html_path=f"{k}.html") for k in ids]
    write(manifest, m)
    write(actions, dict(beats=[dict(b, act_id=k, shot_id=k) for k in ids]))

    def checked(*args):
        result = CliRunner().invoke(app, ["audit", str(root), *args])
        assert result.exit_code == 1, result.exception
        report = json.loads(result.output)
        assert report["technical_ok"] and not report["ok"]
        return report["timings"]["checked"]

    assert checked() == list(ids)
    assert checked() == []
    c = root / "C.html"
    c.write_text(c.read_text().replace("orange", "green"))
    assert checked() == list("BCD")
    (root / "_layer1_stills/action_002.jpg").write_bytes(b"broken")
    assert checked() == list("BCD")
    (root / "world.js").write_text("// shared")
    assert checked() == list(ids)
    assert checked("--fresh") == list(ids)


def test_pilot_scope_and_drafts(tmp_path):
    from maker.maker1.iteration import affected, track
    from maker.maker1.pilot import select
    rows = [dict(shot_id=k, act_id=k, frames=[1,2,3]) for k in "ABCDE"]
    rows[3]["continuity"] = {"from_shot":"A"}
    assert select(rows,"auto") == set("ABCDE")
    assert affected("ABCDE", {"A"}, rows) == set("ABD")
    review = {"shots":{"000-A":dict(observed="visible", inspection="recorded", score=4)}}
    track(tmp_path, rows[:1], "old", review)
    assert track(tmp_path, rows[:1], "new") == {"000-A":{"observed":"visible"}}
    rows[0]["frames"][0] = 0
    assert not track(tmp_path, rows[:1], "new")


def test_pilot_never_signs_and_no_same_cut_retry(tmp_path, monkeypatch):
    from maker.maker1 import independent
    from maker.maker1.motion_gate import receipt
    from maker.maker1 import pilot
    import pytest
    root = tmp_path / "trial"
    fixture(root, True)
    monkeypatch.setattr(independent, "review", lambda *a: {"ok":True, "decision":"pass"})
    result = pilot.run(root, "auto", True)
    assert result["acts"] == ["A"] and not receipt(root).exists()
    with pytest.raises(ValueError, match="已试审"):
        pilot.run(root, "A", True)


def test_motion_kit_preserves_custom_code(tmp_path):
    run = CliRunner().invoke
    args = ["init-motion", str(tmp_path)]
    assert run(app, args).exit_code == 0
    kit = tmp_path / "vendor/stagekit.js"
    assert "function travel" in kit.read_text()
    kit.write_text("custom")
    assert run(app, args).exit_code != 0
    assert kit.read_text() == "custom"


def test_compose_shots_with_contact(tmp_path, monkeypatch):
    from maker.maker1 import compose
    director = tmp_path / "director"
    director.mkdir()
    write(director / "storyboard.json", {"plan":{"sequences":[{"shots":[
        dict(shot_id=k,start_frame=i*30,end_frame=i*30+30) for i,k in enumerate("AB")]}]}})
    monkeypatch.setattr(compose,"motion_sheet",lambda board:dict(timing="audio_locked",unplanned=[],fps=30))
    def stage(d,b):
        write(b / "actions.json",dict(beats=[dict(
            act_id=k, shot_id=k, frames=[1,15,28], before="蓝色",action="向右移动",
            consequence="移到右侧",benchmark="relay",mechanism="移动",camera="固定",
            handoff="右边") for k in "AB"]))
    monkeypatch.setattr(compose,"stage_actions",stage)
    write(tmp_path/"ink.js","const blue='blue'")
    write(tmp_path/"x.js","api.box(api.u*200,30,60,60,blue)")
    (tmp_path/"test.wav").touch()
    recipe = tmp_path/"film.json"
    write(recipe,dict(slug="test_demo",title="演示",width=480,height=270,common="ink.js",
        audio="test.wav",shots={k:dict(script="x.js") for k in "AB"},
        variants={"wide":{"A":{"camera":[[0,240,135,.8]]}}}))
    b=compose.compile_shots(director,recipe)
    assert (b.parent/"preview.html").exists()
    alt=compose.compile_shots(director,recipe,"wide")
    assert (b/"scenes/A.html").read_bytes() != (alt/"scenes/A.html").read_bytes()
    assert (b/"scenes/B.html").read_bytes() == (alt/"scenes/B.html").read_bytes()
    result=CliRunner().invoke(app,["audit",str(b)])
    report=json.loads(result.output)
    assert report["technical_ok"] and not report["ok"]
    assert report["action_review"]["rows"][0]["burst_frames"]==list(range(13,18))
