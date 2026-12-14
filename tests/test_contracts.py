"""Unit tests for contracts, time boundaries, asset refs, error mapping, and state transitions."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from maker.contracts.errors import ConflictError, ForbiddenError, NotFoundError
from maker.contracts.plans import SubtitleCuePlan, VideoClipPlan
from maker.contracts.requests import (
    AssetRef,
    Brief,
    CarouselOutputSpec,
    JobCreateRequest,
    ShortVideoOutputSpec,
)
from maker.jobs.state import aggregate_job_status, can_transition


def test_duplicate_output_id_rejected() -> None:
    with pytest.raises(ValidationError, match="Duplicate output_id"):
        JobCreateRequest(
            brief=Brief(goal="Test"),
            outputs=[
                ShortVideoOutputSpec(output_id="out1"),
                CarouselOutputSpec(output_id="out1"),
            ],
        )


def test_video_requires_even_pixels_and_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="even integers"):
        ShortVideoOutputSpec(output_id="v", width_px=1081, height_px=1920)

    with pytest.raises(ValidationError):
        ShortVideoOutputSpec(output_id="v", page_count=5)  # type: ignore[call-arg]


def test_half_open_time_intervals_enforced() -> None:
    with pytest.raises(ValidationError):
        AssetRef(asset_id="a1", role="video_source", trim_start_ms=1000, trim_end_ms=1000)

    with pytest.raises(ValidationError):
        SubtitleCuePlan(start_ms=2000, end_ms=1500, text="bad")

    with pytest.raises(ValidationError):
        VideoClipPlan(
            clip_id="c1",
            asset_id="a1",
            media_kind="video",
            source_start_ms=500,
            source_end_ms=500,
            output_start_ms=0,
            output_end_ms=1000,
        )


def test_error_mapping_status_codes() -> None:
    assert NotFoundError("nf", "missing").status_code == 404
    assert ConflictError("cf", "conflict").status_code == 409
    assert ForbiddenError("fb", "denied").status_code == 403


def test_state_transitions_and_aggregation() -> None:
    assert can_transition("queued", "validating")
    assert can_transition("rendering_preview", "awaiting_approval")
    assert not can_transition("queued", "succeeded")

    assert aggregate_job_status(["succeeded", "succeeded"]) == "succeeded"
    assert aggregate_job_status(["succeeded", "failed"]) == "partial_success"
    assert aggregate_job_status(["failed", "failed"]) == "failed"
    assert aggregate_job_status(["canceled", "canceled"], cancel_requested=True) == "canceled"
    assert aggregate_job_status(["awaiting_approval", "succeeded"]) == "awaiting_approval"
