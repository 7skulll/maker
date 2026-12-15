"""Maker1 — MacBook Creative & Control Plane (LLM/Agent workflow, MiniMax TTS, Layer 1 audit, Bundle & Submit)."""

from __future__ import annotations

from maker.maker1.bundler import audit_bundle, pack_bundle, write_handoff_readme
from maker.maker1.client import Maker2Client
from maker.maker1.minimax_tts import MiniMaxTTSClient

__all__ = [
    "Maker2Client",
    "MiniMaxTTSClient",
    "audit_bundle",
    "pack_bundle",
    "write_handoff_readme",
]
