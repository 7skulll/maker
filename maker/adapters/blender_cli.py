"""Maker2 subcommands for the official Blender Lab MCP server."""

from __future__ import annotations

import json
from typing import Any

import typer

from maker.adapters.blender_mcp import (
    BlenderMCPClient,
    BlenderMCPConfig,
    OFFICIAL_BLENDER_MCP_PROJECT,
    OFFICIAL_BLENDER_MCP_VERSION,
    command_available,
    probe_blender_bridge,
    probe_blender_runtime,
)
from maker.adapters.mcp_stdio import MCPProtocolError

blender_app = typer.Typer(
    help="Official Blender Lab MCP bridge for 3D shot authoring and inspection."
)


def _build_config(
    *,
    command: str | None = None,
    args_json: str | None = None,
    blender_path: str | None = None,
    timeout: float | None = None,
) -> BlenderMCPConfig:
    overrides: dict[str, Any] = {}
    if command is not None:
        overrides["command"] = command
    if args_json is not None:
        overrides["args_json"] = args_json
    if blender_path is not None:
        overrides["blender_path"] = blender_path
    if timeout is not None:
        overrides["timeout_sec"] = timeout
    return BlenderMCPConfig(**overrides)


def _client_options(
    *,
    command: str | None,
    args_json: str | None,
    blender_path: str | None,
    timeout: float | None,
) -> BlenderMCPConfig:
    return _build_config(
        command=command,
        args_json=args_json,
        blender_path=blender_path,
        timeout=timeout,
    )


@blender_app.command("doctor")
def doctor(
    connect: bool = typer.Option(
        False,
        "--connect",
        help="Launch the official blender-mcp server over STDIO and verify tools/list.",
    ),
    blender_path: str | None = typer.Option(
        None,
        "--blender-path",
        help="Blender executable path (overrides BLENDER_PATH).",
    ),
    command: str | None = typer.Option(
        None,
        "--command",
        help="Override the blender-mcp executable (useful for a local source checkout).",
    ),
    args_json: str | None = typer.Option(
        None,
        "--args-json",
        help="JSON list of arguments appended to --command.",
    ),
    timeout: float | None = typer.Option(None, "--timeout", help="MCP request timeout in seconds."),
) -> None:
    """Check Blender, the extension TCP bridge, and optionally the official MCP server."""
    cfg = _client_options(
        command=command,
        args_json=args_json,
        blender_path=blender_path,
        timeout=timeout,
    )
    try:
        launch_command = cfg.resolve_launch_command()
        config_error = None
    except ValueError as exc:
        launch_command = [command or "blender-mcp"]
        config_error = str(exc)

    report: dict[str, Any] = {
        "official_project": OFFICIAL_BLENDER_MCP_PROJECT,
        "expected_server_version": OFFICIAL_BLENDER_MCP_VERSION,
        "blender": probe_blender_runtime(cfg.blender_path),
        "bridge": probe_blender_bridge(cfg.host, cfg.port),
        "server": {
            "launch_command": launch_command,
            "installed": command_available(launch_command[0]) if not config_error else False,
            "config_error": config_error,
        },
    }

    if connect:
        try:
            with BlenderMCPClient(cfg) as client:
                tools = client.list_tools()
                report["mcp_connected"] = True
                report["server_info"] = client.server_info
                report["tool_count"] = len(tools)
                report["tool_names"] = [
                    tool.get("name") for tool in tools if isinstance(tool, dict)
                ]
        except (MCPProtocolError, ValueError, OSError) as exc:
            report["mcp_connected"] = False
            report["error"] = str(exc)
            typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
            raise typer.Exit(code=1)

    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))


@blender_app.command("tools")
def list_tools_cmd(
    command: str | None = typer.Option(None, "--command"),
    args_json: str | None = typer.Option(None, "--args-json"),
    blender_path: str | None = typer.Option(None, "--blender-path"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """List tools exposed by the official Blender MCP server."""
    cfg = _client_options(
        command=command,
        args_json=args_json,
        blender_path=blender_path,
        timeout=timeout,
    )
    try:
        with BlenderMCPClient(cfg) as client:
            tools = client.list_tools()
            result = {
                "server_info": client.server_info,
                "tool_count": len(tools),
                "tools": tools,
            }
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@blender_app.command("call")
def call_cmd(
    tool_name: str = typer.Argument(..., help="Official Blender MCP tool name."),
    args_json: str = typer.Option("{}", "--args", help="JSON object passed as tool arguments."),
    command: str | None = typer.Option(None, "--command", help="Override the blender-mcp executable."),
    server_args_json: str | None = typer.Option(
        None,
        "--server-args-json",
        help="JSON list of arguments appended to --command.",
    ),
    blender_path: str | None = typer.Option(None, "--blender-path"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """Call one official Blender MCP tool and print its normalized JSON result."""
    try:
        parsed_args = json.loads(args_json)
        if not isinstance(parsed_args, dict):
            raise ValueError("--args must be a JSON object")
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    cfg = _client_options(
        command=command,
        args_json=server_args_json,
        blender_path=blender_path,
        timeout=timeout,
    )
    try:
        with BlenderMCPClient(cfg) as client:
            result = client.call_tool(tool_name, parsed_args)
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
