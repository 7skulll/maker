"""M0 tests for Maker Visual Director System contracts, input adapter, and partial retime."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from maker.contracts.director import (
    AudioTimelineRef,
    Beat,
    BudgetSpec,
    DirectorPlan,
    InventoryAsset,
    Sequence,
    Shot,
    VoiceoverCue,
    ms_to_frames,
)
from maker.director.io import load_director_input, parse_srt_cues, retime_director_plan

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "director"
LUNAR_DIR = FIXTURES_DIR / "lunar_phases"
LETTER_DIR = FIXTURES_DIR / "old_letter"


def _load_valid_plan_dict() -> dict:
    return json.loads((LUNAR_DIR / "valid_plan.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. Input adapter & two independent fixtures
# ---------------------------------------------------------------------------


def test_load_lunar_phases_audio_locked_fixture() -> None:
    brief_input = load_director_input(LUNAR_DIR / "brief.json")

    assert brief_input.project_slug == "lunar_phases_demo"
    assert brief_input.style_version == "cinematic_science/v1"
    assert brief_input.fps == 30
    assert brief_input.budget.generation_budget_usd == 0.0
    assert brief_input.budget.allow_diffusion is False
    assert brief_input.has_locked_audio is True
    assert brief_input.audio_timeline is not None
    assert brief_input.audio_timeline.total_frames == 450
    assert len(brief_input.audio_timeline.cues) == 4
    assert brief_input.audio_timeline.cues[0].cue_id == "cue_001"
    assert brief_input.audio_timeline.cues[0].start_frame == 0
    assert brief_input.audio_timeline.cues[0].end_frame == 120
    assert brief_input.audio_timeline.cues[0].is_estimated is False
    # Deterministic input hash
    assert brief_input.compute_input_hash() == brief_input.compute_input_hash()
    assert len(brief_input.compute_input_hash()) == 64


def test_load_old_letter_audio_less_draft_fixture() -> None:
    brief_input = load_director_input(LETTER_DIR / "brief.json")

    assert brief_input.project_slug == "old_letter_demo"
    assert brief_input.has_locked_audio is False
    assert brief_input.audio_timeline is None
    assert brief_input.estimated_duration_ms == 14500
    assert brief_input.budget.generation_budget_usd == 6.0
    assert brief_input.budget.allow_diffusion is True
    assert len(brief_input.available_assets) == 2
    assert len(brief_input.evidence_gaps) == 2


def test_load_audio_less_brief_without_subtitles_estimates_duration(tmp_path: Path) -> None:
    brief_file = tmp_path / "brief.json"
    brief_file.write_text(
        json.dumps(
            {
                "project_slug": "no_sub_draft",
                "title": "无字幕无音频草案",
                "brief": "测试纯口播文本估时",
                "script": "这是一段用于测试无音频无字幕模式下的口播文案，系统应给出合理的估时。",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    loaded = load_director_input(brief_file)
    assert loaded.audio_timeline is None
    assert loaded.estimated_duration_ms is not None
    assert loaded.estimated_duration_ms >= 3000


# ---------------------------------------------------------------------------
# 2. Valid plan, audio-less draft plan, mid-cue cuts, and overlapping tracks
# ---------------------------------------------------------------------------


def test_valid_plan_fixture_loads_and_supports_mid_cue_cut_and_overlaps() -> None:
    plan = DirectorPlan.model_validate(_load_valid_plan_dict())

    assert plan.schema_version == 1
    assert plan.timing_mode == "audio_locked"
    assert plan.total_frames == 450
    shots = plan.iter_shots()
    assert [s.shot_id for s in shots] == ["shot_001", "shot_002", "shot_003", "shot_004"]
    # cue_002 [120, 225) is intentionally split across shot_002 [120, 180) and shot_003 [180, 330)
    assert "cue_002" in shots[1].cue_ids
    assert "cue_002" in shots[2].cue_ids
    # Overlays and sound events overlap each other cleanly
    assert plan.overlays[0].end_frame > plan.overlays[1].start_frame
    assert plan.sound_events[0].end_frame > plan.sound_events[1].start_frame


def test_audio_less_estimated_draft_plan_is_valid() -> None:
    draft = DirectorPlan(
        plan_id="plan_old_letter_draft",
        project_slug="old_letter_demo",
        input_hash="old_letter_hash_001",
        style_version="cinematic_science/v1",
        fps=30,
        revision=1,
        timing_mode="estimated",
        total_frames=435,
        audio_timeline=None,
        budget=BudgetSpec(generation_budget_usd=6.0, allow_diffusion=True),
        sequences=[
            Sequence(
                sequence_id="seq_01",
                title="信封扫描开场",
                start_frame=0,
                end_frame=435,
                cognitive_role="evidence",
                shots=[
                    Shot(
                        shot_id="shot_01",
                        start_frame=0,
                        end_frame=435,
                        visual_source="primary_evidence",
                        authenticity_label="real_evidence",
                        asset_id="scan_envelope_front",
                        beats=[
                            Beat(
                                beat_id="beat_01",
                                start_frame=0,
                                end_frame=200,
                                action="缓慢推近1948年邮戳细节",
                            )
                        ],
                    )
                ],
            )
        ],
    )
    assert draft.timing_mode == "estimated"
    assert draft.audio_timeline is None


def test_audio_locked_without_audio_timeline_rejected() -> None:
    raw = _load_valid_plan_dict()
    raw["audio_timeline"] = None
    with pytest.raises(ValidationError, match="requires audio_timeline"):
        DirectorPlan.model_validate(raw)


# ---------------------------------------------------------------------------
# 3. Subtitle out-of-bounds & cue reference errors
# ---------------------------------------------------------------------------


def test_subtitle_cue_exceeding_audio_duration_rejected() -> None:
    with pytest.raises(ValidationError, match="exceeds audio duration_ms"):
        AudioTimelineRef(
            duration_ms=5000,
            total_frames=150,
            cues=[
                VoiceoverCue(
                    cue_id="cue_oob",
                    start_ms=4000,
                    end_ms=5500,
                    start_frame=120,
                    end_frame=150,
                    text="越界字幕",
                )
            ],
        )


def test_subtitle_cue_exceeding_total_frames_rejected() -> None:
    with pytest.raises(ValidationError, match="exceeds total_frames"):
        AudioTimelineRef(
            duration_ms=5000,
            total_frames=150,
            cues=[
                VoiceoverCue(
                    cue_id="cue_frame_oob",
                    start_ms=4000,
                    end_ms=5000,
                    start_frame=120,
                    end_frame=155,
                    text="帧越界字幕",
                )
            ],
        )


def test_shot_referencing_unknown_or_non_intersecting_cue_rejected() -> None:
    raw_unknown = _load_valid_plan_dict()
    raw_unknown["sequences"][0]["shots"][0]["cue_ids"] = ["cue_999"]
    with pytest.raises(ValidationError, match="unknown cue_id"):
        DirectorPlan.model_validate(raw_unknown)

    raw_disjoint = _load_valid_plan_dict()
    # shot_001 is [0, 120), cue_004 is [330, 450)
    raw_disjoint["sequences"][0]["shots"][0]["cue_ids"] = ["cue_004"]
    with pytest.raises(ValidationError, match="does not intersect"):
        DirectorPlan.model_validate(raw_disjoint)


# ---------------------------------------------------------------------------
# 4. Duplicate IDs across layers
# ---------------------------------------------------------------------------


def test_duplicate_ids_rejected() -> None:
    # Duplicate sequence_id
    raw_seq = _load_valid_plan_dict()
    raw_seq["sequences"][1]["sequence_id"] = raw_seq["sequences"][0]["sequence_id"]
    with pytest.raises(ValidationError, match="Duplicate sequence_id"):
        DirectorPlan.model_validate(raw_seq)

    # Duplicate shot_id
    raw_shot = _load_valid_plan_dict()
    raw_shot["sequences"][1]["shots"][0]["shot_id"] = "shot_001"
    with pytest.raises(ValidationError, match="Duplicate shot_id"):
        DirectorPlan.model_validate(raw_shot)

    # Duplicate beat_id
    raw_beat = _load_valid_plan_dict()
    raw_beat["sequences"][1]["shots"][0]["beats"][0]["beat_id"] = "beat_001_a"
    with pytest.raises(ValidationError, match="Duplicate beat_id"):
        DirectorPlan.model_validate(raw_beat)

    # Duplicate cue_id
    raw_cue = _load_valid_plan_dict()
    raw_cue["audio_timeline"]["cues"][1]["cue_id"] = "cue_001"
    with pytest.raises(ValidationError, match="Duplicate cue_id"):
        DirectorPlan.model_validate(raw_cue)

    # Duplicate overlay_id
    raw_ov = _load_valid_plan_dict()
    raw_ov["overlays"][1]["overlay_id"] = raw_ov["overlays"][0]["overlay_id"]
    with pytest.raises(ValidationError, match="Duplicate overlay_id"):
        DirectorPlan.model_validate(raw_ov)

    # Duplicate sound_id
    raw_snd = _load_valid_plan_dict()
    raw_snd["sound_events"][1]["sound_id"] = raw_snd["sound_events"][0]["sound_id"]
    with pytest.raises(ValidationError, match="Duplicate sound_id"):
        DirectorPlan.model_validate(raw_snd)


# ---------------------------------------------------------------------------
# 5. Timeline gaps & overlaps
# ---------------------------------------------------------------------------


def test_timeline_gaps_rejected() -> None:
    # Gap inside a sequence between shot_002 [120, 175) and shot_003 [180, 330)
    raw_shot_gap = _load_valid_plan_dict()
    raw_shot_gap["sequences"][1]["shots"][0]["end_frame"] = 175
    raw_shot_gap["sequences"][1]["shots"][0]["beats"][0]["end_frame"] = 175
    with pytest.raises(ValidationError, match="Timeline gap before shot"):
        DirectorPlan.model_validate(raw_shot_gap)

    # Gap between sequences: seq_01 ends at 115, seq_02 starts at 120
    raw_seq_gap = _load_valid_plan_dict()
    raw_seq_gap["sequences"][0]["end_frame"] = 115
    raw_seq_gap["sequences"][0]["shots"][0]["end_frame"] = 115
    raw_seq_gap["sequences"][0]["shots"][0]["beats"][1]["end_frame"] = 115
    with pytest.raises(ValidationError, match="Timeline gap before sequence"):
        DirectorPlan.model_validate(raw_seq_gap)

    # Main visual track doesn't start at frame 0
    raw_start_gap = _load_valid_plan_dict()
    raw_start_gap["sequences"][0]["start_frame"] = 5
    raw_start_gap["sequences"][0]["shots"][0]["start_frame"] = 5
    raw_start_gap["sequences"][0]["shots"][0]["beats"][0]["start_frame"] = 5
    with pytest.raises(ValidationError, match="must start at frame 0"):
        DirectorPlan.model_validate(raw_start_gap)


def test_timeline_overlaps_rejected() -> None:
    # Overlapping shots inside a sequence
    raw_shot_ov = _load_valid_plan_dict()
    raw_shot_ov["sequences"][1]["shots"][0]["end_frame"] = 190
    with pytest.raises(ValidationError, match="overlaps previous shot"):
        DirectorPlan.model_validate(raw_shot_ov)

    # Overlapping sequences
    raw_seq_ov = _load_valid_plan_dict()
    raw_seq_ov["sequences"][1]["start_frame"] = 110
    raw_seq_ov["sequences"][1]["shots"][0]["start_frame"] = 110
    with pytest.raises(ValidationError, match="overlaps previous sequence"):
        DirectorPlan.model_validate(raw_seq_ov)

    # Overlapping beats inside a shot
    raw_beat_ov = _load_valid_plan_dict()
    raw_beat_ov["sequences"][0]["shots"][0]["beats"][1]["start_frame"] = 60
    with pytest.raises(ValidationError, match="overlaps previous beat"):
        DirectorPlan.model_validate(raw_beat_ov)

    # Beat exceeding shot bounds
    raw_beat_oob = _load_valid_plan_dict()
    raw_beat_oob["sequences"][0]["shots"][0]["beats"][1]["end_frame"] = 130
    with pytest.raises(ValidationError, match="exceeds shot"):
        DirectorPlan.model_validate(raw_beat_oob)


def test_domain_guards_forbid_extra_fields_abs_paths_and_budget_overspend() -> None:
    with pytest.raises(ValidationError):
        InventoryAsset(
            asset_id="abs_bad",
            kind="image",
            rel_path="/Users/macbook/secret.png",
        )

    with pytest.raises(ValidationError, match="exceeds generation_budget_usd"):
        BudgetSpec(generation_budget_usd=2.0, allow_diffusion=True, estimated_spend_usd=3.5)

    raw = _load_valid_plan_dict()
    raw["unknown_extra_field"] = 123
    with pytest.raises(ValidationError):
        DirectorPlan.model_validate(raw)


# ---------------------------------------------------------------------------
# 6. Partial retime: reuse unchanged shots, preserve manual locks, surface conflicts
# ---------------------------------------------------------------------------


def test_partial_retime_reuses_unchanged_shots_and_recalculates_affected_segment() -> None:
    plan = DirectorPlan.model_validate(_load_valid_plan_dict())
    # Re-record cue_001 from 4000ms (120f) -> 5000ms (150f); cue_002..cue_004 keep exact durations & text.
    new_audio = AudioTimelineRef(
        audio_path="audio/lunar_phases_vo_v2.m4a",
        audio_sha256="new_hash_v2",
        duration_ms=16000,
        total_frames=480,
        cues=[
            VoiceoverCue(
                cue_id="cue_001",
                start_ms=0,
                end_ms=5000,
                start_frame=0,
                end_frame=150,
                text="很多人以为月牙是地球挡住了阳光，其实那是月食（重录加长停顿）。",
            ),
            VoiceoverCue(
                cue_id="cue_002",
                start_ms=5000,
                end_ms=8500,
                start_frame=150,
                end_frame=255,
                text="太阳永远照亮月球的一半。",
            ),
            VoiceoverCue(
                cue_id="cue_003",
                start_ms=8500,
                end_ms=12000,
                start_frame=255,
                end_frame=360,
                text="真正决定月相的，是你在地球上看它的角度。",
            ),
            VoiceoverCue(
                cue_id="cue_004",
                start_ms=12000,
                end_ms=16000,
                start_frame=360,
                end_frame=480,
                text="月球绕地球转一圈，我们看到的亮面比例就在新月、上弦月和满月之间连续变化。",
            ),
        ],
    )

    result = retime_director_plan(plan, new_audio, new_input_hash="hash_v2_retime")

    assert result.plan.revision == 2
    assert result.plan.total_frames == 480
    assert result.updated_shot_ids == ["shot_001"]
    assert "shot_003" in result.reused_shot_ids
    assert "shot_004" in result.reused_shot_ids
    assert result.preserved_locked_shot_ids == ["shot_002"]
    assert result.conflicts == []

    shots = {s.shot_id: s for s in result.plan.iter_shots()}
    assert (shots["shot_001"].start_frame, shots["shot_001"].end_frame) == (0, 150)
    assert (shots["shot_002"].start_frame, shots["shot_002"].end_frame) == (150, 210)
    assert shots["shot_002"].asset_id == "asset_moon_diagram_svg"
    assert (shots["shot_003"].start_frame, shots["shot_003"].end_frame) == (210, 360)
    assert (shots["shot_004"].start_frame, shots["shot_004"].end_frame) == (360, 480)


def test_partial_retime_preserves_locked_shot_and_reports_conflict_when_locked_cue_changes() -> None:
    plan = DirectorPlan.model_validate(_load_valid_plan_dict())
    # shot_002 is locked=True and references cue_002. Now change cue_002 duration & text!
    new_audio = AudioTimelineRef(
        audio_path="audio/lunar_phases_vo_v3.m4a",
        audio_sha256="new_hash_v3",
        duration_ms=16500,
        total_frames=495,
        cues=[
            VoiceoverCue(
                cue_id="cue_001",
                start_ms=0,
                end_ms=4000,
                start_frame=0,
                end_frame=120,
                text="很多人以为月牙是地球挡住了阳光，其实那是月食。",
            ),
            VoiceoverCue(
                cue_id="cue_002",
                start_ms=4000,
                end_ms=9000,
                start_frame=120,
                end_frame=270,
                text="太阳永远只照亮朝向它的那一半月球表面。",
            ),
            VoiceoverCue(
                cue_id="cue_003",
                start_ms=9000,
                end_ms=12500,
                start_frame=270,
                end_frame=375,
                text="真正决定月相的，是你在地球上看它的角度。",
            ),
            VoiceoverCue(
                cue_id="cue_004",
                start_ms=12500,
                end_ms=16500,
                start_frame=375,
                end_frame=495,
                text="月球绕地球转一圈，我们看到的亮面比例就在新月、上弦月和满月之间连续变化。",
            ),
        ],
    )

    result = retime_director_plan(plan, new_audio)

    assert result.plan.revision == 2
    assert result.plan.total_frames == 495
    assert "shot_002" in result.preserved_locked_shot_ids
    assert len(result.conflicts) == 1
    conflict = result.conflicts[0]
    assert conflict.shot_id == "shot_002"
    assert conflict.lock_reason == "核心几何基准镜，人工锁定时长与构图"
    assert conflict.old_end_frame - conflict.old_start_frame == 60
    assert conflict.proposed_end_frame - conflict.proposed_start_frame > 60

    # Locked shot kept its 60-frame duration while plan remained contiguous and valid
    shots = {s.shot_id: s for s in result.plan.iter_shots()}
    assert shots["shot_002"].duration_frames == 60
    assert shots["shot_002"].locked is True


def test_parse_srt_cues_rejects_malformed_timing() -> None:
    with pytest.raises(ValueError, match="Invalid SRT timing line"):
        parse_srt_cues("1\nbad-timing-line\nhello", fps=30)

    assert ms_to_frames(1000, 30) == 30
    assert ms_to_frames(500, 30) == 15
