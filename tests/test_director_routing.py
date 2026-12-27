import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from maker.director.core import compile_plan, prepare
from maker.director.export import export_tasks
from maker.director.workflow import write
from maker.maker1.cli import app

FIX = Path(__file__).parent / "fixtures/director/old_letter"
FRONT = "scan_envelope_front"
BACK = "scan_envelope_back_stamps"


@pytest.fixture
def setup_plan(tmp_path):
    request = prepare(FIX / "brief.json")
    raw = json.loads((FIX / "creative.json").read_text())
    raw.update(request_id=request["request_id"], generation={})
    for seq, key in zip(raw["sequences"], ["A", "A", "B"]):
        shot = seq["shots"][0]
        shot.update(
            asset_id=None,
            task_id=key,
            visual_source="diffusion_video",
            authenticity_label="generated_atmosphere",
        )
        raw["generation"][key] = dict(
            mode="text",
            references=[],
            prompt="空书桌上的窗影缓慢移动",
            avoid="无人物、文字或虚构证据",
            acceptance="光向一致",
            duration_seconds=10,
            cost_usd="2.25",
        )

    def publish():
        result = compile_plan(request, raw)
        write(tmp_path / "storyboard.json", result)
        return result

    return request, raw, publish


@pytest.mark.parametrize(
    "mode,refs",
    [
        ("text", []),
        ("image", [BACK]),
        ("first_last", [BACK, FRONT]),
        ("multi_reference", [FRONT, BACK]),
    ],
)
def test_parallel_and_reuse(tmp_path, setup_plan, mode, refs):
    _, raw, publish = setup_plan
    raw["generation"]["A"].update(mode=mode, references=refs)
    publish()
    result = export_tasks(tmp_path)
    assert result["pending_usd"] == "4.50"
    assert len(result["jobs"]["A"]["uses"]) == 2
    assert len(result["card_hashes"]) == 2
    assert [r["asset_id"] for r in result["jobs"]["A"]["references"]] == refs
    assert result == export_tasks(tmp_path)


def test_dependency_and_selection(tmp_path, setup_plan):
    _, raw, publish = setup_plan
    raw["generation"]["B"].update(mode="image", references=["task:A"])
    publish()
    assert export_tasks(tmp_path)["jobs"]["B"]["status"] == "waiting"
    take = tmp_path / "incoming/A/test.mp4"
    take.write_bytes(b"synthetic take")
    cmd = [
        "export-tasks",
        str(tmp_path),
        "--select",
        "A",
        "--take",
        "incoming/A/test.mp4",
    ]
    assert CliRunner().invoke(app, cmd).exit_code == 0
    publish()
    result = export_tasks(tmp_path)
    assert result["jobs"]["A"]["status"] == "selected"
    assert result["jobs"]["B"]["status"] == "ready"
    assert result["pending_usd"] == "2.25"
    assert set(result["card_hashes"]) == {"B.md"}
    raw["generation"]["A"]["prompt"] = "改构图"
    publish()
    assert export_tasks(tmp_path)["jobs"]["A"]["status"] == "recheck"
    raw["generation"]["A"]["prompt"] = "空书桌上的窗影缓慢移动"
    publish()
    assert export_tasks(tmp_path)["jobs"]["A"]["status"] == "selected"
    take.write_bytes(b"replacement")
    assert export_tasks(tmp_path)["jobs"]["B"]["status"] == "waiting"


@pytest.mark.parametrize(
    "limit,reserved,allow", [(0, 0, True), (6, 2, True), (6, 0, False)]
)
def test_budget(tmp_path, setup_plan, limit, reserved, allow):
    request, raw, publish = setup_plan
    publish()
    export_tasks(tmp_path)
    note = tmp_path / "generation/cards/note.md"
    note.write_text("manual")
    request["brief"]["budget"].update(
        generation_budget_usd=limit, estimated_spend_usd=reserved, allow_diffusion=allow
    )
    publish()
    result = export_tasks(tmp_path)
    assert result["blocked"] and not result["card_hashes"]
    assert result["routes"]["S1"]["fallback"]
    assert list(note.parent.iterdir()) == [note]


@pytest.mark.parametrize(
    "bad",
    ["cycle", "missing", "traversal", "evidence", "short", "extra", "count", "unknown"],
)
def test_invalid(setup_plan, bad):
    request, raw, publish = setup_plan
    a = raw["generation"]["A"]
    if bad == "cycle":
        a.update(mode="image", references=["task:A"])
    if bad == "missing":
        a.update(mode="image", references=["absent"])
    if bad == "traversal":
        request["brief"]["available_assets"][0]["rel_path"] = "../file"
    if bad == "evidence":
        raw["sequences"][0]["shots"][0]["authenticity_label"] = "real_evidence"
    if bad == "short":
        a["duration_seconds"] = 1
    if bad == "extra":
        raw["generation"]["C"] = a
    if bad == "count":
        a["mode"] = "first_last"
    if bad == "unknown":
        del raw["generation"]["A"]
    with pytest.raises(ValueError):
        publish()


def test_symlink(tmp_path, setup_plan):
    setup_plan[2]()
    export_tasks(tmp_path)
    (tmp_path / "incoming/A/out").symlink_to(FIX.resolve() / "brief.json")
    with pytest.raises(ValueError, match="Outside"):
        export_tasks(tmp_path, "A", "incoming/A/out")


def test_committed_cost_is_not_released(tmp_path, setup_plan):
    request, _, publish = setup_plan
    publish()
    export_tasks(tmp_path)
    (tmp_path / "incoming/A/test.mp4").write_bytes(b"candidate")
    export_tasks(tmp_path, "A", "incoming/A/test.mp4")
    request["brief"]["budget"]["estimated_spend_usd"] = 2
    publish()
    result = export_tasks(tmp_path)
    assert result["blocked"] and result["total_usd"] == "6.50"
    assert result["selected_usd"] == result["pending_usd"] == "2.25"


def test_locked_generation(tmp_path, setup_plan):
    request, raw, publish = setup_plan
    raw["sequences"][0]["shots"][0].update(locked=True, lock_reason="approved")
    request["previous"] = publish()
    raw["generation"]["A"]["prompt"] = "替换主体"
    with pytest.raises(ValueError, match="Locked shot"):
        publish()
