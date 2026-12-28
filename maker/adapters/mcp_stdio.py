"""Small zero-dependency MCP client used by local Maker adapters.

The client intentionally covers only the parts needed by Maker: initialize,
list tools, call tools, notifications, and deterministic subprocess cleanup.
"""

from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path
from typing import Any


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


class StdioMCPClient:
    """Minimal JSON-RPC 2.0 MCP client over STDIO (NDJSON & Content-Length compatible)."""

    def __init__(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        timeout_sec: float = 60.0,
        protocol_version: str = "2025-03-26",
        client_name: str = "maker-mcp-bridge",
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
        parsed = extract_tool_payload(res)
        if res.get("isError"):
            raise MCPToolError(
                f"MCP tool '{name}' returned error: {parsed.get('text') or parsed}",
                payload=parsed,
            )
        return parsed


def extract_tool_payload(raw_result: dict[str, Any]) -> dict[str, Any]:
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
