"""Job and output state machine definitions and aggregation rules."""

from __future__ import annotations

from typing import Any

from libs.core import cache_key

JOB_TERMINAL_STATES = {"succeeded", "partial_success", "failed", "canceled"}
OUTPUT_TERMINAL_STATES = {"succeeded", "failed", "canceled"}

VALID_JOB_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"validating", "planning", "rendering_preview", "rendering_final", "canceled"},
    "validating": {"planning", "waiting_for_input", "failed", "canceled"},
    "planning": {"awaiting_approval", "rendering_preview", "waiting_for_input", "failed", "canceled"},
    "waiting_for_input": {"queued", "canceled"},
    "awaiting_approval": {"queued", "waiting_for_input", "canceled"},
    "rendering_preview": {"awaiting_approval", "rendering_final", "verifying", "failed", "partial_success", "canceled", "queued"},
    "rendering_final": {"verifying", "succeeded", "partial_success", "failed", "canceled", "queued"},
    "verifying": {"awaiting_approval", "succeeded", "partial_success", "failed", "canceled"},
    "succeeded": {"queued"},  # e.g. new revision
    "partial_success": {"queued"},  # retry or revision
    "failed": {"queued"},  # retry or revision
    "canceled": {"queued"},  # retry
}


def can_transition(current: str, target: str) -> bool:
    if current == target:
        return True
    return target in VALID_JOB_TRANSITIONS.get(current, set())


def compute_output_fingerprint(output_plan_dict: dict[str, Any], asset_versions: dict[str, str]) -> str:
    """Deterministic fingerprint of an output's plan + referenced asset hashes for partial invalidation."""
    return cache_key(
        "output_plan_v1",
        {
            "plan": output_plan_dict,
            "asset_versions": asset_versions,
        },
    )


def aggregate_job_status(output_statuses: list[str], *, cancel_requested: bool = False) -> str:
    """Compute top-level job status from per-output statuses per specification."""
    if not output_statuses:
        return "canceled" if cancel_requested else "failed"
    if cancel_requested and all(s in OUTPUT_TERMINAL_STATES for s in output_statuses):
        if any(s == "canceled" for s in output_statuses):
            return "canceled"

    if all(s == "succeeded" for s in output_statuses):
        return "succeeded"
    if all(s == "canceled" for s in output_statuses):
        return "canceled"
    if all(s in {"failed", "canceled"} for s in output_statuses):
        return "failed"
    if all(s in OUTPUT_TERMINAL_STATES for s in output_statuses):
        # Mix of succeeded and failed/canceled -> partial_success
        if any(s == "succeeded" for s in output_statuses):
            return "partial_success"
        return "failed"
    if any(s == "awaiting_approval" for s in output_statuses):
        return "awaiting_approval"
    if any(s == "rendering_final" for s in output_statuses):
        return "rendering_final"
    if any(s == "rendering_preview" for s in output_statuses):
        return "rendering_preview"
    if any(s == "verifying" for s in output_statuses):
        return "verifying"
    return "queued"


def compute_next_actions(status: str, current_stage: str | None) -> list[str]:
    if status == "waiting_for_input":
        return ["submit_revision", "cancel"]
    if status == "awaiting_approval":
        return [f"approve_{current_stage or 'preview'}", "submit_revision", "cancel"]
    if status == "succeeded":
        return ["download_manifest", "submit_revision"]
    if status == "partial_success":
        return ["download_manifest", "retry", "submit_revision"]
    if status == "failed":
        return ["retry", "submit_revision"]
    if status == "canceled":
        return ["retry"]
    return ["poll_or_stream_events", "cancel"]
