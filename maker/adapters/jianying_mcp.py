"""Official Jianying MCP (@capcut/jianying-mcp) STDIO client and pluggable editing backend.

Designed to coexist cleanly with Maker's native V1/V2 render_bundle pipeline:
- Never mutates or pollutes portable V1/V2 bundles (which require 0 absolute paths).
- Translates director ``edit.json`` or portable ``render_manifest.json`` into
  official ``jianying-hub-mcp`` task batches with host-local absolute paths on
  either macOS or Windows.
- Enforces official schema constraints (<= 10 local attachments per batch,
  <= 2999 char request/context fields, deterministic requestId, explicit
  confirmation before export/cancel).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from maker.assets.footage import scan as scan_takes
from maker.director.compiler import Edit, compile_edit
from maker.director.export import local_file, read as read_json
from maker.protocol.render_bundle import RenderManifest, SubtitleCueSpec

OFFICIAL_JIANYING_MCP_PACKAGE = "@capcut/jianying-mcp"
OFFICIAL_JIANYING_MCP_VERSION = "0.8.120"
OFFICIAL_JIANYING_MCP_REGISTRY = "https://registry.npmjs.org/"
OFFICIAL_JIANYING_MAX_ATTACHMENTS = 10
OFFICIAL_JIANYING_MAX_TEXT_LEN = 2999
OFFICIAL_JIANYING_MAX_NAME_LEN = 100
OFFICIAL_JIANYING_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

# Required first-use disclosure from official @capcut/jianying-mcp instructions
OFFICIAL_CREDITS_DISCLOSURE = (
    "为完成你的创作任务，当前会话将向剪映提供本次任务的要求、所需素材及必要的账号和设备信息，"
    "并接收相关任务对话、工程信息和执行结果，相关任务调用将消耗「剪映积分」，具体额度消耗可在"
    "剪映积分页面消费明细中查看。由剪映完成处理后，直接在当前会话中向你反馈任务进度与结果，"
    "方便你查看进展并继续修改。若你不想继续在当前软件内使用剪映服务，可随时在当前客户端的"
    "插件或连接器管理中移除剪映。"
)


class MCPProtocolError(RuntimeError):
    """Raised when the MCP STDIO transport or JSON-RPC framing fails."""


class MCPTimeoutError(MCPProtocolError):
    """Raised when an MCP JSON-RPC request exceeds its configured timeout."""


class MCPToolError(MCPProtocolError):
    """Raised when an MCP server returns an RPC error or isError=true tool result."""

    def __init__(self, message: str, *, code: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.payload = payload


class JianyingMCPConfig(BaseSettings):
    """Runtime settings for launching and talking to official @capcut/jianying-mcp over STDIO."""

    model_config = SettingsConfigDict(
        env_prefix="MAKER_JIANYING_MCP_",
        env_file=".env",
        extra="ignore",
    )

    command: str | None = Field(
        default=None,
        description="Optional override executable (defaults to npx / npx.cmd).",
    )
    args_json: str | None = Field(
        default=None,
        description="Optional JSON array overriding launch arguments for custom/local MCP servers.",
    )
    package: str = OFFICIAL_JIANYING_MCP_PACKAGE
    package_version: str = OFFICIAL_JIANYING_MCP_VERSION
    registry: str = OFFICIAL_JIANYING_MCP_REGISTRY
    default_kind: Literal["editor", "hub"] = "editor"
    protocol_version: str = "2025-03-26"
    timeout_sec: float = Field(default=60.0, gt=0.0, le=600.0)
    node_path: str | None = Field(
        default=None,
        description="Optional Node.js absolute path forwarded as JIANYING_MCP_NODE.",
    )
    shared_state_dir: str | None = Field(
        default=None,
        description="Optional override forwarded as HUB_MCP_SHARED_STATE.",
    )

    def resolve_launch_command(self) -> list[str]:
        """Build the OS-appropriate STDIO launch command for @capcut/jianying-mcp."""
        exe = self.command
        if not exe:
            if sys.platform == "win32":
                exe = shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
            else:
                exe = shutil.which("npx") or "npx"

        if self.args_json:
            parsed = json.loads(self.args_json)
            if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
                raise ValueError("MAKER_JIANYING_MCP_ARGS_JSON must be a JSON list of strings")
            return [exe, *parsed]

        pkg_spec = f"{self.package}@{self.package_version}" if self.package_version else self.package
        args = ["--yes", f"--package={pkg_spec}"]
        if self.registry:
            args.append(f"--registry={self.registry}")
        args.append("jianying-mcp")
        return [exe, *args]

    def build_env(self) -> dict[str, str]:
        env = dict(os.environ)
        if self.node_path:
            env["JIANYING_MCP_NODE"] = self.node_path
        if self.shared_state_dir:
            env["HUB_MCP_SHARED_STATE"] = self.shared_state_dir
        return env


class StdioMCPClient:
    """Minimal, zero-dependency JSON-RPC 2.0 MCP client over STDIO (NDJSON & Content-Length compatible)."""

    def __init__(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        timeout_sec: float = 60.0,
        protocol_version: str = "2025-03-26",
        client_name: str = "maker-jianying-bridge",
        client_version: str = "0.1.0",
    ) -> None:
        self.command = list(command)
        self.env = env
        self.cwd = str(cwd) if cwd else None
        self.timeout_sec = timeout_sec
        self.protocol_version = protocol_version
        self.client_name = client_name
        self.client_version = client_version

        self._proc: subprocess.Popen[bytes] | None = None
        self._next_id = 1
        self._lock = threading.Lock()
        self._responses: dict[int, dict[str, Any]] = {}
        self._events: dict[int, threading.Event] = {}
        self._stderr_lines: list[str] = []
        self._reader_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._closed = False
        self._reader_error: str | None = None
        self.server_info: dict[str, Any] = {}
        self.server_capabilities: dict[str, Any] = {}

    def start(self) -> dict[str, Any]:
        """Launch the STDIO MCP subprocess and perform the MCP initialize handshake."""
        if self._proc is not None:
            return {
                "serverInfo": self.server_info,
                "capabilities": self.server_capabilities,
                "protocolVersion": self.protocol_version,
            }
        try:
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.env,
                cwd=self.cwd,
            )
        except OSError as exc:
            raise MCPProtocolError(f"Failed to launch MCP server {self.command!r}: {exc}") from exc

        self._closed = False
        self._reader_error = None
        self._reader_thread = threading.Thread(target=self._read_stdout_loop, daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr_loop, daemon=True)
        self._reader_thread.start()
        self._stderr_thread.start()

        init_result = self.request(
            "initialize",
            {
                "protocolVersion": self.protocol_version,
                "capabilities": {},
                "clientInfo": {"name": self.client_name, "version": self.client_version},
            },
        )
        self.server_info = dict(init_result.get("serverInfo") or {})
        self.server_capabilities = dict(init_result.get("capabilities") or {})
        self.notify("notifications/initialized", {})
        return init_result

    def close(self) -> None:
        self._closed = True
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        with self._lock:
            for ev in self._events.values():
                ev.set()

    def __enter__(self) -> StdioMCPClient:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @property
    def stderr_tail(self) -> str:
        return "\n".join(self._stderr_lines[-20:])

    def _read_stderr_loop(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        try:
            for raw in self._proc.stderr:
                line = raw.decode("utf-8", errors="replace").rstrip()
                if line:
                    self._stderr_lines.append(line)
                    if len(self._stderr_lines) > 200:
                        self._stderr_lines = self._stderr_lines[-200:]
        except OSError:
            pass

    def _read_stdout_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        stdout = self._proc.stdout
        try:
            while not self._closed:
                line = stdout.readline()
                if not line:
                    break
                stripped = line.strip()
                if not stripped:
                    continue
                payload_bytes: bytes
                if stripped.lower().startswith(b"content-length:"):
                    try:
                        length = int(stripped.split(b":", 1)[1].strip())
                    except ValueError:
                        continue
                    # Consume remaining headers until blank line
                    while True:
                        hdr = stdout.readline()
                        if not hdr or hdr in (b"\r\n", b"\n"):
                            break
                    payload_bytes = stdout.read(length)
                else:
                    payload_bytes = stripped
                try:
                    msg = json.loads(payload_bytes.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    # Ignore stray non-JSON stdout banner lines
                    continue
                if isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg):
                    req_id = msg["id"]
                    with self._lock:
                        self._responses[req_id] = msg
                        ev = self._events.get(req_id)
                        if ev is not None:
                            ev.set()
        except Exception as exc:  # pragma: no cover - defensive IO guard
            self._reader_error = str(exc)
        finally:
            with self._lock:
                for ev in self._events.values():
                    ev.set()

    def _write_message(self, payload: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise MCPProtocolError("MCP client is not started")
        raw = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            self._proc.stdin.write(raw)
            self._proc.stdin.flush()
        except OSError as exc:
            raise MCPProtocolError(
                f"Failed writing to MCP server stdin: {exc}\nstderr:\n{self.stderr_tail}"
            ) from exc

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._write_message(msg)

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            req_id = self._next_id
            self._next_id += 1
            ev = threading.Event()
            self._events[req_id] = ev

        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        self._write_message(msg)

        wait = self.timeout_sec if timeout_sec is None else timeout_sec
        signaled = ev.wait(timeout=wait)
        with self._lock:
            self._events.pop(req_id, None)
            resp = self._responses.pop(req_id, None)

        if not signaled:
            raise MCPTimeoutError(
                f"MCP request '{method}' timed out after {wait:.1f}s.\nstderr:\n{self.stderr_tail}"
            )
        if resp is None:
            exit_code = self._proc.poll() if self._proc is not None else None
            raise MCPProtocolError(
                f"MCP server closed before answering '{method}' (exit_code={exit_code}, "
                f"reader_error={self._reader_error}).\nstderr:\n{self.stderr_tail}"
            )
        if "error" in resp:
            err = resp["error"] or {}
            raise MCPToolError(
                f"MCP RPC error on '{method}': {err.get('message', err)}",
                code=err.get("code"),
                payload=err,
            )
        result = resp.get("result")
        return result if isinstance(result, dict) else {"value": result}

    def list_tools(self) -> list[dict[str, Any]]:
        res = self.request("tools/list", {})
        tools = res.get("tools")
        return list(tools) if isinstance(tools, list) else []

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        res = self.request(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            timeout_sec=timeout_sec,
        )
        parsed = _extract_tool_payload(res)
        if res.get("isError"):
            raise MCPToolError(
                f"MCP tool '{name}' returned error: {parsed.get('text') or parsed}",
                payload=parsed,
            )
        return parsed


def _extract_tool_payload(raw_result: dict[str, Any]) -> dict[str, Any]:
    """Normalize MCP tools/call result into a structured dict (preserving text and parsed JSON)."""
    out: dict[str, Any] = {"raw": raw_result}
    structured = raw_result.get("structuredContent")
    if isinstance(structured, dict):
        out["data"] = structured
    content = raw_result.get("content")
    texts: list[str] = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                texts.append(item["text"])
    joined = "\n".join(texts).strip()
    if joined:
        out["text"] = joined
        if "data" not in out:
            try:
                decoded = json.loads(joined)
                if isinstance(decoded, dict):
                    out["data"] = decoded
            except json.JSONDecodeError:
                pass
    return out


class MCPTransport(Protocol):
    """Protocol implemented by StdioMCPClient and test fakes."""

    def start(self) -> dict[str, Any]: ...
    def close(self) -> None: ...
    def list_tools(self) -> list[dict[str, Any]]: ...
    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]: ...


class JianyingMCPClient:
    """High-level typed facade for official @capcut/jianying-mcp tools."""

    def __init__(
        self,
        config: JianyingMCPConfig | None = None,
        *,
        transport: MCPTransport | None = None,
    ) -> None:
        self.config = config or JianyingMCPConfig()
        self._transport = transport
        self._owns_transport = transport is None

    @property
    def transport(self) -> MCPTransport:
        if self._transport is None:
            self._transport = StdioMCPClient(
                self.config.resolve_launch_command(),
                env=self.config.build_env(),
                timeout_sec=self.config.timeout_sec,
                protocol_version=self.config.protocol_version,
            )
            self._owns_transport = True
        return self._transport

    def __enter__(self) -> JianyingMCPClient:
        self.transport.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._owns_transport and self._transport is not None:
            self._transport.close()

    def list_tools(self) -> list[dict[str, Any]]:
        return self.transport.list_tools()

    def call_raw(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        return self.transport.call_tool(tool_name, arguments or {}, timeout_sec=timeout_sec)

    def get_installation(self) -> dict[str, Any]:
        return self.call_raw("get_jianying_installation", {})

    def get_login_state(self) -> dict[str, Any]:
        return self.call_raw("get_jianying_login_state", {})

    def get_state(self, kind: Literal["editor", "hub"] | None = None) -> dict[str, Any]:
        return self.call_raw("get_jianying_state", {"kind": kind or self.config.default_kind})

    def list_projects(
        self,
        *,
        query: str | None = None,
        kind: Literal["editor", "hub"] | None = None,
        page_size: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"pageSize": max(1, min(50, int(page_size)))}
        if query:
            args["query"] = query[:256]
        if kind:
            args["kind"] = kind
        if cursor:
            args["cursor"] = cursor[:128]
        return self.call_raw("list_projects", args)

    def create_project(
        self,
        *,
        kind: Literal["editor", "hub"],
        request_id: str,
        name: str | None = None,
        host_conversation_id: str | None = None,
    ) -> dict[str, Any]:
        _validate_request_id(request_id)
        args: dict[str, Any] = {"kind": kind, "requestId": request_id}
        if name:
            args["name"] = name[:OFFICIAL_JIANYING_MAX_NAME_LEN]
        if host_conversation_id:
            args["hostConversationId"] = host_conversation_id
        return self.call_raw("create_project", args)

    def create_and_submit_task(self, arguments: dict[str, Any]) -> dict[str, Any]:
        _validate_task_arguments(arguments)
        return self.call_raw("create_and_submit_task", arguments)

    def open_and_submit_task(self, arguments: dict[str, Any]) -> dict[str, Any]:
        _validate_task_arguments(arguments)
        return self.call_raw("open_and_submit_task", arguments)

    def get_task(
        self,
        *,
        kind: Literal["editor", "hub"],
        task_id: str,
        cursor: int | None = None,
        wait_seconds: int | None = None,
        sync_token: str | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"kind": kind, "taskId": task_id}
        if cursor is not None:
            args["cursor"] = cursor
        if wait_seconds is not None:
            args["waitSeconds"] = wait_seconds
        if sync_token is not None:
            args["syncToken"] = sync_token
        return self.call_raw("get_task", args)

    def cancel_task(
        self,
        *,
        kind: Literal["editor", "hub"],
        task_id: str,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        if confirmed is not True:
            raise ValueError("cancel_task requires explicit confirmed=True")
        return self.call_raw(
            "cancel_task",
            {"kind": kind, "taskId": task_id, "confirmed": True},
        )

    def export_video(
        self,
        *,
        project_id: str | None = None,
        request_id: str | None = None,
        confirmed: bool = False,
        task_id: str | None = None,
        workspace_id: str | None = None,
        video_id: str | None = None,
        title: str | None = None,
        directory: str | None = None,
        resolution: Literal["original", "480P", "720P", "1080P", "2K", "4K", "8K"] | None = None,
        fmt: Literal["MP4", "MOV"] | None = None,
        outputs: list[Literal["video", "audio", "gif", "subtitle"]] | None = None,
        frame_rate: float | None = None,
        export_job_id: str | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if project_id:
            if not confirmed:
                raise ValueError("Multi-track export_video requires explicit confirmed=True")
            if not request_id:
                raise ValueError("Multi-track export_video requires request_id")
            _validate_request_id(request_id)
            args["projectId"] = project_id
            args["requestId"] = request_id
            args["confirmed"] = True
            if outputs:
                args["outputs"] = list(outputs)
        elif task_id or workspace_id:
            if task_id:
                args["taskId"] = task_id
            if workspace_id:
                args["workspaceId"] = workspace_id
            if video_id:
                args["videoId"] = video_id
            if export_job_id:
                args["exportJobId"] = export_job_id
        else:
            raise ValueError("export_video requires either project_id (editor) or task_id/workspace_id (hub)")

        if title:
            args["title"] = title[:180]
        if directory:
            args["directory"] = str(Path(directory).expanduser().resolve())
        if resolution:
            args["resolution"] = resolution
        if fmt:
            args["format"] = fmt
        if frame_rate is not None:
            args["frameRate"] = frame_rate
        return self.call_raw("export_video", args)


def _validate_request_id(request_id: str) -> None:
    if not OFFICIAL_JIANYING_REQUEST_ID_RE.match(request_id):
        raise ValueError(
            f"Invalid Jianying requestId {request_id!r}; must match ^[A-Za-z0-9_-]{{1,128}}$"
        )


def _validate_task_arguments(arguments: dict[str, Any]) -> None:
    _validate_request_id(str(arguments.get("requestId", "")))
    user_req = str(arguments.get("user_request", ""))
    if not user_req or len(user_req) > OFFICIAL_JIANYING_MAX_TEXT_LEN:
        raise ValueError(
            f"user_request must be 1..{OFFICIAL_JIANYING_MAX_TEXT_LEN} chars, got {len(user_req)}"
        )
    for opt_field in ("context", "creative_suggestions"):
        val = arguments.get(opt_field)
        if val is not None and len(str(val)) > OFFICIAL_JIANYING_MAX_TEXT_LEN:
            raise ValueError(
                f"{opt_field} must be <= {OFFICIAL_JIANYING_MAX_TEXT_LEN} chars, got {len(str(val))}"
            )
    attachments = arguments.get("attachments") or []
    if len(attachments) > OFFICIAL_JIANYING_MAX_ATTACHMENTS:
        raise ValueError(
            f"Official Jianying MCP allows at most {OFFICIAL_JIANYING_MAX_ATTACHMENTS} "
            f"attachments per call, got {len(attachments)}"
        )
    for idx, att in enumerate(attachments):
        if not isinstance(att, dict) or not att.get("path"):
            raise ValueError(f"attachments[{idx}] must include a host-local absolute 'path'")
        p = Path(att["path"])
        if not p.is_absolute():
            raise ValueError(f"attachments[{idx}].path must be absolute: {att['path']!r}")


# ---------------------------------------------------------------------------
# Portable Maker -> Jianying Official MCP Edit Plan Compiler
# ---------------------------------------------------------------------------


class JianyingAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=180)
    role: Literal["video", "audio", "subtitle", "plate", "overlay"]
    rel_ref: str = ""
    sha256: str | None = None
    exists: bool = True

    @field_validator("path")
    @classmethod
    def _must_be_absolute(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError(f"Attachment path must be absolute for Jianying MCP: {value!r}")
        return value


class JianyingTimelineSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    act_id: str
    shot_id: str
    timeline_start_ms: int = Field(ge=0)
    timeline_end_ms: int = Field(gt=0)
    source_in_ms: int = Field(ge=0)
    duration_frames: int = Field(gt=0)
    fit: Literal["crop", "pad"]
    media_name: str
    media_path: str
    media_sha256: str | None = None


class JianyingTaskBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_index: int = Field(ge=1)
    total_batches: int = Field(ge=1)
    tool_name: Literal["create_and_submit_task", "open_and_submit_task"]
    request_id: str
    arguments: dict[str, Any]


class JianyingEditPlan(BaseModel):
    """Self-contained plan persisted outside V1/V2 bundles for official Jianying MCP handoff."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    source_kind: Literal["director", "bundle", "rendered_acts", "rendered_video", "video_file"]
    source_dir: str
    job_slug: str
    project_name: str
    kind: Literal["editor", "hub"] = "editor"
    fps: int = Field(ge=1)
    width: int = 1920
    height: int = 1080
    total_frames: int = Field(ge=0)
    plan_digest: str
    host_conversation_id: str
    master_audio_path: str | None = None
    subtitle_srt_path: str | None = None
    subtitle_count: int = 0
    segments: list[JianyingTimelineSegment] = Field(default_factory=list)
    attachments: list[JianyingAttachment] = Field(default_factory=list)
    batches: list[JianyingTaskBatch] = Field(default_factory=list)
    missing_files: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    credits_disclosure: str = OFFICIAL_CREDITS_DISCLOSURE


def _format_srt_timestamp(sec: float) -> str:
    total_ms = max(0, int(round(sec * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def write_subtitles_srt(cues: list[SubtitleCueSpec], dest: Path) -> Path:
    """Write standard UTF-8 SRT file from Maker subtitle cues."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for idx, cue in enumerate(cues, 1):
        lines.append(str(idx))
        lines.append(f"{_format_srt_timestamp(cue.start_sec)} --> {_format_srt_timestamp(cue.end_sec)}")
        lines.append(cue.text.strip())
        lines.append("")
    dest.write_text("\n".join(lines), encoding="utf-8")
    return dest


def _resolve_local_media(
    rel_path: str,
    search_roots: list[Path],
) -> tuple[Path, bool]:
    for root in search_roots:
        candidate = (root / rel_path).resolve()
        if candidate.is_file():
            return candidate, True
    fallback = (search_roots[0] / rel_path).resolve()
    return fallback, False


def _truncate_text(text: str, limit: int = OFFICIAL_JIANYING_MAX_TEXT_LEN) -> str:
    if len(text) <= limit:
        return text
    suffix = "\n...(已截断，完整剪辑表见本地 jianying_plan.json)"
    return text[: limit - len(suffix)] + suffix


def _build_batch_prompt(
    *,
    source_kind: str,
    job_slug: str,
    fps: int,
    width: int,
    height: int,
    batch_index: int,
    total_batches: int,
    batch_attachments: list[JianyingAttachment],
    segments: list[JianyingTimelineSegment],
    user_instruction: str,
    has_subtitles: bool,
) -> tuple[str, str]:
    if batch_index == 1:
        if source_kind == "rendered_acts":
            header = (
                f"请将 Windows Maker2 渲染好的分幕视频导入多轨草稿「{job_slug}」（{width}x{height}，{fps}fps），"
                "按幕顺序排列在主视频轨，便于后续加转场、调节奏与精修。"
            )
        elif source_kind in ("rendered_video", "video_file"):
            header = (
                f"请将 Windows Maker2 渲染好的成片视频导入多轨草稿「{job_slug}」（{width}x{height}，{fps}fps），"
                "放在主视频轨 0ms 起点，保留原画面与音轨，准备进行二次剪辑与包装。"
            )
        else:
            header = f"请基于本地素材构建多轨剪辑草稿「{job_slug}」（{width}x{height}，{fps}fps）。"
    else:
        header = f"继续向草稿「{job_slug}」导入第 {batch_index}/{total_batches} 批本地素材并按时间轴拼接。"
    parts = [header]
    if user_instruction.strip():
        parts.append(f"附加制作要求：{user_instruction.strip()}")

    att_names = {a.name for a in batch_attachments}
    batch_segments = [s for s in segments if s.media_name in att_names]
    if batch_segments:
        parts.append("主视频轨片段（单位 ms，按时间轴顺序排列）：")
        for seg in batch_segments:
            parts.append(
                f"- {seg.act_id}/{seg.shot_id}: 素材={seg.media_name}, "
                f"源入点={seg.source_in_ms}ms, 时长={seg.duration_frames}帧, "
                f"时间轴=[{seg.timeline_start_ms},{seg.timeline_end_ms})ms, 适配={seg.fit}"
            )
    elif source_kind in ("rendered_video", "video_file"):
        vids = [a for a in batch_attachments if a.role == "video"]
        if vids:
            parts.append(f"主视频轨：导入 {vids[0].name} 至 0ms 起点。")

    audio_atts = [a for a in batch_attachments if a.role == "audio"]
    if audio_atts:
        parts.append(f"主音轨：将 {audio_atts[0].name} 放在主音频轨 0ms 起点，保留原素材画面静音，以主音轨为准。")
    sub_atts = [a for a in batch_attachments if a.role == "subtitle"]
    if sub_atts and has_subtitles:
        parts.append(f"字幕轨：导入字幕文件 {sub_atts[0].name} 并与时间轴对齐。")

    user_request = _truncate_text("\n".join(parts))

    ctx_lines = [
        f"来源：Maker 项目 {job_slug}（类型={source_kind}，批次 {batch_index}/{total_batches}）。",
        "本批附件用途：",
    ]
    for att in batch_attachments:
        ctx_lines.append(f"- {att.name}: {att.role}")
    context = _truncate_text("\n".join(ctx_lines))
    return user_request, context


def _count_srt_entries(path: Path) -> int:
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if "-->" in line)


def build_jianying_plan(
    source_dir: Path,
    *,
    kind: Literal["editor", "hub"] = "editor",
    mode: Literal["preview", "final"] = "preview",
    media_root: Path | None = None,
    inventory_root: Path | None = None,
    project_id: str | None = None,
    workspace_id: str | None = None,
    project_name: str | None = None,
    user_instruction: str = "",
    output_dir: Path | None = None,
    check_exists: bool = True,
    prefer_final_video: bool = False,
) -> tuple[JianyingEditPlan, Path]:
    """Compile a Maker director dir, V1/V2 bundle, Maker2 rendered output dir, or MP4 file into a Jianying MCP plan.

    Never writes into ``bundles/<job_slug>`` so V1/V2 relative-path audit and digests stay untouched.
    """
    src = Path(source_dir).expanduser().resolve()
    is_video_file = src.is_file() and src.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm")
    is_director = src.is_dir() and (src / "edit.json").is_file()
    is_bundle = src.is_dir() and (src / "render_manifest.json").is_file()
    is_rendered_dir = src.is_dir() and (
        (src / "acts_manifest.json").is_file() or (src / "qa_report.json").is_file()
    )
    if not (is_video_file or is_director or is_bundle or is_rendered_dir):
        raise FileNotFoundError(
            f"{src} is not a director dir (edit.json), bundle dir (render_manifest.json), "
            "Maker2 rendered output dir (acts_manifest.json / qa_report.json), or video file (.mp4/.mov)"
        )

    warnings: list[str] = []
    missing_files: list[str] = []
    segments: list[JianyingTimelineSegment] = []
    attachments_by_path: dict[str, JianyingAttachment] = {}
    cues: list[SubtitleCueSpec] = []
    existing_srt_path: Path | None = None
    master_audio_abs: str | None = None
    width, height = 1920, 1080
    fps = 30
    total_frames = 0
    source_kind: Literal["director", "bundle", "rendered_acts", "rendered_video", "video_file"]

    def _register_attachment(
        path: Path,
        role: Literal["video", "audio", "subtitle", "plate", "overlay"],
        rel_ref: str,
        file_sha: str | None = None,
    ) -> JianyingAttachment:
        abs_str = str(path.resolve())
        exists = path.is_file()
        if not exists and abs_str not in missing_files:
            missing_files.append(abs_str)
        existing = attachments_by_path.get(abs_str)
        if existing is not None:
            return existing
        # Guarantee unique basename within attachments list for unambiguous prompt references
        used_names = {a.name for a in attachments_by_path.values()}
        base_name = path.name[:180]
        if base_name in used_names:
            stem = path.stem[:140]
            suffix = path.suffix[:20]
            tag = (file_sha or hashlib.sha256(abs_str.encode()).hexdigest())[:8]
            base_name = f"{stem}_{tag}{suffix}"
        att = JianyingAttachment(
            path=abs_str,
            name=base_name,
            role=role,
            rel_ref=rel_ref,
            sha256=file_sha,
            exists=exists,
        )
        attachments_by_path[abs_str] = att
        return att

    if is_director:
        source_kind = "director"
        edit = Edit.model_validate(read_json(src / "edit.json"))
        inventory = scan_takes(src)
        jobs: dict[str, Any] = {}
        plan_obj: dict[str, Any] | None = None
        if (src / "storyboard.json").is_file():
            from maker.director.review import review

            checks = review(src, assets=inventory_root)
            if checks["errors"]:
                raise ValueError(f"Review blocked: {checks['errors']}")
            plan_obj = read_json(src / "storyboard.json")["plan"]
            jobs = checks["budget"]["jobs"]
            if edit.fps != plan_obj["fps"]:
                raise ValueError("Timeline FPS mismatch")

        job_slug = edit.job_slug
        fps = edit.fps
        if plan_obj:
            cues = [
                SubtitleCueSpec(
                    start_sec=c["start_ms"] / 1000.0,
                    end_sec=c["end_ms"] / 1000.0,
                    text=c["text"],
                )
                for c in plan_obj["audio_timeline"]["cues"]
            ]
        else:
            cues = list(edit.subtitles)

        audio_path = local_file(src, edit.master_audio_path).resolve()
        audio_att = _register_attachment(audio_path, "audio", edit.master_audio_path)
        master_audio_abs = audio_att.path

        cursor_frames = 0
        for act in edit.acts:
            if act.html_path:
                warnings.append(
                    f"Act '{act.act_id}' includes programmatic HTML overlay '{act.html_path}'; "
                    "Jianying MCP imports video/audio/subtitle tracks natively. Render transparent "
                    "overlay via Maker2 if you also want to stack HTML/Three.js layers in Jianying."
                )
            for cut in act.cuts:
                if mode == "final" and not cut.approved:
                    raise ValueError(f"{cut.shot_id}: not approved")
                selected = cut.asset_sha256
                job = jobs.get(cut.task_id)
                if job:
                    if job["status"] != "selected":
                        raise ValueError(f"{cut.shot_id}: select or recheck {cut.task_id}")
                    locked = job["selection"]["sha256"]
                    if selected and selected != locked:
                        raise ValueError(f"{cut.shot_id}: selection conflict")
                    selected = locked
                take = inventory["takes"].get(selected)
                files = (
                    [f for f in take["paths"] if f.split("/")[1] == cut.task_id]
                    if take
                    else []
                )
                if not files:
                    raise ValueError(
                        f"{cut.shot_id}: missing explicit selection for {cut.task_id}, see takes.json"
                    )
                available = round((take["duration_ms"] - cut.source_in_ms) * fps / 1000)
                if available < cut.duration_frames:
                    raise ValueError(
                        f"{cut.shot_id}: short by {cut.duration_frames - max(0, available)} frames"
                    )
                media_abs = local_file(src, files[0]).resolve()
                att = _register_attachment(media_abs, "video", files[0], file_sha=selected)
                start_ms = round(cursor_frames * 1000 / fps)
                cursor_frames += cut.duration_frames
                end_ms = round(cursor_frames * 1000 / fps)
                segments.append(
                    JianyingTimelineSegment(
                        act_id=act.act_id,
                        shot_id=cut.shot_id,
                        timeline_start_ms=start_ms,
                        timeline_end_ms=end_ms,
                        source_in_ms=cut.source_in_ms,
                        duration_frames=cut.duration_frames,
                        fit=cut.fit,
                        media_name=att.name,
                        media_path=att.path,
                        media_sha256=selected,
                    )
                )
        total_frames = cursor_frames
        default_out = src / "jianying_mcp" / job_slug
    elif is_bundle:
        source_kind = "bundle"
        manifest = RenderManifest.model_validate(read_json(src / "render_manifest.json"))
        job_slug = manifest.job_slug
        fps = manifest.fps
        width, height = manifest.width, manifest.height
        cues = list(manifest.subtitles)

        search_roots: list[Path] = [src]
        if media_root is not None:
            search_roots.append(Path(media_root).expanduser().resolve())
        else:
            env_lib = os.environ.get("MAKER2_MEDIA_LIBRARY")
            if env_lib:
                search_roots.append(Path(env_lib).expanduser().resolve())

        if manifest.audio.master_audio_path:
            audio_p, _ = _resolve_local_media(manifest.audio.master_audio_path, search_roots)
            audio_att = _register_attachment(audio_p, "audio", manifest.audio.master_audio_path)
            master_audio_abs = audio_att.path

        cursor_frames = 0
        for act in manifest.acts:
            if act.video_clips:
                for idx, clip in enumerate(act.video_clips, 1):
                    media_p, _ = _resolve_local_media(clip.media_path, search_roots)
                    file_sha = Path(clip.media_path).stem
                    att = _register_attachment(media_p, "video", clip.media_path, file_sha=file_sha)
                    start_ms = round(cursor_frames * 1000 / fps)
                    cursor_frames += clip.duration_frames
                    end_ms = round(cursor_frames * 1000 / fps)
                    segments.append(
                        JianyingTimelineSegment(
                            act_id=act.act_id,
                            shot_id=f"{act.act_id}_clip_{idx:02d}",
                            timeline_start_ms=start_ms,
                            timeline_end_ms=end_ms,
                            source_in_ms=clip.source_in_ms,
                            duration_frames=clip.duration_frames,
                            fit=clip.fit,
                            media_name=att.name,
                            media_path=att.path,
                            media_sha256=file_sha,
                        )
                    )
                if act.html_path:
                    warnings.append(
                        f"Act '{act.act_id}' also specifies HTML overlay '{act.html_path}' "
                        "(not natively executable inside Jianying)."
                    )
            elif act.plate_path:
                plate_p, _ = _resolve_local_media(act.plate_path, search_roots)
                att = _register_attachment(plate_p, "plate", act.plate_path)
                start_ms = round(cursor_frames * 1000 / fps)
                cursor_frames += act.duration_frames
                end_ms = round(cursor_frames * 1000 / fps)
                segments.append(
                    JianyingTimelineSegment(
                        act_id=act.act_id,
                        shot_id=act.act_id,
                        timeline_start_ms=start_ms,
                        timeline_end_ms=end_ms,
                        source_in_ms=0,
                        duration_frames=act.duration_frames,
                        fit="crop",
                        media_name=att.name,
                        media_path=att.path,
                    )
                )
            else:
                cursor_frames += act.duration_frames
                warnings.append(
                    f"Act '{act.act_id}' is pure opaque HTML ({act.html_path}) with no video/plate file; "
                    "render it via Maker2 first if you need it as a Jianying video track."
                )
        total_frames = cursor_frames
        default_out = src.parent / "jianying_mcp" / job_slug
    elif is_rendered_dir:
        acts_manifest_file = src / "acts_manifest.json"
        qa_file = src / "qa_report.json"
        acts_meta = read_json(acts_manifest_file) if acts_manifest_file.is_file() else None
        qa_meta = read_json(qa_file) if qa_file.is_file() else {}

        job_slug = str(
            (acts_meta or {}).get("job_slug")
            or qa_meta.get("job_slug")
            or src.name
        )
        render_mode_tag = str(
            (acts_meta or {}).get("render_mode")
            or qa_meta.get("render_mode")
            or mode
        )
        probe = (qa_meta.get("verify_video_output") or {}).get("probe") or {}
        fps = int(round(float((acts_meta or {}).get("fps") or qa_meta.get("fps") or probe.get("fps") or 30)))
        width = int((acts_meta or {}).get("width") or probe.get("width") or 1920)
        height = int((acts_meta or {}).get("height") or probe.get("height") or 1080)

        if acts_meta and not prefer_final_video and acts_meta.get("acts"):
            source_kind = "rendered_acts"
            cursor_frames = 0
            for item in acts_meta["acts"]:
                act_rel = str(item["video_path"])
                act_vid = (src / act_rel).resolve()
                dur_frames = max(1, int(item["duration_frames"]))
                att = _register_attachment(act_vid, "video", act_rel)
                start_ms = round(cursor_frames * 1000 / fps)
                cursor_frames += dur_frames
                end_ms = round(cursor_frames * 1000 / fps)
                segments.append(
                    JianyingTimelineSegment(
                        act_id=str(item["act_id"]),
                        shot_id=f"act_{int(item.get('index', len(segments) + 1)):02d}",
                        timeline_start_ms=start_ms,
                        timeline_end_ms=end_ms,
                        source_in_ms=0,
                        duration_frames=dur_frames,
                        fit="crop",
                        media_name=att.name,
                        media_path=att.path,
                    )
                )
            total_frames = cursor_frames
            if acts_meta.get("master_audio"):
                aud = (src / str(acts_meta["master_audio"])).resolve()
                aud_att = _register_attachment(aud, "audio", str(acts_meta["master_audio"]))
                master_audio_abs = aud_att.path
            if acts_meta.get("subtitles"):
                cand_srt = (src / str(acts_meta["subtitles"])).resolve()
                if cand_srt.is_file():
                    existing_srt_path = cand_srt
        else:
            source_kind = "rendered_video"
            final_name = (acts_meta or {}).get("final_video") or f"{job_slug}_{render_mode_tag}.mp4"
            final_vid = (src / str(final_name)).resolve()
            if not final_vid.is_file():
                mp4s = sorted(p for p in src.glob("*.mp4") if not p.name.startswith("base_"))
                if mp4s:
                    final_vid = mp4s[0].resolve()
            vid_att = _register_attachment(final_vid, "video", final_vid.name)
            total_frames = int(
                qa_meta.get("actual_frames")
                or qa_meta.get("expected_frames")
                or round(float(probe.get("duration_sec") or 0.0) * fps)
            )
            if total_frames > 0:
                segments.append(
                    JianyingTimelineSegment(
                        act_id="full",
                        shot_id=job_slug,
                        timeline_start_ms=0,
                        timeline_end_ms=max(1, round(total_frames * 1000 / fps)),
                        source_in_ms=0,
                        duration_frames=total_frames,
                        fit="crop",
                        media_name=vid_att.name,
                        media_path=vid_att.path,
                    )
                )
            srt_name = (acts_meta or {}).get("subtitles") or f"{job_slug}_{render_mode_tag}.srt"
            cand_srt = (src / str(srt_name)).resolve()
            if not cand_srt.is_file():
                cand_srt = final_vid.with_suffix(".srt")
            if cand_srt.is_file():
                existing_srt_path = cand_srt
        default_out = src / "jianying_mcp"
    else:
        source_kind = "video_file"
        job_slug = src.stem
        _register_attachment(src, "video", src.name)
        cand_srt = src.with_suffix(".srt")
        if cand_srt.is_file():
            existing_srt_path = cand_srt
        default_out = src.parent / "jianying_mcp" / job_slug

    out_dir = Path(output_dir).expanduser().resolve() if output_dir else default_out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    subtitle_srt_abs: str | None = None
    subtitle_count = len(cues)
    if cues:
        srt_path = write_subtitles_srt(cues, out_dir / "subtitles.srt")
        sub_att = _register_attachment(srt_path, "subtitle", "subtitles.srt")
        subtitle_srt_abs = sub_att.path
    elif existing_srt_path is not None:
        sub_att = _register_attachment(existing_srt_path, "subtitle", existing_srt_path.name)
        subtitle_srt_abs = sub_att.path
        subtitle_count = _count_srt_entries(existing_srt_path)

    if check_exists and missing_files:
        raise FileNotFoundError(
            "Local media files required by Jianying MCP are missing on this host: "
            + ", ".join(missing_files)
        )

    attachments = list(attachments_by_path.values())
    resolved_project_name = (project_name or job_slug)[:OFFICIAL_JIANYING_MAX_NAME_LEN]

    # Stable digest for idempotent requestId / hostConversationId
    digest_basis = {
        "source_kind": source_kind,
        "job_slug": job_slug,
        "kind": kind,
        "fps": fps,
        "segments": [s.model_dump(mode="json") for s in segments],
        "attachments": [(a.name, a.sha256 or a.rel_ref) for a in attachments],
        "subtitle_count": subtitle_count,
        "user_instruction": user_instruction.strip(),
        "project_id": project_id,
        "workspace_id": workspace_id,
    }
    plan_digest = hashlib.sha256(
        json.dumps(digest_basis, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    slug_safe = re.sub(r"[^A-Za-z0-9_-]+", "_", job_slug)[:40] or "job"
    host_conversation_id = f"maker_{slug_safe}_{plan_digest[:12]}"

    # Split attachments into official batches of <= 10 local files
    chunk_size = OFFICIAL_JIANYING_MAX_ATTACHMENTS
    att_chunks = [
        attachments[i : i + chunk_size] for i in range(0, len(attachments), chunk_size)
    ] or [[]]
    total_batches = len(att_chunks)

    batches: list[JianyingTaskBatch] = []
    for idx, chunk in enumerate(att_chunks, 1):
        req_id = f"mk_{slug_safe[:32]}_{plan_digest[:10]}_b{idx:02d}"
        user_req, context = _build_batch_prompt(
            source_kind=source_kind,
            job_slug=resolved_project_name,
            fps=fps,
            width=width,
            height=height,
            batch_index=idx,
            total_batches=total_batches,
            batch_attachments=chunk,
            segments=segments,
            user_instruction=user_instruction,
            has_subtitles=bool(subtitle_srt_abs),
        )
        use_open = (idx > 1) or bool(project_id or workspace_id)
        tool_name: Literal["create_and_submit_task", "open_and_submit_task"] = (
            "open_and_submit_task" if use_open else "create_and_submit_task"
        )
        args: dict[str, Any] = {
            "kind": kind,
            "requestId": req_id,
            "hostConversationId": host_conversation_id,
            "user_request": user_req,
            "context": context,
        }
        if chunk:
            args["attachments"] = [{"path": a.path, "name": a.name} for a in chunk]
        if tool_name == "create_and_submit_task":
            args["name"] = resolved_project_name
        else:
            if project_id:
                args["projectId"] = project_id
            if workspace_id:
                args["workspaceId"] = workspace_id
        _validate_task_arguments(args)
        batches.append(
            JianyingTaskBatch(
                batch_index=idx,
                total_batches=total_batches,
                tool_name=tool_name,
                request_id=req_id,
                arguments=args,
            )
        )

    plan = JianyingEditPlan(
        source_kind=source_kind,
        source_dir=str(src),
        job_slug=job_slug,
        project_name=resolved_project_name,
        kind=kind,
        fps=fps,
        width=width,
        height=height,
        total_frames=total_frames,
        plan_digest=plan_digest,
        host_conversation_id=host_conversation_id,
        master_audio_path=master_audio_abs,
        subtitle_srt_path=subtitle_srt_abs,
        subtitle_count=subtitle_count,
        segments=segments,
        attachments=attachments,
        batches=batches,
        missing_files=missing_files,
        warnings=warnings,
    )
    plan_path = out_dir / "jianying_plan.json"
    plan_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return plan, plan_path


def execute_jianying_plan(
    plan: JianyingEditPlan,
    client: JianyingMCPClient,
    *,
    session_path: Path | None = None,
    batch_index: int | None = None,
    project_id_override: str | None = None,
    workspace_id_override: str | None = None,
) -> dict[str, Any]:
    """Execute one or all batches of a JianyingEditPlan via official Jianying MCP."""
    if plan.missing_files:
        raise FileNotFoundError(
            "Cannot submit to Jianying MCP while local files are missing: "
            + ", ".join(plan.missing_files)
        )

    target_batches = (
        [b for b in plan.batches if b.batch_index == batch_index]
        if batch_index is not None
        else list(plan.batches)
    )
    if not target_batches:
        raise ValueError(f"Batch index {batch_index} not found in plan (1..{len(plan.batches)})")

    active_project_id = project_id_override
    active_workspace_id = workspace_id_override
    results: list[dict[str, Any]] = []

    for batch in target_batches:
        args = dict(batch.arguments)
        tool_name = batch.tool_name
        if active_project_id and tool_name == "open_and_submit_task" and not args.get("projectId"):
            args["projectId"] = active_project_id
        if active_workspace_id and tool_name == "open_and_submit_task" and not args.get("workspaceId"):
            args["workspaceId"] = active_workspace_id

        if tool_name == "create_and_submit_task":
            resp = client.create_and_submit_task(args)
        else:
            resp = client.open_and_submit_task(args)

        data = resp.get("data") if isinstance(resp.get("data"), dict) else {}
        if data.get("projectId"):
            active_project_id = str(data["projectId"])
        if data.get("workspaceId"):
            active_workspace_id = str(data["workspaceId"])

        results.append(
            {
                "batch_index": batch.batch_index,
                "tool_name": tool_name,
                "request_id": batch.request_id,
                "task_id": data.get("taskId"),
                "project_id": data.get("projectId") or active_project_id,
                "workspace_id": data.get("workspaceId") or active_workspace_id,
                "response": resp,
            }
        )

    session_record = {
        "schema_version": 1,
        "job_slug": plan.job_slug,
        "kind": plan.kind,
        "plan_digest": plan.plan_digest,
        "host_conversation_id": plan.host_conversation_id,
        "project_id": active_project_id,
        "workspace_id": active_workspace_id,
        "last_task_id": results[-1].get("task_id") if results else None,
        "submitted_at_epoch": int(time.time()),
        "batches": results,
    }
    if session_path is not None:
        session_path.parent.mkdir(parents=True, exist_ok=True)
        session_path.write_text(
            json.dumps(session_record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return session_record


# ---------------------------------------------------------------------------
# Pluggable Editing Backends (Coexistence between Maker2 Bundle & Jianying MCP)
# ---------------------------------------------------------------------------


@dataclass
class BackendCompileResult:
    backend: str
    artifact_path: Path
    metadata: dict[str, Any] = field(default_factory=dict)


class EditingBackend(Protocol):
    name: str

    def compile(
        self,
        director: Path,
        *,
        mode: Literal["preview", "final"] = "preview",
        inventory_root: Path | None = None,
        **kwargs: Any,
    ) -> BackendCompileResult: ...


class Maker2BundleBackend:
    """Default Maker V2 portable render bundle backend (zero absolute paths, Maker2 GPU render)."""

    name = "maker2"

    def compile(
        self,
        director: Path,
        *,
        mode: Literal["preview", "final"] = "preview",
        inventory_root: Path | None = None,
        **kwargs: Any,
    ) -> BackendCompileResult:
        bundle_dir = compile_edit(director, mode=mode, inventory_root=inventory_root)
        return BackendCompileResult(
            backend=self.name,
            artifact_path=bundle_dir,
            metadata={"mode": mode, "manifest": str(bundle_dir / "render_manifest.json")},
        )


class JianyingMCPBackend:
    """Official Jianying MCP handoff backend (isolated from V1/V2 bundles, host-local paths)."""

    name = "jianying"

    def compile(
        self,
        director: Path,
        *,
        mode: Literal["preview", "final"] = "preview",
        inventory_root: Path | None = None,
        **kwargs: Any,
    ) -> BackendCompileResult:
        plan, plan_path = build_jianying_plan(
            director,
            kind=kwargs.get("kind", "editor"),
            mode=mode,
            media_root=kwargs.get("media_root"),
            inventory_root=inventory_root,
            project_id=kwargs.get("project_id"),
            workspace_id=kwargs.get("workspace_id"),
            project_name=kwargs.get("project_name"),
            user_instruction=kwargs.get("user_instruction", ""),
            output_dir=kwargs.get("output_dir"),
            check_exists=kwargs.get("check_exists", True),
        )
        return BackendCompileResult(
            backend=self.name,
            artifact_path=plan_path,
            metadata={
                "mode": mode,
                "kind": plan.kind,
                "batches": len(plan.batches),
                "attachments": len(plan.attachments),
                "plan_digest": plan.plan_digest,
            },
        )


EDITING_BACKENDS: dict[str, EditingBackend] = {
    "maker2": Maker2BundleBackend(),
    "jianying": JianyingMCPBackend(),
}


def compile_with_backend(
    director: Path,
    *,
    backend: Literal["maker2", "jianying", "both"] = "maker2",
    mode: Literal["preview", "final"] = "preview",
    inventory_root: Path | None = None,
    **kwargs: Any,
) -> list[BackendCompileResult]:
    """Compile a director edit using maker2, jianying, or both backends side by side."""
    if backend == "both":
        targets = ("maker2", "jianying")
    elif backend in EDITING_BACKENDS:
        targets = (backend,)
    else:
        raise ValueError(f"Unsupported editing backend {backend!r}; choose maker2, jianying, or both")

    outputs: list[BackendCompileResult] = []
    for name in targets:
        outputs.append(
            EDITING_BACKENDS[name].compile(
                director,
                mode=mode,
                inventory_root=inventory_root,
                **kwargs,
            )
        )
    return outputs
