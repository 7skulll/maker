"""Tests for official Jianying MCP (@capcut/jianying-mcp) STDIO client, adapter, and coexistence CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from maker.adapters.jianying_mcp import (
    JianyingEditPlan,
    JianyingMCPClient,
    JianyingMCPConfig,
    MCPTimeoutError,
    MCPToolError,
    OFFICIAL_JIANYING_MAX_ATTACHMENTS,
    StdioMCPClient,
    build_jianying_plan,
    compile_with_backend,
    execute_jianying_plan,
)
from maker.director.compiler import compile_edit
from maker.maker1.cli import app as maker1_app
from maker.maker2.cli import app as maker2_app
from maker.protocol.media import sha256
from maker.protocol.render_bundle import RenderManifest

runner = CliRunner()

FAKE_MCP_SERVER_CODE = r'''
import json
import sys
import time

TOOLS = [
    {"name": "get_jianying_installation", "description": "install"},
    {"name": "get_jianying_state", "description": "state"},
    {"name": "list_projects", "description": "projects"},
    {"name": "create_and_submit_task", "description": "create task"},
    {"name": "open_and_submit_task", "description": "open task"},
    {"name": "get_task", "description": "get task"},
    {"name": "export_video", "description": "export"},
    {"name": "cancel_task", "description": "cancel"},
]

call_count = 0

def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        send({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "jianying-hub-mcp", "version": "0.8.120-fake"},
            },
        })
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        call_count += 1
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "slow_tool":
            time.sleep(2.0)
            send({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": "{}"}]}})
            continue
        if name == "error_tool":
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": True, "content": [{"type": "text", "text": "client_upgrade_required"}]},
            })
            continue
        if name == "get_jianying_installation":
            payload = {"installed": True, "version": "11.9.1"}
        elif name == "get_jianying_state":
            payload = {"kind": args.get("kind"), "ready": True, "agentReady": True}
        elif name == "list_projects":
            payload = {"items": [{"projectId": "proj_demo_1", "name": "Demo", "kind": "editor"}]}
        elif name == "create_and_submit_task":
            payload = {
                "projectId": "proj_created_001",
                "taskId": f"task_{call_count:03d}",
                "requestId": args.get("requestId"),
                "attachmentCount": len(args.get("attachments") or []),
            }
        elif name == "open_and_submit_task":
            payload = {
                "projectId": args.get("projectId") or "proj_missing",
                "taskId": f"task_{call_count:03d}",
                "requestId": args.get("requestId"),
                "attachmentCount": len(args.get("attachments") or []),
            }
        elif name == "get_task":
            payload = {"taskId": args.get("taskId"), "kind": args.get("kind"), "status": "completed"}
        elif name == "export_video":
            payload = {
                "projectId": args.get("projectId"),
                "requestId": args.get("requestId"),
                "confirmed": args.get("confirmed"),
                "videoPath": "/tmp/exported.mp4",
            }
        elif name == "cancel_task":
            payload = {"taskId": args.get("taskId"), "canceled": True}
        else:
            payload = {"echo_tool": name, "echo_args": args}
        send({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]},
        })
'''


@pytest.fixture
def fake_mcp_server(tmp_path: Path) -> Path:
    script = tmp_path / "fake_jianying_mcp.py"
    script.write_text(FAKE_MCP_SERVER_CODE, encoding="utf-8")
    return script


@pytest.fixture
def director_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "director_demo"
    take_dir = root / "incoming" / "T1"
    take_dir.mkdir(parents=True)
    clip_a = take_dir / "shot_a.mp4"
    clip_b = take_dir / "shot_b.mp4"
    clip_a.write_bytes(b"video-bytes-a")
    clip_b.write_bytes(b"video-bytes-b")

    def fake_probe(file: Path) -> dict[str, object]:
        return {"sha256": sha256(file), "duration_ms": 6000, "extension": file.suffix}

    monkeypatch.setattr("maker.assets.footage.probe", fake_probe)

    (root / "overlay.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
    (root / "master.m4a").write_bytes(b"audio-bytes")
    edit = {
        "job_slug": "coexist_demo",
        "fps": 30,
        "master_audio_path": "master.m4a",
        "subtitles": [
            {"start_sec": 0.0, "end_sec": 1.5, "text": "第一句字幕"},
            {"start_sec": 1.5, "end_sec": 3.0, "text": "第二句字幕"},
        ],
        "acts": [
            {
                "act_id": "act1",
                "html_path": "overlay.html",
                "cuts": [
                    {
                        "shot_id": "S1",
                        "task_id": "T1",
                        "source_in_ms": 200,
                        "duration_frames": 45,
                        "fit": "crop",
                        "asset_sha256": sha256(clip_a),
                        "approved": True,
                    },
                    {
                        "shot_id": "S2",
                        "task_id": "T1",
                        "source_in_ms": 500,
                        "duration_frames": 45,
                        "fit": "pad",
                        "asset_sha256": sha256(clip_b),
                        "approved": False,
                    },
                ],
            }
        ],
    }
    (root / "edit.json").write_text(json.dumps(edit, ensure_ascii=False), encoding="utf-8")
    return root


def test_stdio_mcp_client_handshake_tools_errors_and_timeout(fake_mcp_server: Path) -> None:
    client = StdioMCPClient([sys.executable, str(fake_mcp_server)], timeout_sec=5.0)
    with client:
        assert client.server_info["name"] == "jianying-hub-mcp"
        tools = client.list_tools()
        assert len(tools) == 8
        install = client.call_tool("get_jianying_installation", {})
        assert install["data"]["installed"] is True

        with pytest.raises(MCPToolError, match="client_upgrade_required"):
            client.call_tool("error_tool", {})

        with pytest.raises(MCPTimeoutError):
            client.call_tool("slow_tool", {}, timeout_sec=0.15)


def test_director_plan_and_coexistence_with_maker2_bundle(director_fixture: Path) -> None:
    results = compile_with_backend(director_fixture, backend="both", mode="preview")
    assert [r.backend for r in results] == ["maker2", "jianying"]

    bundle_dir = results[0].artifact_path
    plan_path = results[1].artifact_path

    # V2 bundle remains portable and unpolluted (zero absolute paths in manifest)
    manifest = RenderManifest.model_validate_json((bundle_dir / "render_manifest.json").read_text())
    assert manifest.schema_version == 2
    assert not (bundle_dir / "jianying_plan.json").exists()

    # Jianying plan sits in isolated directory with host-local paths & generated SRT
    assert plan_path.parent == (director_fixture / "jianying_mcp" / "coexist_demo").resolve()
    plan = JianyingEditPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
    assert plan.source_kind == "director"
    assert plan.total_frames == 90
    assert len(plan.segments) == 2
    assert plan.segments[0].timeline_start_ms == 0
    assert plan.segments[0].timeline_end_ms == 1500
    assert plan.segments[1].timeline_start_ms == 1500
    assert plan.segments[1].timeline_end_ms == 3000
    assert plan.subtitle_srt_path is not None
    srt_text = Path(plan.subtitle_srt_path).read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:01,500" in srt_text
    assert "第一句字幕" in srt_text
    assert len(plan.batches) == 1
    assert plan.batches[0].tool_name == "create_and_submit_task"

    # Final mode enforces cut approval just like Maker V2
    with pytest.raises(ValueError, match="S2: not approved"):
        build_jianying_plan(director_fixture, mode="final")


def test_bundle_plan_resolves_external_media_library(director_fixture: Path, tmp_path: Path) -> None:
    bundle_dir = compile_edit(director_fixture, mode="preview")

    # Simulate Gitee-synced bundle without media/, while media sits in Windows MAKER2_MEDIA_LIBRARY
    media_lib = tmp_path / "windows_media_lib"
    (media_lib / "media").mkdir(parents=True)
    for f in (bundle_dir / "media").iterdir():
        (media_lib / "media" / f.name).write_bytes(f.read_bytes())
        f.unlink()

    with pytest.raises(FileNotFoundError, match="missing on this host"):
        build_jianying_plan(bundle_dir)

    plan, _ = build_jianying_plan(bundle_dir, media_root=media_lib)
    assert plan.source_kind == "bundle"
    assert not plan.missing_files
    video_atts = [a for a in plan.attachments if a.role == "video"]
    assert len(video_atts) == 2
    assert all(str(media_lib.resolve()) in a.path for a in video_atts)


def test_attachment_batching_and_project_id_chaining(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_mcp_server: Path,
) -> None:
    root = tmp_path / "many_clips"
    take_dir = root / "incoming" / "B1"
    take_dir.mkdir(parents=True)

    cuts = []
    for i in range(12):
        f = take_dir / f"clip_{i:02d}.mp4"
        f.write_bytes(f"unique-media-{i}".encode("utf-8"))
        cuts.append(
            {
                "shot_id": f"S{i:02d}",
                "task_id": "B1",
                "source_in_ms": 0,
                "duration_frames": 30,
                "fit": "crop",
                "asset_sha256": sha256(f),
                "approved": True,
            }
        )

    monkeypatch.setattr(
        "maker.assets.footage.probe",
        lambda file: {"sha256": sha256(file), "duration_ms": 5000, "extension": file.suffix},
    )
    (root / "scene.html").write_text("<html></html>", encoding="utf-8")
    (root / "voice.wav").write_bytes(b"wav")
    (root / "edit.json").write_text(
        json.dumps(
            {
                "job_slug": "twelve_clips",
                "fps": 30,
                "master_audio_path": "voice.wav",
                "acts": [{"act_id": "A1", "html_path": "scene.html", "cuts": cuts}],
            }
        ),
        encoding="utf-8",
    )

    # 12 videos + 1 audio = 13 local attachments -> 2 official batches (10 + 3)
    plan, plan_path = build_jianying_plan(root)
    assert len(plan.attachments) == 13
    assert len(plan.batches) == 2
    assert len(plan.batches[0].arguments["attachments"]) == OFFICIAL_JIANYING_MAX_ATTACHMENTS
    assert len(plan.batches[1].arguments["attachments"]) == 3
    assert plan.batches[0].tool_name == "create_and_submit_task"
    assert plan.batches[1].tool_name == "open_and_submit_task"

    cfg = JianyingMCPConfig(
        command=sys.executable,
        args_json=json.dumps([str(fake_mcp_server)]),
        timeout_sec=5.0,
    )
    session_path = plan_path.parent / "session.json"
    with JianyingMCPClient(cfg) as client:
        session = execute_jianying_plan(plan, client, session_path=session_path)

    assert session["project_id"] == "proj_created_001"
    assert len(session["batches"]) == 2
    assert session["batches"][0]["project_id"] == "proj_created_001"
    # Second batch automatically chained the projectId returned by batch 1
    assert session["batches"][1]["project_id"] == "proj_created_001"
    assert session["batches"][1]["response"]["data"]["attachmentCount"] == 3
    assert session_path.is_file()


def test_cli_coexistence_on_maker1_and_maker2(director_fixture: Path, fake_mcp_server: Path) -> None:
    server_args = json.dumps([str(fake_mcp_server)])

    # 1. Default maker1 compile-video stays 100% compatible (outputs bundle path only)
    res_default = runner.invoke(maker1_app, ["compile-video", str(director_fixture)])
    assert res_default.exit_code == 0, res_default.output
    assert res_default.stdout.strip().endswith("bundles/coexist_demo")

    # 2. maker1 compile-video --backend jianying works side by side
    res_jy = runner.invoke(
        maker1_app,
        ["compile-video", str(director_fixture), "--backend", "jianying"],
    )
    assert res_jy.exit_code == 0, res_jy.output
    plan_file = Path(res_jy.stdout.strip())
    assert plan_file.name == "jianying_plan.json"
    assert plan_file.is_file()

    # 3. maker1 jianying doctor --connect & maker2 jianying projects work identically
    res_doc = runner.invoke(
        maker1_app,
        [
            "jianying",
            "doctor",
            "--connect",
            "--check-state",
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert res_doc.exit_code == 0, res_doc.output
    doc_payload = json.loads(res_doc.stdout)
    assert doc_payload["mcp_connected"] is True
    assert doc_payload["installation"]["data"]["installed"] is True
    assert doc_payload["state"]["data"]["ready"] is True

    res_proj = runner.invoke(
        maker2_app,
        [
            "jianying",
            "projects",
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert res_proj.exit_code == 0, res_proj.output
    assert json.loads(res_proj.stdout)["data"]["items"][0]["projectId"] == "proj_demo_1"

    # 4. submit dry-run (default) then --execute
    res_dry = runner.invoke(maker1_app, ["jianying", "submit", str(plan_file)])
    assert res_dry.exit_code == 0, res_dry.output
    assert json.loads(res_dry.stdout)["dry_run"] is True

    res_exec = runner.invoke(
        maker1_app,
        [
            "jianying",
            "submit",
            str(plan_file),
            "--execute",
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert res_exec.exit_code == 0, res_exec.output
    exec_data = json.loads(res_exec.stdout)
    assert exec_data["project_id"] == "proj_created_001"
    session_file = Path(exec_data["session_path"])
    assert session_file.is_file()

    # 5. task query via session.json
    res_task = runner.invoke(
        maker1_app,
        [
            "jianying",
            "task",
            "--session",
            str(session_file),
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert res_task.exit_code == 0, res_task.output
    assert json.loads(res_task.stdout)["data"]["status"] == "completed"

    # 6. export requires explicit --confirm
    res_exp_blocked = runner.invoke(
        maker2_app,
        ["jianying", "export", "--session", str(session_file)],
    )
    assert res_exp_blocked.exit_code != 0

    res_exp_ok = runner.invoke(
        maker2_app,
        [
            "jianying",
            "export",
            "--session",
            str(session_file),
            "--confirm",
            "--resolution",
            "1080P",
            "--format",
            "MP4",
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert res_exp_ok.exit_code == 0, res_exp_ok.output
    assert json.loads(res_exp_ok.stdout)["data"]["videoPath"] == "/tmp/exported.mp4"

    # 7. cancel requires explicit --confirm & raw pass-through works
    res_cancel_blocked = runner.invoke(
        maker1_app,
        ["jianying", "cancel", "--task-id", "task_001"],
    )
    assert res_cancel_blocked.exit_code != 0

    res_raw = runner.invoke(
        maker1_app,
        [
            "jianying",
            "call",
            "get_jianying_login_state",
            "--args",
            "{}",
            "--command",
            sys.executable,
            "--server-args-json",
            server_args,
        ],
    )
    assert res_raw.exit_code == 0, res_raw.output
    assert json.loads(res_raw.stdout)["data"]["echo_tool"] == "get_jianying_login_state"


def test_maker2_rendered_outputs_and_single_mp4_to_jianying(
    tmp_path: Path,
    fake_mcp_server: Path,
) -> None:
    server_args = json.dumps([str(fake_mcp_server)])

    # 1. Simulate Windows maker2 local_outputs/<job_slug>/ with --export-acts
    out_dir = tmp_path / "local_outputs" / "jepa_demo"
    acts_dir = out_dir / "acts"
    acts_dir.mkdir(parents=True)
    (acts_dir / "01_hook.mp4").write_bytes(b"act-1-bytes")
    (acts_dir / "02_body.mp4").write_bytes(b"act-2-bytes")
    (out_dir / "jepa_demo_final.mp4").write_bytes(b"final-mp4-bytes")
    (out_dir / "jepa_demo_final_master.m4a").write_bytes(b"master-audio-bytes")
    (out_dir / "jepa_demo_final.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\n第一幕开场\n\n2\n00:00:02,000 --> 00:00:05,000\n第二幕展开\n",
        encoding="utf-8",
    )
    (out_dir / "qa_report.json").write_text(
        json.dumps(
            {
                "ok": True,
                "job_slug": "jepa_demo",
                "render_mode": "final",
                "fps": 30,
                "actual_frames": 150,
                "verify_video_output": {"probe": {"width": 1920, "height": 1080, "duration_sec": 5.0}},
            }
        ),
        encoding="utf-8",
    )
    (out_dir / "acts_manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "job_slug": "jepa_demo",
                "render_mode": "final",
                "width": 1920,
                "height": 1080,
                "fps": 30,
                "total_frames": 150,
                "final_video": "jepa_demo_final.mp4",
                "master_audio": "jepa_demo_final_master.m4a",
                "subtitles": "jepa_demo_final.srt",
                "acts": [
                    {
                        "index": 1,
                        "act_id": "hook",
                        "duration_frames": 60,
                        "transition_in": "hard_cut",
                        "transition_sec": 0.0,
                        "video_path": "acts/01_hook.mp4",
                    },
                    {
                        "index": 2,
                        "act_id": "body",
                        "duration_frames": 90,
                        "transition_in": "fade",
                        "transition_sec": 0.35,
                        "video_path": "acts/02_body.mp4",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # Default: imports per-act MP4s + master audio + SRT
    plan_acts, _ = build_jianying_plan(out_dir)
    assert plan_acts.source_kind == "rendered_acts"
    assert plan_acts.total_frames == 150
    assert len(plan_acts.segments) == 2
    assert [a.role for a in plan_acts.attachments] == ["video", "video", "audio", "subtitle"]
    assert plan_acts.subtitle_count == 2
    assert "分幕视频" in plan_acts.batches[0].arguments["user_request"]

    # With --use-final-mp4 via maker2 CLI: imports stitched final MP4 + SRT
    res_final = runner.invoke(
        maker2_app,
        ["jianying", "plan", str(out_dir), "--use-final-mp4"],
    )
    assert res_final.exit_code == 0, res_final.output
    final_summary = json.loads(res_final.stdout)
    assert final_summary["source_kind"] == "rendered_video"
    assert final_summary["attachments"] == 2  # final mp4 + srt

    # Direct single MP4 file submit via maker2 CLI
    final_mp4 = out_dir / "jepa_demo_final.mp4"
    res_mp4 = runner.invoke(
        maker2_app,
        [
            "jianying",
            "submit",
            str(final_mp4),
            "--instruction",
            "切出前 15 秒竖屏高光加花字",
            "--execute",
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert res_mp4.exit_code == 0, res_mp4.output
    assert json.loads(res_mp4.stdout)["project_id"] == "proj_created_001"


def test_maker2_engine_export_acts_manifest_without_pixel_render(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify HardwareRenderEngine(export_acts=True) persists acts/ + acts_manifest.json cleanly."""
    from maker.maker2.config import Maker2Settings
    from maker.maker2.engine import HardwareRenderEngine

    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    (bundle_dir / "a1.html").write_text("<html></html>", encoding="utf-8")
    (bundle_dir / "a2.html").write_text("<html></html>", encoding="utf-8")
    (bundle_dir / "voice.m4a").write_bytes(b"audio-data")
    manifest = {
        "schema_version": 1,
        "project_name": "act_export_demo",
        "job_slug": "act_export_demo",
        "width": 1280,
        "height": 720,
        "fps": 30,
        "render_mode": "final",
        "audio": {"master_audio_path": "voice.m4a"},
        "color_grade": {"enabled": False},
        "subtitles": [{"start_sec": 0.0, "end_sec": 1.0, "text": "测试字幕"}],
        "acts": [
            {"act_id": "intro", "html_path": "a1.html", "duration_frames": 30, "transition_in": "hard_cut", "transition_sec": 0.0},
            {"act_id": "main", "html_path": "a2.html", "duration_frames": 60, "transition_in": "hard_cut", "transition_sec": 0.0},
        ],
    }
    (bundle_dir / "render_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    engine = HardwareRenderEngine(Maker2Settings(data_dir=tmp_path / "m2data", parallel_acts=1))

    monkeypatch.setattr(engine, "_resolve_encoder", lambda req: ("cpu", "libx264"))

    def fake_single_act(self, *, act, work_dir, **kwargs):
        p = work_dir / f"fake_{act.act_id}.mp4"
        p.write_bytes(f"rendered-{act.act_id}".encode("utf-8"))
        return p, False

    def fake_concat(self, group_files, out_mp4, **kwargs):
        out_mp4.write_bytes(b"stitched")
        return "stream_copy"

    def fake_mux(vid, aud, out_mp4, **kwargs):
        out_mp4.write_bytes(b"muxed-final")

    def fake_sheet(self, video_path, out_png, **kwargs):
        out_png.write_bytes(b"png")
        return {"path": str(out_png), "count": 1, "timestamps": [0.0]}

    monkeypatch.setattr(HardwareRenderEngine, "_render_single_act", fake_single_act)
    monkeypatch.setattr(HardwareRenderEngine, "_concat_hard_cut_groups", fake_concat)
    monkeypatch.setattr(HardwareRenderEngine, "_render_contact_sheet_fast", fake_sheet)
    monkeypatch.setattr("maker.maker2.engine.mux_video_audio", fake_mux)
    monkeypatch.setattr(
        "maker.maker2.engine.verify_video_output",
        lambda *a, **k: {"ok": True, "probe": {"width": 1280, "height": 720, "duration_sec": 3.0}},
    )
    monkeypatch.setattr("maker.maker2.engine.measure_loudness", lambda *a, **k: {"integrated_lufs": -14.0})
    monkeypatch.setattr("maker.maker2.engine.extract_frame", lambda vid, ts, out, **k: out.write_bytes(b"cover"))

    out_dir = tmp_path / "rendered_out"
    res = engine.execute_bundle(bundle_dir, out_dir, export_acts=True)

    assert res.artifacts["acts_manifest"].is_file()
    assert (out_dir / "acts" / "01_intro.mp4").read_bytes() == b"rendered-intro"
    assert (out_dir / "acts" / "02_main.mp4").read_bytes() == b"rendered-main"
    assert (out_dir / "act_export_demo_final_master.m4a").read_bytes() == b"audio-data"

    # Immediately feed the Maker2 rendered output directory into Jianying MCP planner
    plan, _ = build_jianying_plan(out_dir)
    assert plan.source_kind == "rendered_acts"
    assert plan.total_frames == 90
    assert [seg.act_id for seg in plan.segments] == ["intro", "main"]
    assert plan.master_audio_path is not None
    assert plan.subtitle_count == 1

