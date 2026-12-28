"""Official Blender MCP (Blender Lab) local adapter.

The adapter talks to the official ``blender-mcp`` server over STDIO.  The
server connects to the Blender extension over its local TCP bridge.  Maker2
therefore owns discovery, diagnostics, process cleanup, and tool invocation
without replacing or reimplementing Blender Lab's MCP server.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from maker.adapters.mcp_stdio import (
    MCPProtocolError,
    MCPTimeoutError,
    MCPToolError,
    StdioMCPClient,
)

OFFICIAL_BLENDER_MCP_PROJECT = "https://projects.blender.org/lab/blender_mcp"
OFFICIAL_BLENDER_MCP_VERSION = "1.0.2"
OFFICIAL_BLENDER_VERSION_MIN = (5, 1, 0)
OFFICIAL_BLENDER_MCP_PORT = 9876


class BlenderMCPConfig(BaseSettings):
    """Runtime settings forwarded to the official Blender MCP processes."""

    model_config = SettingsConfigDict(
        env_prefix="MAKER_BLENDER_MCP_",
        env_file=".env",
        extra="ignore",
    )

    command: str | None = Field(
        default=None,
        description="Optional override for the blender-mcp executable.",
    )
    args_json: str | None = Field(
        default=None,
        description="Optional JSON list overriding the official server launch arguments.",
    )
    blender_path: str | None = Field(
        default_factory=lambda: os.environ.get("BLENDER_PATH"),
        description="Blender executable forwarded to the official server as BLENDER_PATH.",
    )
    host: str = Field(
        default_factory=lambda: os.environ.get("BLENDER_MCP_HOST", "localhost"),
        description="Host of the Blender add-on TCP bridge.",
    )
    port: int = Field(
        default_factory=lambda: int(os.environ.get("BLENDER_MCP_PORT", str(OFFICIAL_BLENDER_MCP_PORT))),
        ge=1,
        le=65535,
    )
    protocol_version: str = "2025-03-26"
    timeout_sec: float = Field(default=300.0, gt=0.0, le=3600.0)

    def resolve_launch_command(self) -> list[str]:
        """Build the STDIO command for the official ``blender-mcp`` server."""
        exe = self.command
        if not exe:
            exe = shutil.which("blender-mcp")
            if not exe:
                script_name = "blender-mcp.exe" if sys.platform == "win32" else "blender-mcp"
                sibling = Path(sys.executable).with_name(script_name)
                exe = str(sibling) if sibling.is_file() else "blender-mcp"

        if self.args_json:
            parsed = json.loads(self.args_json)
            if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
                raise ValueError("MAKER_BLENDER_MCP_ARGS_JSON must be a JSON list of strings")
            return [exe, *parsed]
        return [exe]

    def build_env(self) -> dict[str, str]:
        env = dict(os.environ)
        if self.blender_path:
            env["BLENDER_PATH"] = self.blender_path
        env["BLENDER_MCP_HOST"] = self.host
        env["BLENDER_MCP_PORT"] = str(self.port)
        return env


class BlenderMCPClient:
    """Typed facade around the official Blender MCP STDIO server."""

    def __init__(self, config: BlenderMCPConfig | None = None) -> None:
        self.config = config or BlenderMCPConfig()
        self._transport = StdioMCPClient(
            self.config.resolve_launch_command(),
            env=self.config.build_env(),
            timeout_sec=self.config.timeout_sec,
            protocol_version=self.config.protocol_version,
            client_name="maker2-blender-bridge",
        )

    def __enter__(self) -> BlenderMCPClient:
        self._transport.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._transport.close()

    @property
    def server_info(self) -> dict[str, Any]:
        return self._transport.server_info

    @property
    def stderr_tail(self) -> str:
        return self._transport.stderr_tail

    def list_tools(self) -> list[dict[str, Any]]:
        return self._transport.list_tools()

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        return self._transport.call_tool(name, arguments, timeout_sec=timeout_sec)


def _resolve_executable(value: str | None, default_name: str | None = None) -> str | None:
    if value:
        path = Path(value).expanduser()
        if path.is_file():
            return str(path.resolve())
        return shutil.which(value)
    return shutil.which(default_name) if default_name else None


def probe_blender_runtime(blender_path: str | None = None) -> dict[str, Any]:
    """Check that Blender can launch from the CLI and meets the extension minimum."""
    requested = blender_path or os.environ.get("BLENDER_PATH")
    resolved = _resolve_executable(requested, "blender")
    report: dict[str, Any] = {
        "requested_path": requested,
        "resolved_path": resolved,
        "found": resolved is not None,
        "min_version": ".".join(str(part) for part in OFFICIAL_BLENDER_VERSION_MIN),
        "launch_ok": False,
        "version": None,
        "version_ok": False,
    }
    if not resolved:
        report["error"] = "Blender executable not found on PATH; set --blender-path or BLENDER_PATH"
        return report

    try:
        proc = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        report["error"] = str(exc)
        return report

    report["exit_code"] = proc.returncode
    output = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
    if output:
        report["output"] = output[:2000]
    match = re.search(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?", output)
    if match:
        version = tuple(int(part or 0) for part in match.groups())
        report["version"] = ".".join(str(part) for part in version)
        report["version_ok"] = version >= OFFICIAL_BLENDER_VERSION_MIN
    report["launch_ok"] = proc.returncode == 0 and report["version"] is not None
    if proc.returncode != 0:
        report["exit_code_hex"] = f"0x{proc.returncode & 0xFFFFFFFF:08X}"
        report["error"] = "Blender --version failed; repair the installation or choose another executable"
    return report


def probe_blender_bridge(host: str = "localhost", port: int = OFFICIAL_BLENDER_MCP_PORT) -> dict[str, Any]:
    """Check whether the Blender extension's local TCP bridge accepts connections."""
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return {"host": host, "port": port, "reachable": True, "error": None}
    except OSError as exc:
        return {"host": host, "port": port, "reachable": False, "error": str(exc)}


def command_available(command: str) -> bool:
    """Return whether a configured STDIO server executable can be resolved."""
    return _resolve_executable(command) is not None
