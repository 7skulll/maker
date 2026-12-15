"""Runtime configuration for Maker2 (Windows GPU/CPU hardware render node)."""

from __future__ import annotations

import os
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

    # Hardware acceleration defaults (auto-detects RTX 4060 h264_nvenc on Windows, VideoToolbox on Mac)
    default_encoder: Literal["auto", "nvenc", "videotoolbox", "qsv", "vaapi", "cpu"] = "auto"
    default_alpha_codec: Literal["qtrle", "ffv1", "vp9"] = "qtrle"
    default_workers: int = Field(default_factory=lambda: max(2, min(6, (os.cpu_count() or 4) // 2)))
    max_cache_bytes: int = 10 * 1024 * 1024 * 1024  # 10 GB NVMe act cache
    subprocess_timeout_sec: float = 900.0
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
