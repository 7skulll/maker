"""Contracts for the Maker Visual Director System (V1).

Defines the canonical data hierarchy (DirectorPlan -> Sequence -> Shot -> Beat),
global-frame timeline invariants, input brief/cue contracts, and locking/retime
structures without coupling to existing V3 or render-protocol models.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def ms_to_frames(ms: int, fps: int) -> int:
    """Convert milliseconds to an integer frame index using round-half-up."""
    if ms < 0:
        raise ValueError("ms must be non-negative")
    if fps <= 0:
        raise ValueError("fps must be positive")
    return (ms * fps + 500) // 1000


class VoiceoverCue(BaseModel):
    """Single narration cue aligned to global frame coordinates [start_frame, end_frame)."""

    model_config = ConfigDict(extra="forbid")

    cue_id: str = Field(..., min_length=1, max_length=128)
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., gt=0)
    start_frame: int = Field(..., ge=0)
    end_frame: int = Field(..., gt=0)
    text: str = Field(..., min_length=1)
    is_estimated: bool = False

    @model_validator(mode="after")
    def validate_intervals(self) -> "VoiceoverCue":
        if self.start_ms >= self.end_ms:
            raise ValueError(f"Cue '{self.cue_id}' must satisfy 0 <= start_ms < end_ms")
        if self.start_frame >= self.end_frame:
            raise ValueError(f"Cue '{self.cue_id}' must satisfy 0 <= start_frame < end_frame")
        return self


class AudioTimelineRef(BaseModel):
    """Validated audio timeline bound to a director plan."""

    model_config = ConfigDict(extra="forbid")

    audio_path: str | None = None
    audio_sha256: str | None = None
    duration_ms: int = Field(..., gt=0)
    total_frames: int = Field(..., gt=0)
    cues: list[VoiceoverCue] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_cues(self) -> "AudioTimelineRef":
        seen_ids: set[str] = set()
        for cue in self.cues:
            if cue.cue_id in seen_ids:
                raise ValueError(f"Duplicate cue_id '{cue.cue_id}' in audio_timeline")
            seen_ids.add(cue.cue_id)
            if cue.end_ms > self.duration_ms:
                raise ValueError(
                    f"Cue '{cue.cue_id}' end_ms ({cue.end_ms}) exceeds audio duration_ms ({self.duration_ms})"
                )
            if cue.end_frame > self.total_frames:
                raise ValueError(
                    f"Cue '{cue.cue_id}' end_frame ({cue.end_frame}) exceeds total_frames ({self.total_frames})"
                )
        return self


class InventoryAsset(BaseModel):
    """Existing local or licensed media asset available to the director."""

    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(..., min_length=1, max_length=128)
    kind: Literal["image", "video", "audio", "document_scan", "diagram", "font"]
    rel_path: str = Field(..., min_length=1)
    description: str = ""
    license_scope: str = "internal_test"
    authenticity_label: Literal[
        "real_evidence",
        "licensed_real",
        "simulation",
        "analogy",
        "generated_atmosphere",
        "diagram",
        "unclassified",
    ] = "unclassified"
    sha256: str | None = None

    @model_validator(mode="after")
    def validate_relative_path(self) -> "InventoryAsset":
        if self.rel_path.startswith("/") or (len(self.rel_path) >= 2 and self.rel_path[1] == ":"):
            raise ValueError(f"Asset '{self.asset_id}' must use a relative path, got '{self.rel_path}'")
        return self


class BudgetSpec(BaseModel):
    """Generation budget constraints for a director project."""

    model_config = ConfigDict(extra="forbid")

    generation_budget_usd: float = Field(default=0.0, ge=0.0)
    allow_diffusion: bool = False
    estimated_spend_usd: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def validate_budget(self) -> "BudgetSpec":
        if self.estimated_spend_usd > self.generation_budget_usd + 1e-9:
            raise ValueError(
                f"estimated_spend_usd ({self.estimated_spend_usd}) exceeds "
                f"generation_budget_usd ({self.generation_budget_usd})"
            )
        return self


class DirectorBriefInput(BaseModel):
    """Normalized input package loaded from a project brief and optional subtitles/audio."""

    model_config = ConfigDict(extra="forbid")

    project_slug: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    title: str = Field(..., min_length=1, max_length=200)
    brief: str = Field(..., min_length=1)
    audience: str = Field(default="", max_length=500)
    script: str = Field(..., min_length=1)
    style_version: str = Field(default="cinematic_science/v1", min_length=1)
    fps: int = Field(default=30, ge=12, le=60)
    budget: BudgetSpec = Field(default_factory=BudgetSpec)
    audio_timeline: AudioTimelineRef | None = None
    estimated_duration_ms: int | None = Field(default=None, gt=0)
    available_assets: list[InventoryAsset] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_assets(self) -> "DirectorBriefInput":
        seen: set[str] = set()
        for asset in self.available_assets:
            if asset.asset_id in seen:
                raise ValueError(f"Duplicate asset_id '{asset.asset_id}' in available_assets")
            seen.add(asset.asset_id)
        return self

    @property
    def has_locked_audio(self) -> bool:
        return self.audio_timeline is not None

    def compute_input_hash(self) -> str:
        """Compute a deterministic SHA-256 hash of the normalized input payload."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ReviewFinding(BaseModel):
    """Structured review issue or warning attached to a shot or plan."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(..., min_length=1, max_length=128)
    severity: Literal["error", "warning", "pending_human"]
    owner_module: Literal[
        "narrative",
        "art_direction",
        "concepts",
        "shots",
        "continuity",
        "sound",
        "routing",
        "review",
    ]
    message: str = Field(..., min_length=1)
    start_frame: int = Field(..., ge=0)
    end_frame: int = Field(..., gt=0)
    reverify_condition: str = ""

    @model_validator(mode="after")
    def validate_range(self) -> "ReviewFinding":
        if self.start_frame >= self.end_frame:
            raise ValueError(f"ReviewFinding '{self.finding_id}' must satisfy start_frame < end_frame")
        return self


class Beat(BaseModel):
    """Sub-shot visual or conceptual state change within [shot.start_frame, shot.end_frame)."""

    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(..., min_length=1, max_length=128)
    start_frame: int = Field(..., ge=0)
    end_frame: int = Field(..., gt=0)
    action: str = Field(..., min_length=1)
    focus_target: str = ""
    state_change: str = ""

    @model_validator(mode="after")
    def validate_interval(self) -> "Beat":
        if self.start_frame >= self.end_frame:
            raise ValueError(f"Beat '{self.beat_id}' must satisfy 0 <= start_frame < end_frame")
        return self

    @property
    def duration_frames(self) -> int:
        return self.end_frame - self.start_frame


class Shot(BaseModel):
    """Main visual track unit covering [start_frame, end_frame)."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str = Field(..., min_length=1, max_length=128)
    start_frame: int = Field(..., ge=0)
    end_frame: int = Field(..., gt=0)
    cue_ids: list[str] = Field(default_factory=list)
    asset_id: str | None = None
    task_id: str | None = None
    continuity_group: str | None = None
    review_status: Literal["pending", "approved", "needs_revision", "blocked"] = "pending"
    review_findings: list[ReviewFinding] = Field(default_factory=list)
    visual_source: Literal[
        "existing_asset",
        "licensed_footage",
        "primary_evidence",
        "diffusion_video",
        "diagram",
        "3d",
        "typography",
        "tbd",
    ] = "tbd"
    authenticity_label: Literal[
        "real_evidence",
        "licensed_real",
        "simulation",
        "analogy",
        "generated_atmosphere",
        "diagram",
        "unclassified",
    ] = "unclassified"
    subject: str = ""
    shot_scale: str = "medium"
    camera_angle: str = "eye_level"
    light_direction: str = "natural_side"
    cut_motivation: str = ""
    narration_delta: str = ""
    visual_delta: str = ""
    locked: bool = False
    lock_reason: str | None = None
    beats: list[Beat] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_shot(self) -> "Shot":
        if self.start_frame >= self.end_frame:
            raise ValueError(f"Shot '{self.shot_id}' must satisfy 0 <= start_frame < end_frame")
        if len(set(self.cue_ids)) != len(self.cue_ids):
            raise ValueError(f"Shot '{self.shot_id}' contains duplicate cue_ids")

        # Validate beats stay inside [start_frame, end_frame) and do not overlap.
        sorted_beats = sorted(self.beats, key=lambda b: (b.start_frame, b.end_frame))
        prev_end: int | None = None
        for beat in sorted_beats:
            if beat.start_frame < self.start_frame or beat.end_frame > self.end_frame:
                raise ValueError(
                    f"Beat '{beat.beat_id}' [{beat.start_frame}, {beat.end_frame}) "
                    f"exceeds shot '{self.shot_id}' bounds [{self.start_frame}, {self.end_frame})"
                )
            if prev_end is not None and beat.start_frame < prev_end:
                raise ValueError(
                    f"Beat '{beat.beat_id}' overlaps previous beat in shot '{self.shot_id}'"
                )
            prev_end = beat.end_frame
        return self

    @property
    def duration_frames(self) -> int:
        return self.end_frame - self.start_frame


class Sequence(BaseModel):
    """Cognitive narrative unit containing one or more contiguous shots."""

    model_config = ConfigDict(extra="forbid")

    sequence_id: str = Field(..., min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=200)
    start_frame: int = Field(..., ge=0)
    end_frame: int = Field(..., gt=0)
    cognitive_role: Literal[
        "setup",
        "question",
        "evidence",
        "deduction",
        "reveal",
        "pause",
        "transition",
    ] = "setup"
    known_info: str = ""
    new_discovery: str = ""
    claim_to_prove: str = ""
    emotion_curve: str = ""
    locked: bool = False
    shots: list[Shot] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_sequence(self) -> "Sequence":
        if self.start_frame >= self.end_frame:
            raise ValueError(f"Sequence '{self.sequence_id}' must satisfy 0 <= start_frame < end_frame")

        ordered_shots = sorted(self.shots, key=lambda s: (s.start_frame, s.end_frame))
        if ordered_shots[0].start_frame != self.start_frame:
            raise ValueError(
                f"Sequence '{self.sequence_id}' has gap/offset at start: "
                f"sequence starts at {self.start_frame}, first shot starts at {ordered_shots[0].start_frame}"
            )
        prev_end = self.start_frame
        for shot in ordered_shots:
            if shot.start_frame < prev_end:
                raise ValueError(
                    f"Shot '{shot.shot_id}' overlaps previous shot in sequence '{self.sequence_id}' "
                    f"(start_frame={shot.start_frame} < prev_end={prev_end})"
                )
            if shot.start_frame > prev_end:
                raise ValueError(
                    f"Timeline gap before shot '{shot.shot_id}' in sequence '{self.sequence_id}' "
                    f"(prev_end={prev_end}, start_frame={shot.start_frame})"
                )
            prev_end = shot.end_frame
        if prev_end != self.end_frame:
            raise ValueError(
                f"Sequence '{self.sequence_id}' ends at {self.end_frame}, "
                f"but last shot ends at {prev_end}"
            )
        return self


class OverlayEvent(BaseModel):
    """Optional graphic/subtitle/annotation overlay; may overlap other overlays and span shots."""

    model_config = ConfigDict(extra="forbid")

    overlay_id: str = Field(..., min_length=1, max_length=128)
    kind: Literal["annotation", "label", "citation", "subtitle_emphasis", "callout"]
    start_frame: int = Field(..., ge=0)
    end_frame: int = Field(..., gt=0)
    layer: int = Field(default=1, ge=1, le=20)
    content: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_interval(self) -> "OverlayEvent":
        if self.start_frame >= self.end_frame:
            raise ValueError(f"OverlayEvent '{self.overlay_id}' must satisfy start_frame < end_frame")
        return self


class SoundEvent(BaseModel):
    """Sound design event sharing global frame coordinates; may overlap other sound events."""

    model_config = ConfigDict(extra="forbid")

    sound_id: str = Field(..., min_length=1, max_length=128)
    kind: Literal["ambience", "foley", "music", "silence_hold", "sfx_sync"]
    start_frame: int = Field(..., ge=0)
    end_frame: int = Field(..., gt=0)
    description: str = Field(..., min_length=1)
    gain_db: float = Field(default=0.0, ge=-60.0, le=12.0)

    @model_validator(mode="after")
    def validate_interval(self) -> "SoundEvent":
        if self.start_frame >= self.end_frame:
            raise ValueError(f"SoundEvent '{self.sound_id}' must satisfy start_frame < end_frame")
        return self


class DirectorPlan(BaseModel):
    """Top-level visual director plan: DirectorPlan -> Sequence -> Shot -> Beat."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    plan_id: str = Field(..., min_length=1, max_length=128)
    project_slug: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    input_hash: str = Field(..., min_length=8, max_length=128)
    style_version: str = Field(..., min_length=1, max_length=128)
    fps: int = Field(default=30, ge=12, le=60)
    revision: int = Field(default=1, ge=1)
    timing_mode: Literal["estimated", "audio_locked"] = "estimated"
    total_frames: int = Field(..., gt=0)
    audio_timeline: AudioTimelineRef | None = None
    budget: BudgetSpec = Field(default_factory=BudgetSpec)
    sequences: list[Sequence] = Field(..., min_length=1)
    overlays: list[OverlayEvent] = Field(default_factory=list)
    sound_events: list[SoundEvent] = Field(default_factory=list)
    review_findings: list[ReviewFinding] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_plan(self) -> "DirectorPlan":
        # 1. Audio lock consistency
        if self.timing_mode == "audio_locked":
            if self.audio_timeline is None:
                raise ValueError("timing_mode='audio_locked' requires audio_timeline")
            if self.total_frames != self.audio_timeline.total_frames:
                raise ValueError(
                    f"total_frames ({self.total_frames}) must match "
                    f"audio_timeline.total_frames ({self.audio_timeline.total_frames})"
                )
        elif self.audio_timeline is not None and self.total_frames < self.audio_timeline.total_frames:
            raise ValueError(
                f"total_frames ({self.total_frames}) cannot be shorter than "
                f"audio_timeline.total_frames ({self.audio_timeline.total_frames})"
            )

        # 2. Unique IDs across all layers
        seq_ids: set[str] = set()
        shot_ids: set[str] = set()
        beat_ids: set[str] = set()
        overlay_ids: set[str] = set()
        sound_ids: set[str] = set()

        for seq in self.sequences:
            if seq.sequence_id in seq_ids:
                raise ValueError(f"Duplicate sequence_id '{seq.sequence_id}'")
            seq_ids.add(seq.sequence_id)
            for shot in seq.shots:
                if shot.shot_id in shot_ids:
                    raise ValueError(f"Duplicate shot_id '{shot.shot_id}'")
                shot_ids.add(shot.shot_id)
                for beat in shot.beats:
                    if beat.beat_id in beat_ids:
                        raise ValueError(f"Duplicate beat_id '{beat.beat_id}'")
                    beat_ids.add(beat.beat_id)

        for overlay in self.overlays:
            if overlay.overlay_id in overlay_ids:
                raise ValueError(f"Duplicate overlay_id '{overlay.overlay_id}'")
            overlay_ids.add(overlay.overlay_id)
            if overlay.end_frame > self.total_frames:
                raise ValueError(
                    f"OverlayEvent '{overlay.overlay_id}' end_frame ({overlay.end_frame}) "
                    f"exceeds total_frames ({self.total_frames})"
                )

        for sound in self.sound_events:
            if sound.sound_id in sound_ids:
                raise ValueError(f"Duplicate sound_id '{sound.sound_id}'")
            sound_ids.add(sound.sound_id)
            if sound.end_frame > self.total_frames:
                raise ValueError(
                    f"SoundEvent '{sound.sound_id}' end_frame ({sound.end_frame}) "
                    f"exceeds total_frames ({self.total_frames})"
                )

        # 3. Main visual track must contiguously cover [0, total_frames) without gaps or overlaps
        ordered_seqs = sorted(self.sequences, key=lambda s: (s.start_frame, s.end_frame))
        if ordered_seqs[0].start_frame != 0:
            raise ValueError(
                f"Main visual track must start at frame 0, got {ordered_seqs[0].start_frame}"
            )
        prev_end = 0
        for seq in ordered_seqs:
            if seq.start_frame < prev_end:
                raise ValueError(
                    f"Sequence '{seq.sequence_id}' overlaps previous sequence "
                    f"(start_frame={seq.start_frame} < prev_end={prev_end})"
                )
            if seq.start_frame > prev_end:
                raise ValueError(
                    f"Timeline gap before sequence '{seq.sequence_id}' "
                    f"(prev_end={prev_end}, start_frame={seq.start_frame})"
                )
            prev_end = seq.end_frame

        if prev_end != self.total_frames:
            raise ValueError(
                f"Main visual track ends at frame {prev_end}, expected total_frames={self.total_frames}"
            )

        # 4. Validate shot cue references against audio_timeline (cuts may cross cues)
        cue_map: dict[str, VoiceoverCue] = {}
        if self.audio_timeline is not None:
            cue_map = {cue.cue_id: cue for cue in self.audio_timeline.cues}
            for cue in self.audio_timeline.cues:
                if cue.end_frame > self.total_frames:
                    raise ValueError(
                        f"Cue '{cue.cue_id}' end_frame ({cue.end_frame}) exceeds total_frames ({self.total_frames})"
                    )

        for seq in ordered_seqs:
            for shot in seq.shots:
                for cue_id in shot.cue_ids:
                    if self.audio_timeline is None:
                        continue
                    if cue_id not in cue_map:
                        raise ValueError(
                            f"Shot '{shot.shot_id}' references unknown cue_id '{cue_id}'"
                        )
                    cue = cue_map[cue_id]
                    if cue.end_frame <= shot.start_frame or cue.start_frame >= shot.end_frame:
                        raise ValueError(
                            f"Shot '{shot.shot_id}' [{shot.start_frame}, {shot.end_frame}) "
                            f"does not intersect referenced cue '{cue_id}' [{cue.start_frame}, {cue.end_frame})"
                        )

        return self

    def iter_shots(self) -> list[Shot]:
        """Return all shots ordered by start_frame."""
        shots: list[Shot] = []
        for seq in sorted(self.sequences, key=lambda s: s.start_frame):
            shots.extend(sorted(seq.shots, key=lambda sh: sh.start_frame))
        return shots


class RetimeConflict(BaseModel):
    """Conflict detected when retiming affects a manually locked shot."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    lock_reason: str | None = None
    old_start_frame: int = Field(..., ge=0)
    old_end_frame: int = Field(..., gt=0)
    proposed_start_frame: int = Field(..., ge=0)
    proposed_end_frame: int = Field(..., gt=0)


class RetimeResult(BaseModel):
    """Output of a partial retime operation after audio/subtitle updates."""

    model_config = ConfigDict(extra="forbid")

    plan: DirectorPlan
    reused_shot_ids: list[str] = Field(default_factory=list)
    updated_shot_ids: list[str] = Field(default_factory=list)
    preserved_locked_shot_ids: list[str] = Field(default_factory=list)
    conflicts: list[RetimeConflict] = Field(default_factory=list)
