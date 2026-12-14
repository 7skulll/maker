"""Configuration for the Maker production service."""

from __future__ import annotations

from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Maker API and background worker."""

    model_config = SettingsConfigDict(env_prefix="MAKER_", env_file=".env", extra="ignore")

    data_dir: Path = Field(default=Path("./data"))
    host: str = "127.0.0.1"
    port: int = 8000

    # Resource & safety quotas
    max_upload_bytes: int = 200 * 1024 * 1024  # 200 MB
    max_image_pixels: int = 36_000_000  # 36 MP
    max_media_duration_ms: int = 600_000  # 10 min
    subprocess_timeout_sec: float = 180.0
    worker_concurrency: int = 2
    lease_duration_sec: int = 60
    worker_poll_interval_sec: float = 0.25
    enable_embedded_worker: bool = True

    # Rendering defaults
    preview_scale_factor: float = 0.5
    default_target_lufs: float = -14.0
    strict_template_export: bool = False
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    use_playwright_renderer: bool = True

    # External provider authorization (service-level policy)
    allow_external_providers: bool = False
    provider_budget_limit_usd: float = 5.0
    provider_timeout_sec: float = 30.0

    @property
    def db_path(self) -> Path:
        return self.data_dir / "maker.db"

    @property
    def projects_dir(self) -> Path:
        return self.data_dir / "projects"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def budget_log_path(self) -> Path:
        return self.data_dir / "budget_ledger.json"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
