"""Shared Typer subcommands for official Jianying MCP (@capcut/jianying-mcp).

Mounted on both ``maker1 jianying`` (macOS) and ``maker2 jianying`` (Windows)
so either host can drive its local Jianying Pro installation without touching
Maker's portable V1/V2 render bundles.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

import typer

from maker.adapters.jianying_mcp import (
    JianyingEditPlan,
    JianyingMCPClient,
    JianyingMCPConfig,
    MCPProtocolError,
    OFFICIAL_CREDITS_DISCLOSURE,
    build_jianying_plan,
    execute_jianying_plan,
)

jianying_app = typer.Typer(
    help="Official Jianying MCP (@capcut/jianying-mcp) coexistence bridge for Mac & Windows."
)


def _build_config(
    *,
    package_version: str | None = None,
    command: str | None = None,
    args_json: str | None = None,
    timeout: float | None = None,
) -> JianyingMCPConfig:
    overrides: dict[str, Any] = {}
    if package_version is not None:
        overrides["package_version"] = package_version
    if command is not None:
        overrides["command"] = command
    if args_json is not None:
        overrides["args_json"] = args_json
    if timeout is not None:
        overrides["timeout_sec"] = timeout
    return JianyingMCPConfig(**overrides)


def _open_client(config: JianyingMCPConfig) -> JianyingMCPClient:
    return JianyingMCPClient(config=config)


def _probe_node_runtime() -> dict[str, Any]:
    node_bin = shutil.which("node")
    npx_bin = (
        shutil.which("npx.cmd") or shutil.which("npx")
        if sys.platform == "win32"
        else shutil.which("npx")
    )
    node_version: str | None = None
    if node_bin:
        try:
            node_version = subprocess.check_output(
                [node_bin, "-v"], text=True, timeout=5
            ).strip()
        except Exception:
            node_version = None
    return {
        "platform": sys.platform,
        "node_path": node_bin,
        "node_version": node_version,
        "npx_path": npx_bin,
    }


@jianying_app.command("doctor")
def doctor(
    connect: bool = typer.Option(
        False,
        "--connect",
        help="Launch official @capcut/jianying-mcp over STDIO, run tools/list and installation check.",
    ),
    kind: Literal["editor", "hub"] = typer.Option("editor", "--kind"),
    check_state: bool = typer.Option(
        False,
        "--check-state",
        help="Also call get_jianying_state (note: this may launch Jianying Pro on this host).",
    ),
    package_version: str | None = typer.Option(None, "--package-version"),
    command: str | None = typer.Option(None, "--command"),
    args_json: str | None = typer.Option(None, "--args-json"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """Check Node/npx runtime and optionally probe official @capcut/jianying-mcp over STDIO."""
    cfg = _build_config(
        package_version=package_version,
        command=command,
        args_json=args_json,
        timeout=timeout,
    )
    report: dict[str, Any] = {
        "runtime": _probe_node_runtime(),
        "launch_command": cfg.resolve_launch_command(),
        "package": f"{cfg.package}@{cfg.package_version}",
        "default_kind": cfg.default_kind,
    }
    if connect:
        try:
            with _open_client(cfg) as client:
                tools = client.list_tools()
                report["mcp_connected"] = True
                report["tool_count"] = len(tools)
                report["tool_names"] = [t.get("name") for t in tools if isinstance(t, dict)]
                report["installation"] = client.get_installation()
                if check_state:
                    report["state"] = client.get_state(kind=kind)
        except (MCPProtocolError, ValueError, OSError) as exc:
            report["mcp_connected"] = False
            report["error"] = str(exc)
            typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
            raise typer.Exit(code=1)
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))


@jianying_app.command("projects")
def list_projects_cmd(
    query: str | None = typer.Option(None, "--query", help="Filter local Jianying projects by name"),
    kind: Literal["editor", "hub"] | None = typer.Option(None, "--kind"),
    page_size: int = typer.Option(20, "--page-size"),
    cursor: str | None = typer.Option(None, "--cursor"),
    package_version: str | None = typer.Option(None, "--package-version"),
    command: str | None = typer.Option(None, "--command"),
    args_json: str | None = typer.Option(None, "--args-json"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """List local Jianying Pro projects via official list_projects MCP tool."""
    cfg = _build_config(
        package_version=package_version,
        command=command,
        args_json=args_json,
        timeout=timeout,
    )
    try:
        with _open_client(cfg) as client:
            res = client.list_projects(query=query, kind=kind, page_size=page_size, cursor=cursor)
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@jianying_app.command("plan")
def plan_cmd(
    source: Path = typer.Argument(
        ...,
        help="Director dir (edit.json), bundle dir (render_manifest.json), Maker2 rendered output dir, or MP4 file.",
    ),
    kind: Literal["editor", "hub"] = typer.Option("editor", "--kind"),
    mode: Literal["preview", "final"] = typer.Option("preview", "--mode"),
    media_root: Path | None = typer.Option(
        None,
        "--media-root",
        help="Optional local media library root (e.g. ~/Desktop/makerjobs or D:\\render_studio\\makerjobs).",
    ),
    assets: Path | None = typer.Option(None, "--assets", help="Director inventory root when storyboard exists."),
    project_id: str | None = typer.Option(None, "--project-id", help="Attach to an existing Jianying editor projectId."),
    workspace_id: str | None = typer.Option(None, "--workspace-id", help="Attach to an existing Jianying hub workspaceId."),
    project_name: str | None = typer.Option(None, "--project-name"),
    instruction: str = typer.Option("", "--instruction", help="Additional editing guidance appended to user_request."),
    out: Path | None = typer.Option(None, "--out", help="Output directory for jianying_plan.json and subtitles.srt."),
    use_final_mp4: bool = typer.Option(
        False,
        "--use-final-mp4",
        help="When planning from a Maker2 rendered output dir, import the stitched final MP4 instead of per-act MP4s.",
    ),
    allow_missing: bool = typer.Option(
        False,
        "--allow-missing",
        help="Allow generating plan even if some local media files are not yet synced to this host.",
    ),
) -> None:
    """Compile a Maker director/bundle/rendered-output edit into a host-local Jianying MCP task plan (offline)."""
    try:
        plan, plan_path = build_jianying_plan(
            source,
            kind=kind,
            mode=mode,
            media_root=media_root,
            inventory_root=assets,
            project_id=project_id,
            workspace_id=workspace_id,
            project_name=project_name,
            user_instruction=instruction,
            output_dir=out,
            check_exists=not allow_missing,
            prefer_final_video=use_final_mp4,
        )
    except (OSError, ValueError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    summary = {
        "plan_path": str(plan_path),
        "source_kind": plan.source_kind,
        "job_slug": plan.job_slug,
        "kind": plan.kind,
        "fps": plan.fps,
        "total_frames": plan.total_frames,
        "segments": len(plan.segments),
        "attachments": len(plan.attachments),
        "batches": len(plan.batches),
        "subtitle_srt_path": plan.subtitle_srt_path,
        "missing_files": plan.missing_files,
        "warnings": plan.warnings,
        "plan_digest": plan.plan_digest,
    }
    typer.echo(json.dumps(summary, ensure_ascii=False, indent=2))


@jianying_app.command("submit")
def submit_cmd(
    target: Path = typer.Argument(
        ...,
        help="Path to jianying_plan.json, a director/bundle/rendered-output directory, or an MP4 file.",
    ),
    execute: bool = typer.Option(
        False,
        "--execute",
        help="Actually invoke official Jianying MCP (consumes Jianying credits). Omit for dry-run preview.",
    ),
    kind: Literal["editor", "hub"] = typer.Option("editor", "--kind"),
    mode: Literal["preview", "final"] = typer.Option("preview", "--mode"),
    media_root: Path | None = typer.Option(None, "--media-root"),
    assets: Path | None = typer.Option(None, "--assets"),
    project_id: str | None = typer.Option(None, "--project-id"),
    workspace_id: str | None = typer.Option(None, "--workspace-id"),
    instruction: str = typer.Option("", "--instruction"),
    use_final_mp4: bool = typer.Option(
        False,
        "--use-final-mp4",
        help="When target is a Maker2 rendered output dir, import the stitched final MP4 instead of per-act MP4s.",
    ),
    batch: int | None = typer.Option(None, "--batch", help="Optional 1-based batch index to execute."),
    package_version: str | None = typer.Option(None, "--package-version"),
    command: str | None = typer.Option(None, "--command"),
    args_json: str | None = typer.Option(None, "--args-json"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """Preview (dry-run) or execute a Jianying MCP edit plan via official @capcut/jianying-mcp."""
    target = Path(target).expanduser().resolve()
    try:
        if target.is_file() and target.suffix.lower() == ".json":
            plan = JianyingEditPlan.model_validate_json(target.read_text(encoding="utf-8"))
            plan_dir = target.parent
        else:
            plan, plan_path = build_jianying_plan(
                target,
                kind=kind,
                mode=mode,
                media_root=media_root,
                inventory_root=assets,
                project_id=project_id,
                workspace_id=workspace_id,
                user_instruction=instruction,
                check_exists=True,
                prefer_final_video=use_final_mp4,
            )
            plan_dir = plan_path.parent
    except (OSError, ValueError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    if not execute:
        preview = {
            "dry_run": True,
            "notice": OFFICIAL_CREDITS_DISCLOSURE,
            "job_slug": plan.job_slug,
            "kind": plan.kind,
            "host_conversation_id": plan.host_conversation_id,
            "batches": [b.model_dump(mode="json") for b in plan.batches],
            "next_step": "Pass --execute to submit these batches to local Jianying Pro via official MCP.",
        }
        typer.echo(json.dumps(preview, ensure_ascii=False, indent=2))
        return

    cfg = _build_config(
        package_version=package_version,
        command=command,
        args_json=args_json,
        timeout=timeout,
    )
    session_path = plan_dir / "session.json"
    typer.echo(OFFICIAL_CREDITS_DISCLOSURE, err=True)
    try:
        with _open_client(cfg) as client:
            record = execute_jianying_plan(
                plan,
                client,
                session_path=session_path,
                batch_index=batch,
                project_id_override=project_id,
                workspace_id_override=workspace_id,
            )
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)

    record["session_path"] = str(session_path)
    typer.echo(json.dumps(record, ensure_ascii=False, indent=2))


@jianying_app.command("task")
def task_cmd(
    task_id: str | None = typer.Option(None, "--task-id", help="Jianying taskId (or load from --session)."),
    session: Path | None = typer.Option(None, "--session", help="Path to session.json written by submit."),
    kind: Literal["editor", "hub"] | None = typer.Option(None, "--kind"),
    wait_seconds: int | None = typer.Option(None, "--wait-seconds"),
    cursor: int | None = typer.Option(None, "--cursor"),
    sync_token: str | None = typer.Option(None, "--sync-token"),
    package_version: str | None = typer.Option(None, "--package-version"),
    command: str | None = typer.Option(None, "--command"),
    args_json: str | None = typer.Option(None, "--args-json"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """Query status of a submitted Jianying MCP task via get_task."""
    resolved_kind: Literal["editor", "hub"] = kind or "editor"
    resolved_task_id = task_id
    if session is not None:
        data = json.loads(session.read_text(encoding="utf-8"))
        resolved_task_id = resolved_task_id or data.get("last_task_id")
        if kind is None and data.get("kind") in ("editor", "hub"):
            resolved_kind = data["kind"]
    if not resolved_task_id:
        raise typer.BadParameter("Provide --task-id or --session containing last_task_id")

    cfg = _build_config(
        package_version=package_version,
        command=command,
        args_json=args_json,
        timeout=timeout,
    )
    try:
        with _open_client(cfg) as client:
            res = client.get_task(
                kind=resolved_kind,
                task_id=resolved_task_id,
                cursor=cursor,
                wait_seconds=wait_seconds,
                sync_token=sync_token,
            )
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@jianying_app.command("export")
def export_cmd(
    project_id: str | None = typer.Option(None, "--project-id", help="Multi-track editor projectId."),
    request_id: str | None = typer.Option(None, "--request-id", help="Idempotent export requestId."),
    task_id: str | None = typer.Option(None, "--task-id", help="Hub taskId."),
    workspace_id: str | None = typer.Option(None, "--workspace-id", help="Hub workspaceId."),
    video_id: str | None = typer.Option(None, "--video-id", help="Hub videoId."),
    session: Path | None = typer.Option(None, "--session", help="Optional session.json to load IDs from."),
    title: str | None = typer.Option(None, "--title"),
    directory: Path | None = typer.Option(None, "--directory", help="Local output folder on this host."),
    resolution: Literal["original", "480P", "720P", "1080P", "2K", "4K", "8K"] | None = typer.Option(
        None, "--resolution"
    ),
    fmt: Literal["MP4", "MOV"] | None = typer.Option(None, "--format"),
    frame_rate: float | None = typer.Option(None, "--fps"),
    confirm: bool = typer.Option(
        False,
        "--confirm",
        help="Explicitly confirm exporting the draft from Jianying Pro.",
    ),
    package_version: str | None = typer.Option(None, "--package-version"),
    command: str | None = typer.Option(None, "--command"),
    args_json: str | None = typer.Option(None, "--args-json"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """Export a Jianying project via official export_video (requires explicit --confirm)."""
    if session is not None:
        data = json.loads(session.read_text(encoding="utf-8"))
        project_id = project_id or data.get("project_id")
        workspace_id = workspace_id or data.get("workspace_id")
        if not project_id:
            task_id = task_id or data.get("last_task_id")
        if not request_id and data.get("plan_digest"):
            request_id = f"exp_{str(data['plan_digest'])[:16]}"

    if not confirm:
        raise typer.BadParameter("Export requires explicit --confirm flag to avoid unintended renders.")

    cfg = _build_config(
        package_version=package_version,
        command=command,
        args_json=args_json,
        timeout=timeout,
    )
    try:
        with _open_client(cfg) as client:
            res = client.export_video(
                project_id=project_id,
                request_id=request_id,
                confirmed=True,
                task_id=task_id,
                workspace_id=workspace_id,
                video_id=video_id,
                title=title,
                directory=str(directory) if directory else None,
                resolution=resolution,
                fmt=fmt,
                frame_rate=frame_rate,
            )
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@jianying_app.command("cancel")
def cancel_cmd(
    task_id: str = typer.Option(..., "--task-id"),
    kind: Literal["editor", "hub"] = typer.Option("editor", "--kind"),
    confirm: bool = typer.Option(False, "--confirm", help="Explicitly confirm canceling the task."),
    package_version: str | None = typer.Option(None, "--package-version"),
    command: str | None = typer.Option(None, "--command"),
    args_json: str | None = typer.Option(None, "--args-json"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """Cancel an active Jianying MCP task via official cancel_task (requires --confirm)."""
    if not confirm:
        raise typer.BadParameter("Cancel requires explicit --confirm flag.")
    cfg = _build_config(
        package_version=package_version,
        command=command,
        args_json=args_json,
        timeout=timeout,
    )
    try:
        with _open_client(cfg) as client:
            res = client.cancel_task(kind=kind, task_id=task_id, confirmed=True)
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@jianying_app.command("call")
def call_raw_cmd(
    tool_name: str = typer.Argument(..., help="Official @capcut/jianying-mcp tool name."),
    args_json: str = typer.Option("{}", "--args", help="JSON object passed as tool arguments."),
    package_version: str | None = typer.Option(None, "--package-version"),
    command: str | None = typer.Option(None, "--command"),
    server_args_json: str | None = typer.Option(None, "--server-args-json"),
    timeout: float | None = typer.Option(None, "--timeout"),
) -> None:
    """Pass-through invocation for any of the official @capcut/jianying-mcp tools."""
    try:
        parsed_args = json.loads(args_json)
        if not isinstance(parsed_args, dict):
            raise ValueError("--args must be a JSON object")
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    cfg = _build_config(
        package_version=package_version,
        command=command,
        args_json=server_args_json,
        timeout=timeout,
    )
    try:
        with _open_client(cfg) as client:
            res = client.call_raw(tool_name, parsed_args)
    except (MCPProtocolError, ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))
