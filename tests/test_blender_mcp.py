"""Tests for the official Blender Lab MCP adapter and maker2 CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from typer.testing import CliRunner

from maker.adapters.blender_mcp import (
    BlenderMCPClient,
    BlenderMCPConfig,
    probe_blender_runtime,
)
from maker.maker2.cli import app as maker2_app

runner = CliRunner()

FAKE_BLENDER_MCP_SERVER = r'''
import json
import sys

TOOLS = [
    {"name": "execute_blender_code", "description": "Execute Python in Blender"},
    {"name": "get_objects_summary", "description": "Inspect scene objects"},
    {"name": "render_thumbnail_to_path", "description": "Render a thumbnail"},
]

def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

for raw in sys.stdin:
    msg = json.loads(raw)
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        send({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": msg.get("params", {}).get("protocolVersion"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "blender-mcp", "version": "1.0.2-fake"},
            },
        })
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "error_tool":
            result = {
                "isError": True,
                "content": [{"type": "text", "text": "Blender bridge is not running"}],
            }
        elif name == "render_thumbnail_to_path":
            result = {
                "content": [{"type": "text", "text": "thumbnail complete"}],
                "structuredContent": {"status": "ok", "output_path": args.get("output_path")},
            }
        else:
            payload = {
                "status": "ok",
                "result": {"tool": name, "code": args.get("code")},
            }
            result = {"content": [{"type": "text", "text": json.dumps(payload)}]}
        send({"jsonrpc": "2.0", "id": req_id, "result": result})
'''


def _fake_server(tmp_path: Path) -> Path:
    path = tmp_path / "fake_blender_mcp.py"
    path.write_text(FAKE_BLENDER_MCP_SERVER, encoding="utf-8")
    return path


def test_blender_mcp_client_handshake_list_and_tool_results(tmp_path: Path) -> None:
    server = _fake_server(tmp_path)
    cfg = BlenderMCPConfig(
        command=sys.executable,
        args_json=json.dumps([str(server)]),
        timeout_sec=5.0,
        blender_path=str(tmp_path / "blender.exe"),
        host="127.0.0.1",
        port=19876,
    )
    env = cfg.build_env()
    assert env["BLENDER_PATH"] == str(tmp_path / "blender.exe")
    assert env["BLENDER_MCP_HOST"] == "127.0.0.1"
    assert env["BLENDER_MCP_PORT"] == "19876"

    with BlenderMCPClient(cfg) as client:
        assert client.server_info == {"name": "blender-mcp", "version": "1.0.2-fake"}
        tools = client.list_tools()
        assert [tool["name"] for tool in tools] == [
            "execute_blender_code",
            "get_objects_summary",
            "render_thumbnail_to_path",
        ]

        executed = client.call_tool("execute_blender_code", {"code": "result = {'ok': True}"})
        assert executed["data"]["status"] == "ok"
        assert executed["data"]["result"]["code"] == "result = {'ok': True}"

        rendered = client.call_tool("render_thumbnail_to_path", {"output_path": "thumb.png"})
        assert rendered["data"] == {"status": "ok", "output_path": "thumb.png"}
        assert rendered["text"] == "thumbnail complete"


def test_maker2_blender_cli_doctor_tools_and_call(tmp_path: Path) -> None:
    server = _fake_server(tmp_path)
    server_args = json.dumps([str(server)])

    doctor = runner.invoke(
        maker2_app,
        [
            "blender",
            "doctor",
            "--connect",
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert doctor.exit_code == 0, doctor.output
    doctor_data = json.loads(doctor.stdout)
    assert doctor_data["mcp_connected"] is True
    assert doctor_data["server_info"]["name"] == "blender-mcp"
    assert doctor_data["tool_count"] == 3
    assert doctor_data["server"]["installed"] is True

    listed = runner.invoke(
        maker2_app,
        [
            "blender",
            "tools",
            "--command",
            sys.executable,
            "--args-json",
            server_args,
        ],
    )
    assert listed.exit_code == 0, listed.output
    listed_data = json.loads(listed.stdout)
    assert listed_data["tool_count"] == 3
    assert listed_data["tools"][0]["name"] == "execute_blender_code"

    called = runner.invoke(
        maker2_app,
        [
            "blender",
            "call",
            "execute_blender_code",
            "--args",
            json.dumps({"code": "result = {'objects': 2}"}),
            "--command",
            sys.executable,
            "--server-args-json",
            server_args,
        ],
    )
    assert called.exit_code == 0, called.output
    called_data = json.loads(called.stdout)
    assert called_data["data"]["status"] == "ok"
    assert called_data["data"]["result"]["code"] == "result = {'objects': 2}"


def test_maker2_blender_cli_rejects_bad_args_and_surfaces_tool_error(tmp_path: Path) -> None:
    server = _fake_server(tmp_path)
    server_args = json.dumps([str(server)])

    invalid = runner.invoke(
        maker2_app,
        [
            "blender",
            "call",
            "execute_blender_code",
            "--args",
            "[]",
            "--command",
            sys.executable,
            "--server-args-json",
            server_args,
        ],
    )
    assert invalid.exit_code != 0
    assert "--args must be a JSON object" in invalid.output

    failed = runner.invoke(
        maker2_app,
        [
            "blender",
            "call",
            "error_tool",
            "--command",
            sys.executable,
            "--server-args-json",
            server_args,
        ],
    )
    assert failed.exit_code != 0
    assert "Blender bridge is not running" in failed.output


def test_probe_blender_runtime_reports_compatible_version_and_windows_dll_failure(
    monkeypatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: r"C:\Apps\Blender\blender.exe")
    captured: list[list[str]] = []

    def fake_run(command, **kwargs):
        captured.append(command)
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="Blender 5.1.2\nBuild branch: release\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    ok = probe_blender_runtime()
    assert captured == [[r"C:\Apps\Blender\blender.exe", "--version"]]
    assert ok["launch_ok"] is True
    assert ok["version"] == "5.1.2"
    assert ok["version_ok"] is True

    def failing_run(command, **kwargs):
        return subprocess.CompletedProcess(command, -1073741515, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", failing_run)
    failed = probe_blender_runtime(r"C:\Apps\Blender\blender.exe")
    assert failed["launch_ok"] is False
    assert failed["exit_code"] == -1073741515
    assert failed["exit_code_hex"] == "0xC0000135"
    assert failed["error"]
