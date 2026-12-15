"""Maker2 — Windows Pure-Hardware GPU/CPU Render Server (i7-14600KF sharding + RTX 4060 NVENC)."""

from __future__ import annotations

from maker.maker2.config import Maker2Settings
from maker.maker2.engine import HardwareRenderEngine, RenderExecutionResult
from maker.maker2.server import create_maker2_app

__all__ = [
    "HardwareRenderEngine",
    "Maker2Settings",
    "RenderExecutionResult",
    "create_maker2_app",
]
