"""Adapter for importing creative briefs from `draft` PlanResponse payloads."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from libs.core import clean_text

from maker.contracts.requests import (
    ApprovalPolicy,
    ArticleOutputSpec,
    AssetRef,
    Brief,
    CarouselOutputSpec,
    GenerationPolicy,
    JobCreateRequest,
    OutputSpec,
    ShortVideoOutputSpec,
    SourceBrief,
)


@dataclass
class DraftImportResult:
    ok: bool
    status: str  # "ok" | "need_input" | "rejected" | "error"
    request: JobCreateRequest | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)


def import_draft_plan_response(
    payload: dict[str, Any],
    *,
    project_id: str,
    assets: list[AssetRef] | None = None,
    outputs: list[OutputSpec] | None = None,
    approval: ApprovalPolicy | None = None,
    generation: GenerationPolicy | None = None,
) -> DraftImportResult:
    """
    Convert a `draft` PlanResponse JSON object into a Maker JobCreateRequest.

    Handles `status` values:
    - `ok` / `succeeded`: extracts hook, outline, carousel pages from `data.steps` and `artifact_refs`,
      preserving `trace_id` and `artifact_id` in `source_brief`.
    - `need_input`: returns structured missing-field diagnostics without creating a job.
    - `rejected`: returns rejection reason diagnostics.
    - `error`: returns upstream error diagnostics.
    """
    status = str(payload.get("status") or "error").lower()
    trace_id = str(payload.get("trace_id") or payload.get("meta", {}).get("trace_id") or "draft_trace_unknown")
    artifact_refs = payload.get("artifact_refs") or []
    first_artifact_id = (
        str(artifact_refs[0].get("artifact_id"))
        if artifact_refs and isinstance(artifact_refs[0], dict) and artifact_refs[0].get("artifact_id")
        else str(payload.get("artifact_id") or f"draft_art_{trace_id}")
    )
    version = str(payload.get("version") or payload.get("schema_version") or "1")

    if status == "need_input":
        return DraftImportResult(
            ok=False,
            status="need_input",
            diagnostics={
                "code": "draft_need_input",
                "trace_id": trace_id,
                "missing_fields": payload.get("missing_fields") or payload.get("data", {}).get("missing_fields") or [],
                "message": payload.get("message") or "Upstream draft response requires additional input.",
            },
        )

    if status == "rejected":
        return DraftImportResult(
            ok=False,
            status="rejected",
            diagnostics={
                "code": "draft_rejected",
                "trace_id": trace_id,
                "reason": payload.get("reason") or payload.get("message") or "Upstream draft request was rejected.",
                "details": payload.get("details") or {},
            },
        )

    if status not in {"ok", "succeeded", "success"}:
        return DraftImportResult(
            ok=False,
            status="error",
            diagnostics={
                "code": "draft_error",
                "trace_id": trace_id,
                "error": payload.get("error") or payload.get("message") or f"Unexpected draft status: {status}",
            },
        )

    data = payload.get("data") or {}
    steps = data.get("steps") or []
    if not isinstance(steps, list) or not steps:
        return DraftImportResult(
            ok=False,
            status="error",
            diagnostics={
                "code": "draft_missing_steps",
                "trace_id": trace_id,
                "message": "PlanResponse.data.steps must be a non-empty list.",
            },
        )

    hook: str | None = None
    title: str | None = None
    goal_parts: list[str] = []
    outline_lines: list[str] = []
    script_lines: list[str] = []
    card_prompts: list[dict[str, Any]] = []
    locked_copy: list[str] = list(data.get("locked_copy") or [])
    requirements: list[str] = list(data.get("requirements") or [])
    audience = clean_text(str(data.get("audience") or ""))
    language = str(data.get("language") or "zh-CN")

    for step in steps:
        if not isinstance(step, dict):
            continue
        kind = str(step.get("kind") or step.get("type") or step.get("name") or "").lower()
        content = step.get("content") or step.get("output") or step.get("data") or {}

        if kind in {"hook", "opening_hook", "intro"}:
            text_val = content.get("text") if isinstance(content, dict) else str(content)
            hook = clean_text(str(text_val))
            if hook:
                script_lines.append(hook)
        elif kind in {"title", "headline"}:
            text_val = content.get("text") if isinstance(content, dict) else str(content)
            title = clean_text(str(text_val))
        elif kind in {"outline", "article_outline"}:
            if isinstance(content, str):
                outline_lines.append(content)
            elif isinstance(content, dict):
                if content.get("markdown"):
                    outline_lines.append(str(content["markdown"]))
                for sec in content.get("sections", []):
                    if isinstance(sec, dict):
                        sec_title = clean_text(str(sec.get("heading") or sec.get("title") or ""))
                        if sec_title:
                            outline_lines.append(f"## {sec_title}")
                        for pt in sec.get("points", []):
                            outline_lines.append(f"- {clean_text(str(pt))}")
                    elif isinstance(sec, str):
                        outline_lines.append(f"## {clean_text(sec)}")
        elif kind in {"carousel", "carousel_pages", "slides", "cards"}:
            pages_raw = content.get("pages") if isinstance(content, dict) else content
            if isinstance(pages_raw, list):
                for p in pages_raw:
                    if isinstance(p, dict):
                        card_prompts.append(
                            {
                                "headline": clean_text(str(p.get("headline") or p.get("title") or "")),
                                "body": clean_text(str(p.get("body") or p.get("text") or p.get("content") or "")),
                            }
                        )
                    elif isinstance(p, str):
                        card_prompts.append({"headline": clean_text(p), "body": ""})
        elif kind in {"script", "narration", "voiceover_script"}:
            text_val = content.get("text") if isinstance(content, dict) else str(content)
            cleaned = clean_text(str(text_val))
            if cleaned:
                script_lines.append(cleaned)
        else:
            # Generic step fallback
            summary = content.get("summary") or content.get("text") if isinstance(content, dict) else str(content)
            if summary:
                goal_parts.append(clean_text(str(summary)))

    goal = clean_text(str(data.get("goal") or title or hook or (" ".join(goal_parts) or "Draft imported brief")))
    outline_str = "\n".join(outline_lines).strip() or None
    script_str = "\n".join(script_lines).strip() or None

    # Infer default outputs if caller did not explicitly override
    resolved_outputs: list[OutputSpec]
    if outputs is not None:
        resolved_outputs = outputs
    else:
        resolved_outputs = []
        if card_prompts:
            resolved_outputs.append(
                CarouselOutputSpec(output_id="cards", page_count=len(card_prompts))
            )
        if outline_str and not card_prompts:
            resolved_outputs.append(ArticleOutputSpec(output_id="article"))
        if script_str or hook or not resolved_outputs:
            resolved_outputs.append(ShortVideoOutputSpec(output_id="video"))

    brief = Brief(
        goal=goal,
        audience=audience,
        language=language,
        requirements=requirements,
        locked_copy=locked_copy,
        title=title or hook,
        hook=hook,
        script=script_str,
        outline=outline_str,
        card_prompts=card_prompts,
    )
    source_brief = SourceBrief(
        system="draft",
        trace_id=trace_id,
        artifact_id=first_artifact_id,
        version=version,
    )
    job_req = JobCreateRequest(
        schema_version=1,
        project_id=project_id,
        source_brief=source_brief,
        brief=brief,
        assets=assets or [],
        outputs=resolved_outputs,
        generation=generation or GenerationPolicy(),
        approval=approval or ApprovalPolicy(),
    )
    return DraftImportResult(
        ok=True,
        status="ok",
        request=job_req,
        diagnostics={
            "trace_id": trace_id,
            "artifact_id": first_artifact_id,
            "extracted_cards": len(card_prompts),
            "has_hook": bool(hook),
            "has_outline": bool(outline_str),
        },
    )
