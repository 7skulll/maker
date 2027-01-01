"""Portable, relative-path Render Bundle contract shared by Maker1 (Mac) and Maker2 (Windows)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from .blender import BlenderScene
from pydantic import BaseModel, Field, field_validator, model_validator


def _validate_rel_path(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    normalized = value.replace("\\", "/").strip()
    if not normalized:
        raise ValueError(f"{field_name} must be a non-empty relative path")
    p = Path(normalized)
    if p.is_absolute() or normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise ValueError(f"{field_name} must be relative (no absolute Mac/Windows path): {value!r}")
    if ".." in p.parts:
        raise ValueError(f"{field_name} cannot escape bundle root with '..': {value!r}")
    return normalized


class SubtitleCueSpec(BaseModel):
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(gt=0.0)
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check_order(self) -> SubtitleCueSpec:
        if self.end_sec <= self.start_sec:
            raise ValueError("subtitle cue end_sec must be > start_sec")
        return self


class VideoClipSpec(BaseModel, extra="forbid"):
    media_path: str = Field(pattern=r"^media/[0-9a-f]{64}\.(mp4|mov|webm|mkv)$")
    source_in_ms: int = Field(ge=0, strict=True)
    duration_frames: int = Field(gt=0, strict=True)
    fit: Literal["crop", "pad"]


class ThreeQualitySpec(BaseModel):
    """Optional per-act Three.js quality overrides (layered on top of preview/final defaults)."""

    tier: Literal["audit", "preview", "final"] | None = None
    shadow_map_size: int | None = Field(default=None, ge=256, le=4096)
    msaa_samples: int | None = Field(default=None, ge=0, le=8)
    bloom: bool | None = None
    bloom_strength: float | None = Field(default=None, ge=0.0, le=3.0)
    bloom_radius: float | None = Field(default=None, ge=0.0, le=2.0)
    bloom_threshold: float | None = Field(default=None, ge=0.0, le=2.0)
    particle_scale: float | None = Field(default=None, ge=0.1, le=2.0)
    env_intensity: float | None = Field(default=None, ge=0.0, le=4.0)
    tone_mapping_exposure: float | None = Field(default=None, ge=0.2, le=3.0)


class ActRenderSpec(BaseModel):
    """One self-contained act/scene in the render bundle."""

    act_id: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_\-]+$")
    mode: Literal["opaque_html", "hybrid_overlay", "blender_scene"] = "opaque_html"
    blender_scene: BlenderScene | None = None
    renderer: Literal["auto", "html2d", "three"] = "auto"
    webgl: bool | None = None
    three_quality: ThreeQualitySpec | None = None
    html_path: str = Field(description="Relative path to self-contained HTML implementing window.seekFrame")
    extra_assets: list[str] = Field(
        default_factory=list,
        description="Optional relative paths to local JS/3D models/textures required by this act (included in cache key).",
    )
    duration_frames: int = Field(gt=0)
    props: dict[str, Any] = Field(default_factory=dict)

    # Optional cinema plate backing (used when mode == "hybrid_overlay")
    video_clips: list[VideoClipSpec] = Field(default_factory=list)
    plate_path: str | None = None
    plate_motion: Literal["zoom_in", "zoom_out", "pan", "static"] = "zoom_in"
    plate_start_scale: float = Field(default=1.0, ge=0.5, le=3.0)
    plate_end_scale: float = Field(default=1.08, ge=0.5, le=3.0)
    plate_focus: tuple[float, float] = (0.5, 0.5)
    # Optional secondary plate with crossfade inside the same act (e.g. Act 6 monolith -> neural)
    secondary_plate_path: str | None = None
    secondary_plate_cut_sec: float | None = Field(default=None, gt=0.0)
    secondary_plate_xfade_sec: float = Field(default=0.6, ge=0.0, le=3.0)

    # Transition FROM previous act INTO this act
    transition_in: Literal["hard_cut", "fade", "dissolve", "wipeleft", "smoothleft"] = "fade"
    transition_sec: float = Field(default=0.35, ge=0.0, le=3.0)

    @field_validator("html_path", "plate_path", "secondary_plate_path")
    @classmethod
    def _check_paths(cls, v: str | None, info: Any) -> str | None:
        return _validate_rel_path(v, info.field_name)

    @field_validator("extra_assets")
    @classmethod
    def _check_extra_assets(cls, items: list[str]) -> list[str]:
        cleaned: list[str] = []
        for idx, item in enumerate(items):
            norm = _validate_rel_path(item, f"extra_assets[{idx}]")
            assert norm is not None
            cleaned.append(norm)
        return cleaned

    @model_validator(mode="after")
    def _check_hybrid(self) -> ActRenderSpec:
        if (self.mode == "blender_scene") != (self.blender_scene is not None):
            raise ValueError("blender_scene mode and description must match")
        if self.blender_scene:
            if self.plate_path or self.secondary_plate_path or self.video_clips:
                raise ValueError("Blender foreground requires a dedicated HTML background")
            if any(b.poses[-1].frame >= self.duration_frames for b in self.blender_scene.objects):
                raise ValueError("Blender pose outside act")
        if self.video_clips:
            if self.mode != "hybrid_overlay" or self.plate_path or self.secondary_plate_path or self.secondary_plate_cut_sec:
                raise ValueError("Video clips require hybrid_overlay without still plates")
            if sum(c.duration_frames for c in self.video_clips) != self.duration_frames:
                raise ValueError("Video durations must sum to act duration_frames")
        elif self.mode == "hybrid_overlay" and not self.plate_path:
            raise ValueError(f"Act '{self.act_id}' uses hybrid_overlay but plate_path is missing")
        return self


class AudioMixSpec(BaseModel):
    """Master audio file (pre-mixed by Maker1 Audio-First) relative to bundle root."""

    master_audio_path: str | None = None
    target_lufs: float = Field(default=-14.0, ge=-30.0, le=-5.0)
    audio_bitrate: str = "192k"

    @field_validator("master_audio_path")
    @classmethod
    def _check_audio_path(cls, v: str | None) -> str | None:
        return _validate_rel_path(v, "master_audio_path")


class ColorGradeSpec(BaseModel):
    enabled: bool = True
    brightness: float = Field(default=0.0, ge=-1.0, le=1.0)
    contrast: float = Field(default=1.04, ge=0.0, le=3.0)
    saturation: float = Field(default=1.06, ge=0.0, le=3.0)
    gamma: float = Field(default=1.0, ge=0.1, le=5.0)
    vignette: float = Field(default=0.22, ge=0.0, le=1.0)
    grain: float = Field(default=5.5, ge=0.0, le=40.0)
    lut_path: str | None = None

    @field_validator("lut_path")
    @classmethod
    def _check_lut(cls, v: str | None) -> str | None:
        return _validate_rel_path(v, "lut_path")


class RenderManifest(BaseModel):
    """Complete, OS-independent render order created by Maker1 and executed by Maker2."""

    schema_version: Literal[1, 2] = 1
    project_name: str = Field(min_length=1)
    job_slug: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_\-]+$")
    trace_id: str | None = None

    width: int = Field(default=1920, ge=64, le=7680)
    height: int = Field(default=1080, ge=64, le=4320)
    fps: int = Field(default=30, ge=1, le=120)

    # Render profile: "preview" (960x540 @ 15fps ultrafast) or "final" (full resolution)
    render_mode: Literal["preview", "final"] = "final"
    encoder: Literal["auto", "nvenc", "videotoolbox", "qsv", "vaapi", "cpu"] = "auto"
    alpha_codec: Literal["qtrle", "ffv1", "vp9"] = "qtrle"
    crf: int = Field(default=19, ge=0, le=51)
    preset: str = "medium"
    workers: int = Field(default=4, ge=1, le=32)

    acts: list[ActRenderSpec] = Field(min_length=1)
    audio: AudioMixSpec = Field(default_factory=AudioMixSpec)
    color_grade: ColorGradeSpec = Field(default_factory=ColorGradeSpec)
    subtitles: list[SubtitleCueSpec] = Field(default_factory=list)

    contact_sheet_cols: int = Field(default=4, ge=1, le=8)
    contact_sheet_rows: int = Field(default=3, ge=1, le=8)
    cover_time_sec: float | None = Field(default=None, ge=0.0)


    @model_validator(mode="after")
    def _video_version(self) -> RenderManifest:
        video = any(a.video_clips for a in self.acts)
        if video != (self.schema_version == 2):
            raise ValueError("Video bundles require schema_version 2")
        if video or any(a.blender_scene for a in self.acts):
            if len({a.act_id.casefold() for a in self.acts}) != len(self.acts):
                raise ValueError("Duplicate act ID")
            if any(a.transition_in != "hard_cut" and a.transition_sec for a in self.acts[1:]):
                raise ValueError("Video bundles require hard cuts")
        return self


class JobProgress(BaseModel):
    """Live progress snapshot returned by Maker2 server."""

    job_id: str
    job_slug: str
    status: Literal["queued", "running", "waiting_blender", "succeeded", "failed", "canceled"]
    render_mode: Literal["preview", "final"]
    stage: str = "queued"
    progress_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    current_act: str | None = None
    encoder_used: str | None = None
    cache_hits: int = 0
    total_acts: int = 0
    elapsed_sec: float = 0.0
    error: str | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)
    created_at: str
    updated_at: str
