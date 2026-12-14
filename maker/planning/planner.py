"""Deterministic production planner converting Brief + Assets into validated ProductionPlan."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from libs.content_kit import check_text_length, count_text
from libs.core import clean_text
from libs.document_kit import parse_markdown_outline
from libs.media_kit import (
    check_shot_variation,
    merge_subtitle_cues,
    schedule_subtitle_cues,
    score_slideshow_risk,
    validate_timeline_cuts,
)

from maker.contracts.plans import (
    ArticleOutputPlan,
    ArticleSectionPlan,
    AudioTrackPlan,
    CarouselOutputPlan,
    CarouselPagePlan,
    CropParams,
    ProductionPlan,
    SubtitleCuePlan,
    VideoClipPlan,
    VideoOutputPlan,
)
from maker.contracts.requests import (
    ArticleOutputSpec,
    AssetRef,
    CarouselOutputSpec,
    JobCreateRequest,
    ShortVideoOutputSpec,
)

ROLE_EXPECTED_KIND: dict[str, set[str]] = {
    "product_photo": {"image"},
    "image": {"image"},
    "cover_image": {"image"},
    "video_source": {"video"},
    "voiceover": {"audio"},
    "bgm": {"audio"},
    "font": {"font"},
    "subtitle": {"subtitle", "document"},
    "brief_doc": {"document", "other"},
}


@dataclass
class PlanBuildResult:
    ok: bool
    plan: ProductionPlan | None = None
    waiting_fields: list[dict[str, Any]] = field(default_factory=list)


class ProductionPlanner:
    """Validates assets/requirements and generates a structured, schema-validated ProductionPlan."""

    def build_plan(
        self,
        *,
        request: JobCreateRequest,
        resolved_assets: dict[str, dict[str, Any]],
        plan_revision: int,
        previous_plan: ProductionPlan | None = None,
        page_edits: dict[str, dict[str, Any]] | None = None,
        clip_edits: dict[str, dict[str, Any]] | None = None,
        effective_external_allowed: bool = False,
        profile_context: dict[str, Any] | None = None,
    ) -> PlanBuildResult:
        # Enrich empty audience from loaded creator profile if available
        if profile_context and not request.brief.audience.strip():
            aud_summary = str(profile_context.get("audience_summary") or "").strip()
            if aud_summary:
                request = request.model_copy(
                    update={"brief": request.brief.model_copy(update={"audience": aud_summary[:400]})}
                )
        waiting: list[dict[str, Any]] = []
        asset_versions: dict[str, str] = {}

        # 1. Validate referenced assets exist and match expected media kind
        for ref in request.assets:
            asset = resolved_assets.get(ref.asset_id)
            expected_kinds = sorted(ROLE_EXPECTED_KIND.get(ref.role, {"other"}))
            if asset is None:
                if ref.required:
                    waiting.append(
                        {
                            "code": "missing_asset",
                            "field": "assets",
                            "asset_id": ref.asset_id,
                            "role": ref.role,
                            "expected_media_kinds": expected_kinds,
                            "message": f"Required asset '{ref.asset_id}' (role={ref.role}) is not registered in this project.",
                            "suggested_actions": ["upload_asset", "replace_asset"],
                        }
                    )
                continue

            if asset["media_kind"] not in ROLE_EXPECTED_KIND.get(ref.role, {asset["media_kind"]}):
                waiting.append(
                    {
                        "code": "incompatible_asset_kind",
                        "field": "assets",
                        "asset_id": ref.asset_id,
                        "role": ref.role,
                        "actual_media_kind": asset["media_kind"],
                        "expected_media_kinds": expected_kinds,
                        "message": f"Asset '{ref.asset_id}' has media_kind='{asset['media_kind']}', expected {expected_kinds} for role '{ref.role}'.",
                        "suggested_actions": ["replace_asset"],
                    }
                )
                continue

            asset_versions[ref.asset_id] = asset["sha256"]

        # Ensure locked_asset_ids are present
        for locked_id in request.brief.locked_asset_ids:
            if locked_id not in resolved_assets:
                waiting.append(
                    {
                        "code": "missing_locked_asset",
                        "field": "brief.locked_asset_ids",
                        "asset_id": locked_id,
                        "message": f"Locked asset '{locked_id}' is missing.",
                        "suggested_actions": ["upload_asset", "replace_asset"],
                    }
                )

        if waiting:
            return PlanBuildResult(ok=False, waiting_fields=waiting)

        # Organize assets by role
        visual_refs = [r for r in request.assets if r.role in {"video_source", "product_photo", "image"}]
        image_refs = [r for r in request.assets if r.role in {"product_photo", "image", "cover_image"}]
        cover_refs = [r for r in request.assets if r.role == "cover_image"]
        voice_refs = [r for r in request.assets if r.role == "voiceover"]
        bgm_refs = [r for r in request.assets if r.role == "bgm"]
        font_refs = [r for r in request.assets if r.role == "font"]

        outputs_plan: dict[str, VideoOutputPlan | CarouselOutputPlan | ArticleOutputPlan] = {}
        validation_summary: dict[str, Any] = {}
        pending_confirmations: list[dict[str, Any]] = []

        for spec in request.outputs:
            if isinstance(spec, ShortVideoOutputSpec):
                v_plan, v_wait, v_val, v_conf = self._plan_short_video(
                    spec=spec,
                    request=request,
                    resolved_assets=resolved_assets,
                    visual_refs=visual_refs,
                    cover_refs=cover_refs,
                    voice_refs=voice_refs,
                    bgm_refs=bgm_refs,
                    clip_edits=clip_edits or {},
                    effective_external_allowed=effective_external_allowed,
                )
                if v_wait:
                    waiting.extend(v_wait)
                elif v_plan is not None:
                    outputs_plan[spec.output_id] = v_plan
                    validation_summary[spec.output_id] = v_val
                    pending_confirmations.extend(v_conf)

            elif isinstance(spec, CarouselOutputSpec):
                prev_carousel = (
                    previous_plan.outputs.get(spec.output_id)
                    if previous_plan and isinstance(previous_plan.outputs.get(spec.output_id), CarouselOutputPlan)
                    else None
                )
                c_plan, c_val, c_conf = self._plan_carousel(
                    spec=spec,
                    request=request,
                    image_refs=image_refs,
                    font_refs=font_refs,
                    previous=prev_carousel,
                    page_edits=page_edits or {},
                )
                outputs_plan[spec.output_id] = c_plan
                validation_summary[spec.output_id] = c_val
                pending_confirmations.extend(c_conf)

            elif isinstance(spec, ArticleOutputSpec):
                a_plan, a_val, a_conf = self._plan_article(
                    spec=spec,
                    request=request,
                    image_refs=image_refs,
                    font_refs=font_refs,
                )
                outputs_plan[spec.output_id] = a_plan
                validation_summary[spec.output_id] = a_val
                pending_confirmations.extend(a_conf)

        if waiting:
            return PlanBuildResult(ok=False, waiting_fields=waiting)

        if profile_context:
            validation_summary["profile_context"] = {
                "profile_name": profile_context.get("profile_name"),
                "layer": profile_context.get("layer"),
                "has_redlines": bool(profile_context.get("preferences_redlines")),
                "has_style": bool(profile_context.get("style_summary")),
            }

        plan = ProductionPlan(
            plan_revision=plan_revision,
            asset_versions=asset_versions,
            validation_summary=validation_summary,
            pending_confirmations=pending_confirmations,
            outputs=outputs_plan,
        )
        return PlanBuildResult(ok=True, plan=plan)

    def _plan_short_video(
        self,
        *,
        spec: ShortVideoOutputSpec,
        request: JobCreateRequest,
        resolved_assets: dict[str, dict[str, Any]],
        visual_refs: list[AssetRef],
        cover_refs: list[AssetRef],
        voice_refs: list[AssetRef],
        bgm_refs: list[AssetRef],
        clip_edits: dict[str, dict[str, Any]],
        effective_external_allowed: bool,
    ) -> tuple[VideoOutputPlan | None, list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
        waiting: list[dict[str, Any]] = []
        pending_conf: list[dict[str, Any]] = []

        if not visual_refs:
            waiting.append(
                {
                    "code": "missing_visual_assets",
                    "field": "assets",
                    "output_id": spec.output_id,
                    "expected_roles": ["video_source", "product_photo", "image"],
                    "message": f"Output '{spec.output_id}' requires at least one image or video_source asset.",
                    "suggested_actions": ["upload_asset", "add_assets"],
                }
            )
            return None, waiting, {}, []

        # Determine target total duration:
        # If voiceover exists and is close to target_duration_ms, honor voiceover or target_duration_ms
        voice_duration_ms: int | None = None
        if voice_refs:
            v_asset = resolved_assets[voice_refs[0].asset_id]
            voice_duration_ms = v_asset.get("duration_ms")

        target_ms = spec.target_duration_ms

        # Check if exact video assets cannot fill duration when require_exact_assets_fill=True
        video_only_refs = [r for r in visual_refs if r.role == "video_source"]
        image_only_refs = [r for r in visual_refs if r.role != "video_source"]
        if spec.require_exact_assets_fill and not image_only_refs:
            total_src_ms = sum(
                int(resolved_assets[r.asset_id].get("duration_ms") or 0) for r in video_only_refs
            )
            if total_src_ms < target_ms:
                waiting.append(
                    {
                        "code": "insufficient_source_duration",
                        "field": "outputs",
                        "output_id": spec.output_id,
                        "actual_source_duration_ms": total_src_ms,
                        "target_duration_ms": target_ms,
                        "message": f"Provided video assets total {total_src_ms}ms, less than requested {target_ms}ms.",
                        "suggested_revisions": [
                            {"action": "shorten_target_duration", "target_duration_ms": total_src_ms},
                            {"action": "add_assets", "expected_roles": ["video_source", "product_photo"]},
                            {"action": "allow_loop_or_still", "require_exact_assets_fill": False},
                        ],
                    }
                )
                return None, waiting, {}, []

        # Build clips to fill target_ms seamlessly
        clips: list[VideoClipPlan] = []
        cursor_ms = 0
        shot_types = ["wide", "medium", "closeup", "detail"]

        # First allocate natural durations for video sources, then fill remaining with images (or loop)
        n_visual = len(visual_refs)
        base_slot_ms = max(1000, target_ms // n_visual)
        clip_idx = 0

        # Compute total natural duration of video sources so full clips aren't needlessly truncated
        total_natural_video_ms = sum(
            max(
                500,
                min(r.trim_end_ms or int(resolved_assets[r.asset_id].get("duration_ms") or 0),
                    int(resolved_assets[r.asset_id].get("duration_ms") or 0))
                - (r.trim_start_ms or 0),
            )
            for r in visual_refs
            if resolved_assets[r.asset_id]["media_kind"] == "video"
        )
        all_video = all(resolved_assets[r.asset_id]["media_kind"] == "video" for r in visual_refs)
        use_natural_video_durations = all_video and total_natural_video_ms <= target_ms + 2000

        # Ensure every provided visual asset appears at least once
        for idx, ref in enumerate(visual_refs):
            if cursor_ms >= target_ms:
                break
            asset = resolved_assets[ref.asset_id]
            remaining_ms = target_ms - cursor_ms
            is_last = idx == n_visual - 1

            if asset["media_kind"] == "video":
                src_dur = int(asset.get("duration_ms") or base_slot_ms)
                src_start = ref.trim_start_ms or 0
                src_end_limit = min(ref.trim_end_ms or src_dur, src_dur)
                avail_ms = max(500, src_end_limit - src_start)
                if use_natural_video_durations or (ref.trim_start_ms is not None or ref.trim_end_ms is not None):
                    alloc_ms = min(avail_ms, remaining_ms)
                else:
                    alloc_ms = min(avail_ms, remaining_ms if is_last else min(base_slot_ms, remaining_ms))
                if alloc_ms <= 0:
                    continue
                clip_idx += 1
                clip_id = f"clip_{clip_idx}"
                clips.append(
                    VideoClipPlan(
                        clip_id=clip_id,
                        asset_id=ref.asset_id,
                        media_kind="video",
                        source_start_ms=src_start,
                        source_end_ms=src_start + alloc_ms,
                        output_start_ms=cursor_ms,
                        output_end_ms=cursor_ms + alloc_ms,
                        crop=CropParams(mode="cover", focus_x=0.5, focus_y=0.5),
                        shot_type=shot_types[idx % len(shot_types)],
                        keep_source_audio=request.brief.preserve_original_audio and not voice_refs,
                    )
                )
                cursor_ms += alloc_ms
            else:
                alloc_ms = remaining_ms if is_last else min(base_slot_ms, remaining_ms)
                clip_idx += 1
                clip_id = f"clip_{clip_idx}"
                clips.append(
                    VideoClipPlan(
                        clip_id=clip_id,
                        asset_id=ref.asset_id,
                        media_kind="image",
                        source_start_ms=0,
                        source_end_ms=alloc_ms,
                        output_start_ms=cursor_ms,
                        output_end_ms=cursor_ms + alloc_ms,
                        crop=CropParams(mode="cover", focus_x=0.5, focus_y=0.5),
                        shot_type=shot_types[idx % len(shot_types)],
                        keep_source_audio=False,
                    )
                )
                cursor_ms += alloc_ms

        # If total cursor_ms < target_ms (e.g., short video clips), cycle assets cleanly to reach target_ms
        cycle_i = 0
        while cursor_ms < target_ms and cycle_i < 20:
            ref = visual_refs[cycle_i % len(visual_refs)]
            asset = resolved_assets[ref.asset_id]
            remaining_ms = target_ms - cursor_ms
            if asset["media_kind"] == "video":
                src_dur = max(500, int(asset.get("duration_ms") or remaining_ms))
                alloc_ms = min(src_dur, remaining_ms)
                src_start = 0
                src_end = alloc_ms
            else:
                alloc_ms = remaining_ms
                src_start = 0
                src_end = alloc_ms
            clip_idx += 1
            clips.append(
                VideoClipPlan(
                    clip_id=f"clip_{clip_idx}",
                    asset_id=ref.asset_id,
                    media_kind="video" if asset["media_kind"] == "video" else "image",
                    source_start_ms=src_start,
                    source_end_ms=src_end,
                    output_start_ms=cursor_ms,
                    output_end_ms=cursor_ms + alloc_ms,
                    crop=CropParams(mode="cover", focus_x=0.5, focus_y=0.5),
                    shot_type=shot_types[clip_idx % len(shot_types)],
                    keep_source_audio=request.brief.preserve_original_audio and not voice_refs,
                )
            )
            cursor_ms += alloc_ms
            cycle_i += 1

        # Apply explicit clip_edits if any
        if clip_edits:
            rebuilt_clips: list[VideoClipPlan] = []
            cur = 0
            for c in clips:
                patch = clip_edits.get(c.clip_id, {})
                new_asset_id = patch.get("asset_id", c.asset_id)
                new_src_start = int(patch.get("source_start_ms", c.source_start_ms))
                new_src_end = int(patch.get("source_end_ms", c.source_end_ms))
                dur = max(200, new_src_end - new_src_start)
                rebuilt_clips.append(
                    VideoClipPlan(
                        clip_id=c.clip_id,
                        asset_id=new_asset_id,
                        media_kind=c.media_kind,
                        source_start_ms=new_src_start,
                        source_end_ms=new_src_start + dur,
                        output_start_ms=cur,
                        output_end_ms=cur + dur,
                        crop=c.crop,
                        subtitle_text=patch.get("subtitle_text", c.subtitle_text),
                        shot_type=c.shot_type,
                        keep_source_audio=c.keep_source_audio,
                    )
                )
                cur += dur
            clips = rebuilt_clips
            cursor_ms = cur

        planned_duration_ms = cursor_ms

        # Build audio tracks
        audio_tracks: list[AudioTrackPlan] = []
        if voice_refs:
            audio_tracks.append(
                AudioTrackPlan(
                    track_id="voiceover_main",
                    asset_id=voice_refs[0].asset_id,
                    role="voiceover",
                    start_ms=0,
                    gain=1.0,
                    loop=False,
                )
            )
        elif request.generation.allow_tts and effective_external_allowed:
            script_text = request.brief.script or request.brief.goal
            audio_tracks.append(
                AudioTrackPlan(
                    track_id="tts_main",
                    asset_id=None,
                    role="synthesized_tts",
                    start_ms=0,
                    gain=1.0,
                    loop=False,
                    tts_text=script_text,
                )
            )

        if bgm_refs:
            audio_tracks.append(
                AudioTrackPlan(
                    track_id="bgm_main",
                    asset_id=bgm_refs[0].asset_id,
                    role="bgm",
                    start_ms=0,
                    gain=0.25 if audio_tracks else 0.8,
                    loop=True,
                )
            )

        # Build subtitles aligned to voiceover or video duration using libs.media_kit
        sub_lines = self._build_subtitle_lines(request)
        total_sub_sec = (voice_duration_ms or planned_duration_ms) / 1000.0
        total_sub_sec = min(total_sub_sec, planned_duration_ms / 1000.0)
        if sub_lines and total_sub_sec > 0.2:
            per_line_sec = max(0.5, total_sub_sec / len(sub_lines))
            durations = [per_line_sec for _ in sub_lines]
            raw_cues = schedule_subtitle_cues(sub_lines, durations, start_sec=0.0, gap_sec=0.0)
            merged = merge_subtitle_cues(
                [{"start_sec": c["start_sec"], "end_sec": c["end_sec"], "text": c["text"]} for c in raw_cues],
                total_duration_sec=planned_duration_ms / 1000.0,
            )
            subtitles = [
                SubtitleCuePlan(
                    start_ms=int(round(c["start_sec"] * 1000)),
                    end_ms=max(int(round(c["start_sec"] * 1000)) + 100, int(round(c["end_sec"] * 1000))),
                    text=c["text"],
                )
                for c in merged
            ]
        else:
            subtitles = []

        # Run libs.media_kit preflight checks on the timeline
        libs_cuts = [
            {
                "source": c.asset_id,
                "in_sec": c.source_start_ms / 1000.0,
                "out_sec": c.source_end_ms / 1000.0,
                "media_type": c.media_kind,
                "shot_type": c.shot_type,
            }
            for c in clips
        ]
        timeline_check = validate_timeline_cuts(libs_cuts)
        slideshow_risk = score_slideshow_risk(libs_cuts)
        shot_variation = check_shot_variation(libs_cuts)

        cover_asset_id = cover_refs[0].asset_id if cover_refs else visual_refs[0].asset_id
        cover_title = clean_text(request.brief.title or request.brief.hook or request.brief.goal, max_len=60)

        plan = VideoOutputPlan(
            output_id=spec.output_id,
            width_px=spec.width_px,
            height_px=spec.height_px,
            fps=spec.fps,
            target_duration_ms=spec.target_duration_ms,
            planned_duration_ms=planned_duration_ms,
            target_lufs=spec.target_lufs,
            burn_subtitles=spec.burn_subtitles,
            subtitle_preset=spec.subtitle_preset,
            image_motion=spec.image_motion,
            transition=spec.transition,
            transition_sec=spec.transition_sec,
            generate_contact_sheet=spec.generate_contact_sheet,
            cover_title=cover_title,
            cover_asset_id=cover_asset_id,
            clips=clips,
            audio_tracks=audio_tracks,
            subtitles=subtitles,
            locked_copy=list(request.brief.locked_copy),
        )
        validation = {
            "timeline_cuts": timeline_check,
            "slideshow_risk": slideshow_risk,
            "shot_variation": shot_variation,
        }
        return plan, [], validation, pending_conf

    def _build_subtitle_lines(self, request: JobCreateRequest) -> list[str]:
        lines: list[str] = []
        if request.brief.hook:
            lines.append(clean_text(request.brief.hook))
        if request.brief.script:
            parts = [p.strip() for p in re.split(r"[\n。！？!?]+", request.brief.script) if p.strip()]
            lines.extend(parts)
        else:
            lines.append(clean_text(request.brief.goal))
            for req_item in request.brief.requirements:
                cleaned = clean_text(req_item)
                if cleaned:
                    lines.append(cleaned)
        # Ensure locked_copy strings are present in subtitles
        joined = " ".join(lines)
        for locked in request.brief.locked_copy:
            if locked and locked not in joined:
                lines.append(locked)
        return [l for l in lines if l] or [clean_text(request.brief.goal)]

    def _plan_carousel(
        self,
        *,
        spec: CarouselOutputSpec,
        request: JobCreateRequest,
        image_refs: list[AssetRef],
        font_refs: list[AssetRef],
        previous: CarouselOutputPlan | None,
        page_edits: dict[str, dict[str, Any]],
    ) -> tuple[CarouselOutputPlan, dict[str, Any], list[dict[str, Any]]]:
        pages: list[CarouselPagePlan] = []
        pending_conf: list[dict[str, Any]] = []

        if previous is not None and len(previous.pages) == spec.page_count:
            # Preserve untouched pages identically for partial invalidation!
            for p in previous.pages:
                edit = page_edits.get(p.page_id)
                if edit:
                    pages.append(
                        CarouselPagePlan(
                            page_id=p.page_id,
                            order=p.order,
                            template=edit.get("template", p.template),
                            headline=edit.get("headline", p.headline),
                            body=edit.get("body", p.body),
                            footer=edit.get("footer", p.footer),
                            asset_id=edit.get("asset_id", p.asset_id),
                            alt_text=edit.get("alt_text", p.alt_text),
                            needs_confirmation=bool(edit.get("needs_confirmation", p.needs_confirmation)),
                            fact_sources=list(p.fact_sources),
                        )
                    )
                else:
                    pages.append(p.model_copy(deep=True))
        else:
            # Build pages from card_prompts (e.g. draft), outline, or brief
            seed_items: list[tuple[str, str]] = []
            if request.brief.card_prompts:
                for idx, item in enumerate(request.brief.card_prompts, start=1):
                    h = clean_text(str(item.get("headline") or item.get("title") or f"要点 {idx}"))
                    b = clean_text(str(item.get("body") or item.get("content") or ""))
                    seed_items.append((h, b))
            elif request.brief.outline:
                outline_nodes = parse_markdown_outline(request.brief.outline)
                for node in outline_nodes:
                    h = clean_text(node.get("text", ""))
                    children_text = " · ".join(
                        clean_text(ch.get("text", "")) for ch in node.get("children", []) if ch.get("text")
                    )
                    if h:
                        seed_items.append((h, children_text))

            if not seed_items:
                title = clean_text(request.brief.title or request.brief.hook or request.brief.goal)
                seed_items.append((title, clean_text(request.brief.audience or request.brief.goal)))
                for req_item in request.brief.requirements:
                    seed_items.append((clean_text(req_item), clean_text(request.brief.goal)))

            # Pad or trim to spec.page_count
            while len(seed_items) < spec.page_count:
                idx = len(seed_items) + 1
                if idx == spec.page_count:
                    seed_items.append(("总结与亮点", clean_text(request.brief.goal)))
                else:
                    seed_items.append((f"核心看点 {idx - 1}", clean_text(request.brief.goal)))
            seed_items = seed_items[: spec.page_count]

            # Ensure all locked_copy strings appear in at least one page
            combined_text = " ".join(f"{h} {b}" for h, b in seed_items)
            missing_locked = [lc for lc in request.brief.locked_copy if lc and lc not in combined_text]
            if missing_locked and seed_items:
                h0, b0 = seed_items[0]
                suffix = " | ".join(missing_locked)
                seed_items[0] = (h0, f"{b0} ({suffix})" if b0 else suffix)

            for idx, (headline, body) in enumerate(seed_items, start=1):
                page_id = f"page_{idx}"
                asset_id = image_refs[(idx - 1) % len(image_refs)].asset_id if image_refs else None
                edit = page_edits.get(page_id, {})
                pages.append(
                    CarouselPagePlan(
                        page_id=page_id,
                        order=idx,
                        template=edit.get("template", spec.template),
                        headline=edit.get("headline", headline or f"第 {idx} 页"),
                        body=edit.get("body", body),
                        footer=edit.get("footer", f"{idx} / {spec.page_count}"),
                        asset_id=edit.get("asset_id", asset_id),
                        alt_text=edit.get("alt_text", headline or f"Card {idx}"),
                        needs_confirmation=False,
                        fact_sources=["brief.goal"],
                    )
                )

        # Run libs.content_kit length checks on each page
        page_text_stats: dict[str, Any] = {}
        for p in pages:
            full_text = f"{p.headline}\n{p.body}".strip()
            counts = count_text(full_text)
            length_check = check_text_length(full_text, minimum=1, maximum=spec.max_chars_per_page)
            page_text_stats[p.page_id] = {"counts": counts, "length_check": length_check}

        plan = CarouselOutputPlan(
            output_id=spec.output_id,
            width_px=spec.width_px,
            height_px=spec.height_px,
            template=spec.template,
            strict_template=spec.strict_template,
            max_chars_per_page=spec.max_chars_per_page,
            font_asset_id=font_refs[0].asset_id if font_refs else None,
            pages=pages,
            locked_copy=list(request.brief.locked_copy),
        )
        return plan, {"pages": page_text_stats}, pending_conf

    def _plan_article(
        self,
        *,
        spec: ArticleOutputSpec,
        request: JobCreateRequest,
        image_refs: list[AssetRef],
        font_refs: list[AssetRef],
    ) -> tuple[ArticleOutputPlan, dict[str, Any], list[dict[str, Any]]]:
        sections: list[ArticleSectionPlan] = []
        source_md = request.brief.body_markdown or request.brief.outline or ""
        outline = parse_markdown_outline(source_md) if source_md.strip() else []

        if outline:
            for idx, node in enumerate(outline, start=1):
                heading = clean_text(node.get("text", f"章节 {idx}"))
                bullets = "\n".join(
                    f"- {clean_text(ch.get('text', ''))}"
                    for ch in node.get("children", [])
                    if ch.get("text")
                )
                asset_id = image_refs[(idx - 1) % len(image_refs)].asset_id if image_refs else None
                sections.append(
                    ArticleSectionPlan(
                        section_id=f"sec_{idx}",
                        order=idx,
                        heading=heading,
                        body_markdown=bullets or clean_text(request.brief.goal),
                        asset_id=asset_id,
                        alt_text=heading,
                    )
                )
        else:
            body_text = request.brief.body_markdown or request.brief.goal
            sections.append(
                ArticleSectionPlan(
                    section_id="sec_1",
                    order=1,
                    heading=clean_text(request.brief.title or request.brief.goal),
                    body_markdown=body_text,
                    asset_id=image_refs[0].asset_id if image_refs else None,
                    alt_text=clean_text(request.brief.goal),
                )
            )
            for idx, req_item in enumerate(request.brief.requirements, start=2):
                asset_id = image_refs[(idx - 1) % len(image_refs)].asset_id if image_refs else None
                sections.append(
                    ArticleSectionPlan(
                        section_id=f"sec_{idx}",
                        order=idx,
                        heading=clean_text(req_item),
                        body_markdown=clean_text(request.brief.goal),
                        asset_id=asset_id,
                        alt_text=clean_text(req_item),
                    )
                )

        # Ensure locked copy is included
        all_text = " ".join(f"{s.heading} {s.body_markdown}" for s in sections)
        missing_locked = [lc for lc in request.brief.locked_copy if lc and lc not in all_text]
        if missing_locked and sections:
            sections[0].body_markdown = f"{sections[0].body_markdown}\n\n关键参数：" + "、".join(missing_locked)

        title = clean_text(request.brief.title or request.brief.hook or request.brief.goal)
        plan = ArticleOutputPlan(
            output_id=spec.output_id,
            template=spec.template,
            max_width_px=spec.max_width_px,
            strict_template=spec.strict_template,
            title=title,
            subtitle=clean_text(request.brief.audience),
            font_asset_id=font_refs[0].asset_id if font_refs else None,
            sections=sections,
            locked_copy=list(request.brief.locked_copy),
        )
        total_counts = count_text(all_text)
        return plan, {"text_counts": total_counts}, []
