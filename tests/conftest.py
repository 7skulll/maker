"""Shared fixtures for Maker test suites using deterministic synthetic media."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from libs.media_kit import synthesize_pulse_wav

from maker.api.app import create_app
from maker.config import Settings


@pytest.fixture(scope="session")
def sample_media_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("sample_media")

    # 1. Product photo (PNG 800x1000)
    img1 = Image.new("RGB", (800, 1000), (45, 92, 130))
    draw1 = ImageDraw.Draw(img1)
    draw1.rectangle([120, 180, 680, 820], fill=(235, 224, 200))
    draw1.ellipse([260, 320, 540, 600], fill=(180, 95, 50))
    img1.save(d / "product.png", format="PNG")

    # 2. Second photo (PNG 1200x800)
    img2 = Image.new("RGB", (1200, 800), (30, 60, 55))
    draw2 = ImageDraw.Draw(img2)
    draw2.rectangle([100, 100, 1100, 700], fill=(220, 232, 225))
    img2.save(d / "detail.png", format="PNG")

    # 3. Synthetic voiceover WAV (4s) & long voiceover WAV (12s) via libs.media_kit
    synthesize_pulse_wav(d / "voice_4s.wav", bpm=120.0, duration_sec=4.0)
    synthesize_pulse_wav(d / "voice_30s.wav", bpm=100.0, duration_sec=30.0)
    synthesize_pulse_wav(d / "bgm_4s.wav", bpm=90.0, duration_sec=4.0)

    # 4. Synthetic short video clip (3s 640x480 H.264/AAC MP4) via ffmpeg
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=640x480:rate=30:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(d / "demo_clip.mp4"),
        ],
        check=True,
    )
    return d


@pytest.fixture()
def app_env(tmp_path: Path) -> dict[str, Any]:
    settings = Settings(
        data_dir=tmp_path / "data",
        use_playwright_renderer=True,
        allow_external_providers=False,
    )
    app = create_app(settings, start_background_worker=False)
    client = TestClient(app)
    return {
        "settings": settings,
        "app": app,
        "client": client,
        "worker": app.state.worker,
        "db": app.state.db,
    }


@pytest.fixture
def transport_only(monkeypatch):
    """Synthetic transport/codec fixtures contain no creative track. Never invoke Codex."""
    from maker.maker1 import motion_gate
    monkeypatch.setattr(motion_gate, "verify_release", lambda *args: {})
