"""Input contracts for projects, jobs, revisions, and approvals."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)
    project_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{3,64}$")
    allow_external_providers: bool = False
    budget_limit_usd: float = Field(default=5.0, ge=0.0, le=1000.0)


class SourceBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: str = Field(..., min_length=1)
    trace_id: str = Field(..., min_length=1)
    artifact_id: str = Field(..., min_length=1)
    version: str = Field(default="1")


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(..., min_length=1, max_length=2000)
    audience: str = Field(default="", max_length=500)
    language: str = Field(default="zh-CN", min_length=2, max_length=32)
    requirements: list[str] = Field(default_factory=list)
    locked_copy: list[str] = Field(default_factory=list)
    locked_asset_ids: list[str] = Field(default_factory=list)
    preserve_original_audio: bool = False
    title: str | None = Field(default=None, max_length=200)
    script: str | None = Field(default=None, max_length=20000)
    outline: str | None = Field(default=None, max_length=20000)
    body_markdown: str | None = Field(default=None, max_length=50000)
    hook: str | None = Field(default=None, max_length=500)
    card_prompts: list[dict[str, Any]] = Field(default_factory=list)


class AssetRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(..., min_length=1, max_length=128)
    role: Literal[
        "product_photo",
        "image",
        "video_source",
        "voiceover",
        "bgm",
        "cover_image",
        "font",
        "brief_doc",
        "subtitle",
    ]
    locked: bool = False
    required: bool = True
    trim_start_ms: int | None = Field(default=None, ge=0)
    trim_end_ms: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_trim_interval(self) -> "AssetRef":
        if self.trim_start_ms is not None and self.trim_end_ms is not None:
            if self.trim_start_ms >= self.trim_end_ms:
                raise ValueError("trim interval must satisfy 0 <= trim_start_ms < trim_end_ms")
        return self


class ShortVideoOutputSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: Literal["short_video"] = "short_video"
    width_px: int = Field(default=1080, gt=0, le=3840)
    height_px: int = Field(default=1920, gt=0, le=3840)
    target_duration_ms: int = Field(default=30000, gt=0, le=600_000)
    fps: int = Field(default=30, ge=12, le=60)
    target_lufs: float = Field(default=-14.0, ge=-30.0, le=-6.0)
    burn_subtitles: bool = False
    subtitle_preset: Literal["clean_box", "cinematic", "karaoke_pop"] = "clean_box"
    image_motion: Literal["static", "zoom_in", "zoom_out", "pan"] = "static"
    transition: str | None = Field(default=None, max_length=32)
    transition_sec: float = Field(default=0.4, ge=0.1, le=2.0)
    generate_contact_sheet: bool = True
    require_exact_assets_fill: bool = False

    @model_validator(mode="after")
    def validate_even_dimensions(self) -> "ShortVideoOutputSpec":
        if self.width_px % 2 != 0 or self.height_px % 2 != 0:
            raise ValueError("short_video width_px and height_px must be positive even integers")
        return self


class CarouselOutputSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: Literal["carousel"] = "carousel"
    width_px: int = Field(default=1080, gt=0, le=4096)
    height_px: int = Field(default=1440, gt=0, le=4096)
    page_count: int = Field(default=5, ge=1, le=20)
    template: str = Field(default="clean_card", min_length=1, max_length=64)
    strict_template: bool = False
    max_chars_per_page: int = Field(default=220, ge=20, le=2000)


class ArticleOutputSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: Literal["article"] = "article"
    template: str = Field(default="editorial_article", min_length=1, max_length=64)
    max_width_px: int = Field(default=960, gt=0, le=2400)
    strict_template: bool = False


OutputSpec = Annotated[
    ShortVideoOutputSpec | CarouselOutputSpec | ArticleOutputSpec,
    Field(discriminator="kind"),
]


class GenerationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_external_providers: bool = False
    allow_tts: bool = False
    allow_ai_image: bool = False
    max_cost_usd: float = Field(default=1.0, ge=0.0, le=100.0)
    allowed_asset_ids_for_external: list[str] = Field(default_factory=list)


class ApprovalPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: Literal["auto", "manual"] = "auto"
    preview: Literal["auto", "manual"] = "manual"


class JobCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    project_id: str | None = None
    profile_name: str | None = Field(default=None, min_length=1, max_length=128)
    persona_scores: dict[str, float] | None = None
    persona_blocking: bool = False
    persona_redline_triggered: bool = False
    source_brief: SourceBrief | None = None
    brief: Brief
    assets: list[AssetRef] = Field(default_factory=list)
    outputs: list[OutputSpec] = Field(..., min_length=1)
    generation: GenerationPolicy = Field(default_factory=GenerationPolicy)
    approval: ApprovalPolicy = Field(default_factory=ApprovalPolicy)

    @model_validator(mode="after")
    def validate_unique_output_ids(self) -> "JobCreateRequest":
        seen: set[str] = set()
        for out in self.outputs:
            if out.output_id in seen:
                raise ValueError(f"Duplicate output_id: {out.output_id}")
            seen.add(out.output_id)
        return self


class ProfileCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=128)
    dimensions: dict[str, str] = Field(default_factory=dict)
    overwrite: bool = False


class ProfileDimensionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str


class ProfileMemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_str: str = Field(..., min_length=4, max_length=32)
    source: str = Field(..., min_length=1, max_length=256)
    finding: str = Field(..., min_length=1, max_length=2000)
    action_hint: str = Field(..., min_length=1, max_length=2000)
    filename: str = Field(default="memory.md", min_length=4, max_length=64)
    dedupe: bool = True


class ProfileDeltasRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deltas: list[dict[str, Any]] = Field(..., min_length=1)
    date_str: str | None = None
    dry_run: bool = True
    dedupe: bool = True


class PersonaCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension_scores: dict[str, float]
    redline_triggered: bool = False
    blocking: bool = False
    weights: dict[str, float] | None = None


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_plan_revision: int = Field(..., ge=0)
    output_id: str | None = None
    add_assets: list[AssetRef] = Field(default_factory=list)
    replace_assets: dict[str, str] = Field(default_factory=dict)  # old_asset_id -> new_asset_id
    brief_patch: dict[str, Any] = Field(default_factory=dict)
    page_edits: dict[str, dict[str, Any]] = Field(default_factory=dict)  # page_id -> {headline, body, asset_id, alt_text}
    clip_edits: dict[str, dict[str, Any]] = Field(default_factory=dict)  # clip_id -> {source_start_ms, source_end_ms, subtitle_text, asset_id}
    output_spec_patch: dict[str, dict[str, Any]] = Field(default_factory=dict)  # output_id -> field patches
    actor: str = Field(default="user", min_length=1, max_length=128)


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: Literal["plan", "preview"]
    plan_revision: int = Field(..., ge=1)
    output_id: str | None = None  # None means approve all outputs at this stage/revision
    decision: Literal["approve", "reject"] = "approve"
    actor: str = Field(default="user", min_length=1, max_length=128)
    note: str | None = Field(default=None, max_length=1000)
