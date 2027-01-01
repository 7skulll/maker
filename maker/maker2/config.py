"""Runtime configuration for Maker2 (Windows GPU/CPU hardware render node)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Maker2Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MAKER2_", env_file=".env", extra="ignore")

    host: str = "0.0.0.0"
    port: int = 8090
    data_dir: Path = Field(default=Path("./maker2_data"))
    api_key: str = ""
    media_library: Path | None = None

    # Hardware acceleration defaults (auto-detects RTX 4060 h264_nvenc on Windows, VideoToolbox on Mac)
    default_encoder: Literal["auto", "nvenc", "videotoolbox", "qsv", "vaapi", "cpu"] = "auto"
    default_alpha_codec: Literal["qtrle", "ffv1", "vp9"] = "qtrle"
    default_workers: int = Field(default_factory=lambda: max(2, min(8, (os.cpu_count() or 4) // 2)))
    # Concurrent acts (each act internally shards Chromium workers). Capped by worker_budget // workers.
    parallel_acts: int = Field(default=4, ge=1, le=16)
    # Upper bound for simultaneous Chromium shard processes across all concurrent acts.
    worker_budget: int = Field(default_factory=lambda: max(4, min(12, (os.cpu_count() or 4) // 2)))
    # Stream-copy hard-cut stitching when possible (falls back to GPU re-encode).
    fast_concat: bool = True
    # Render hybrid_overlay plate base clip concurrently with transparent HTML overlay.
    overlap_hybrid: bool = True
    # Export per-act rendered MP4s + acts_manifest.json alongside the final MP4 (for downstream NLE/Jianying MCP editing).
    export_acts: bool = False
    # Use the GPU (ANGLE/D3D11) for headless Chromium compositing & canvas rasterization (Windows).
    gpu_browser: bool = Field(default_factory=lambda: sys.platform == "win32")
    # VRAM protection for Three.js/WebGL acts (prevents GPU context loss / 8GB VRAM contention on RTX 4060).
    three_max_workers: int = Field(default=2, ge=1, le=8)
    three_parallel_acts: int = Field(default=1, ge=1, le=4)
    three_webgl_backend: Literal["auto", "swiftshader", "hardware"] | None = None
    max_cache_bytes: int = 10 * 1024 * 1024 * 1024  # 10 GB NVMe act cache
    subprocess_timeout_sec: float = 900.0
    blender_path: Path | None = None
    blender_timeout_sec: int = Field(default=7200, ge=1)
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "maker2.db"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "act_cache"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
