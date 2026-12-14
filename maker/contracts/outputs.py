"""Output contracts: QualityReport, ArtifactManifest, and Job status views."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class QualityCheckItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    category: Literal["technical", "content_review"]
    severity: Literal["info", "warning", "error"]
    passed: bool
    actual: Any = None
    target: Any = None
    message: str = ""
    target_ref: dict[str, Any] = Field(default_factory=dict)  # artifact_id / clip_id / page_id


class QualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str
    plan_revision: int
    stage: Literal["preview", "final"]
    passed: bool
    checks: list[QualityCheckItem] = Field(default_factory=list)
    measurements: dict[str, Any] = Field(default_factory=dict)


class ArtifactEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: str
    output_id: str
    stage: Literal["preview", "final"]
    role: str
    mime_type: str
    size_bytes: int
    sha256: str
    width_px: int | None = None
    height_px: int | None = None
    duration_ms: int | None = None
    source_asset_ids: list[str] = Field(default_factory=list)
    download_url: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ArtifactManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    project_id: str
    job_id: str
    output_id: str | None = None
    plan_revision: int
    release_revision: int
    source_brief: dict[str, Any] | None = None
    outputs: dict[str, dict[str, Any]] = Field(default_factory=dict)
    artifacts: list[ArtifactEntry] = Field(default_factory=list)


class OutputStatusView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str
    kind: str
    status: str
    plan_revision: int
    release_revision: int
    plan_approved_revision: int
    preview_approved_revision: int
    quality_report: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    artifacts: list[ArtifactEntry] = Field(default_factory=list)


class JobStatusView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    project_id: str
    status: str
    current_stage: str | None = None
    plan_revision: int
    release_revision: int
    source_brief: dict[str, Any] | None = None
    waiting_fields: list[dict[str, Any]] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    error: dict[str, Any] | None = None
    outputs: dict[str, OutputStatusView] = Field(default_factory=dict)
    plan: dict[str, Any] | None = None
    created_at: str
    updated_at: str
