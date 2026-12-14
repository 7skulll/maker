"""ProductionPlan models: timeline clips, carousel pages, and article sections."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class CropParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["cover", "contain"] = "cover"
    focus_x: float = Field(default=0.5, ge=0.0, le=1.0)
    focus_y: float = Field(default=0.5, ge=0.0, le=1.0)


class SubtitleCuePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., gt=0)
    text: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def check_interval(self) -> "SubtitleCuePlan":
        if self.start_ms >= self.end_ms:
            raise ValueError("Subtitle cue must satisfy 0 <= start_ms < end_ms")
        return self


class CameraKeyframePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame: int = Field(..., ge=0)
    x: float | None = None
    y: float | None = None
    zoom: float = Field(default=1.0, gt=0.05, le=20.0)
    rotation_deg: float = 0.0
    easing: str = "ease_in_out_cubic"


class PrevisSlotsPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layout_still: str | None = None
    animatic: str | None = None
    final: str | None = None


class VideoClipPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str = Field(..., min_length=1)
    asset_id: str | None = None
    media_kind: Literal["video", "image", "programmatic"]
    source_start_ms: int = Field(default=0, ge=0)
    source_end_ms: int = Field(default=0, ge=0)
    output_start_ms: int = Field(..., ge=0)
    output_end_ms: int = Field(..., gt=0)
    crop: CropParams = Field(default_factory=CropParams)
    subtitle_text: str | None = None
    shot_type: str = "medium"
    keep_source_audio: bool = False

    # Programmatic 2D motion clip fields
    block_template: str | None = None
    html_asset_id: str | None = None
    theme_id: str = "editorial_dark"
    camera_keyframes: list[CameraKeyframePlan] = Field(default_factory=list)
    props: dict[str, Any] = Field(default_factory=dict)
    preview_frame: int | None = Field(default=None, ge=0)
    motion_events: list[dict[str, Any]] = Field(default_factory=list)
    previs_slots: PrevisSlotsPlan = Field(default_factory=PrevisSlotsPlan)

    @model_validator(mode="after")
    def check_intervals(self) -> "VideoClipPlan":
        if self.output_start_ms >= self.output_end_ms:
            raise ValueError("Clip output interval must satisfy 0 <= output_start_ms < output_end_ms")
        if self.media_kind in {"video", "image"}:
            if not self.asset_id or not self.asset_id.strip():
                raise ValueError(f"Clip with media_kind='{self.media_kind}' requires non-empty asset_id")
            if self.source_start_ms >= self.source_end_ms:
                raise ValueError("Clip source interval must satisfy 0 <= source_start_ms < source_end_ms")
        elif self.media_kind == "programmatic":
            if not (self.block_template and self.block_template.strip()) and not (
                self.html_asset_id and self.html_asset_id.strip()
            ):
                raise ValueError("Programmatic clip requires either block_template or html_asset_id")
        return self


class AudioTrackPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: str = Field(..., min_length=1)
    asset_id: str | None = None
    role: Literal["voiceover", "bgm", "synthesized_tts"]
    start_ms: int = Field(default=0, ge=0)
    gain: float = Field(default=1.0, gt=0.0, le=4.0)
    loop: bool = False
    tts_text: str | None = None


class VideoOutputPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str
    kind: Literal["short_video"] = "short_video"
    width_px: int = Field(..., gt=0)
    height_px: int = Field(..., gt=0)
    fps: int = Field(..., ge=12, le=60)
    target_duration_ms: int = Field(..., gt=0)
    planned_duration_ms: int = Field(..., gt=0)
    target_lufs: float = -14.0
    burn_subtitles: bool = False
    subtitle_preset: Literal["clean_box", "cinematic", "karaoke_pop"] = "clean_box"
    image_motion: Literal["static", "zoom_in", "zoom_out", "pan"] = "static"
    transition: str | None = None
    transition_sec: float = 0.4
    generate_contact_sheet: bool = True
    cover_title: str = ""
    cover_asset_id: str | None = None
    clips: list[VideoClipPlan] = Field(default_factory=list)
    audio_tracks: list[AudioTrackPlan] = Field(default_factory=list)
    subtitles: list[SubtitleCuePlan] = Field(default_factory=list)
    locked_copy: list[str] = Field(default_factory=list)


class CarouselPagePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_id: str = Field(..., min_length=1)
    order: int = Field(..., ge=1)
    template: str = "clean_card"
    headline: str = Field(..., min_length=1)
    body: str = ""
    footer: str = ""
    asset_id: str | None = None
    alt_text: str = ""
    needs_confirmation: bool = False
    fact_sources: list[str] = Field(default_factory=list)


class CarouselOutputPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str
    kind: Literal["carousel"] = "carousel"
    width_px: int = Field(..., gt=0)
    height_px: int = Field(..., gt=0)
    template: str = "clean_card"
    strict_template: bool = False
    max_chars_per_page: int = 220
    font_asset_id: str | None = None
    pages: list[CarouselPagePlan] = Field(default_factory=list)
    locked_copy: list[str] = Field(default_factory=list)


class ArticleSectionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(..., min_length=1)
    order: int = Field(..., ge=1)
    heading: str = Field(..., min_length=1)
    body_markdown: str = ""
    asset_id: str | None = None
    alt_text: str = ""
    needs_confirmation: bool = False


class ArticleOutputPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str
    kind: Literal["article"] = "article"
    template: str = "editorial_article"
    max_width_px: int = 960
    strict_template: bool = False
    title: str = Field(..., min_length=1)
    subtitle: str = ""
    font_asset_id: str | None = None
    sections: list[ArticleSectionPlan] = Field(default_factory=list)
    locked_copy: list[str] = Field(default_factory=list)


class ProductionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    plan_revision: int = Field(..., ge=1)
    asset_versions: dict[str, str] = Field(default_factory=dict)  # asset_id -> sha256
    validation_summary: dict[str, Any] = Field(default_factory=dict)
    pending_confirmations: list[dict[str, Any]] = Field(default_factory=list)
    outputs: dict[str, VideoOutputPlan | CarouselOutputPlan | ArticleOutputPlan] = Field(
        default_factory=dict
    )
