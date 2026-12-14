"""Video quality verification reusing libs.media_kit measurement and inspection functions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from libs.media_kit import (
    detect_black_frames,
    detect_silences,
    measure_loudness,
    read_subtitles,
    verify_video_output,
)

from maker.config import Settings
from maker.contracts.outputs import QualityCheckItem, QualityReport
from maker.contracts.plans import VideoOutputPlan


def verify_video_quality(
    *,
    plan: VideoOutputPlan,
    plan_revision: int,
    stage: str,  # "preview" | "final"
    mp4_path: Path,
    srt_path: Path,
    expected_width: int,
    expected_height: int,
    settings: Settings,
    programmatic_audits: dict[str, dict[str, Any]] | None = None,
    contact_sheet_path: Path | None = None,
    layout_stills: dict[str, Path] | None = None,
) -> QualityReport:
    checks: list[QualityCheckItem] = []
    measurements: dict[str, Any] = {}

    # 1. Technical video container/codec/resolution/pix_fmt/audio verification via libs.media_kit
    ver = verify_video_output(
        mp4_path,
        expected_width=expected_width,
        expected_height=expected_height,
        expected_pix_fmt="yuv420p",
        min_duration_sec=max(0.2, (plan.planned_duration_ms / 1000.0) * 0.7),
        require_audio=True,
        count_frames=False,
        ffprobe_bin=settings.ffprobe_bin,
    )
    measurements["verify_video_output"] = ver
    tech_ok = bool(ver.get("ok", False))
    probe_data = ver.get("probe") or {}
    checks.append(
        QualityCheckItem(
            code="video_container_spec",
            category="technical",
            severity="error" if not tech_ok else "info",
            passed=tech_ok,
            actual={
                "width": probe_data.get("width"),
                "height": probe_data.get("height"),
                "pix_fmt": probe_data.get("pix_fmt"),
                "duration_sec": probe_data.get("duration_sec"),
            },
            target={"width": expected_width, "height": expected_height, "pix_fmt": "yuv420p"},
            message="; ".join(ver.get("issues", [])) if not tech_ok else "MP4 matches requested video spec.",
            target_ref={"file": mp4_path.name},
        )
    )

    # 2. Loudness measurement via libs.media_kit (when audio tracks or preserved source audio exist)
    has_expected_audio = bool(plan.audio_tracks) or any(c.keep_source_audio for c in plan.clips)
    if has_expected_audio:
        loud = measure_loudness(mp4_path, ffmpeg_bin=settings.ffmpeg_bin)
        measurements["loudness"] = loud
        integrated = loud.get("integrated_lufs")
        # Tolerance: +/- 4 LUFS for final, info-only for preview
        if integrated is not None and stage == "final":
            diff = abs(float(integrated) - plan.target_lufs)
            loud_ok = diff <= 4.5
            checks.append(
                QualityCheckItem(
                    code="audio_loudness_lufs",
                    category="technical",
                    severity="warning" if not loud_ok else "info",
                    passed=loud_ok,
                    actual=integrated,
                    target={"lufs": plan.target_lufs, "tolerance": 4.5},
                    message=f"Measured integrated loudness {integrated} LUFS vs target {plan.target_lufs} LUFS.",
                    target_ref={"file": mp4_path.name},
                )
            )

        # 3. Silence detection via libs.media_kit
        silences = detect_silences(
            mp4_path,
            noise_db=-50.0,
            min_duration_sec=3.0,
            total_duration_sec=plan.planned_duration_ms / 1000.0,
            ffmpeg_bin=settings.ffmpeg_bin,
        )
        measurements["silences"] = silences
        silence_intervals = silences.get("silences") or silences.get("intervals") or []
        checks.append(
            QualityCheckItem(
                code="abnormal_silence",
                category="content_review",
                severity="warning" if len(silence_intervals) > 0 else "info",
                passed=len(silence_intervals) == 0,
                actual=len(silence_intervals),
                target=0,
                message=f"Detected {len(silence_intervals)} long silence interval(s) >= 3.0s.",
                target_ref={"file": mp4_path.name},
            )
        )

    # 4. Black frame detection via libs.media_kit
    black_frames = detect_black_frames(mp4_path, min_duration_sec=1.5, ffmpeg_bin=settings.ffmpeg_bin)
    measurements["black_frames"] = black_frames
    checks.append(
        QualityCheckItem(
            code="abnormal_black_frames",
            category="content_review",
            severity="warning" if len(black_frames) > 0 else "info",
            passed=len(black_frames) == 0,
            actual=len(black_frames),
            target=0,
            message=f"Detected {len(black_frames)} black-frame interval(s) >= 1.5s.",
            target_ref={"file": mp4_path.name},
        )
    )

    # 5. Subtitle validation via libs.media_kit.read_subtitles + locked copy check
    if plan.subtitles:
        try:
            cues = read_subtitles(srt_path, subtitle_format="srt")
            measurements["subtitle_cue_count"] = len(cues)
            srt_valid = len(cues) > 0
            srt_text = "\n".join(c["text"] for c in cues)
            checks.append(
                QualityCheckItem(
                    code="srt_valid",
                    category="technical",
                    severity="error" if not srt_valid else "info",
                    passed=srt_valid,
                    actual=len(cues),
                    target=">=1",
                    message=f"Parsed {len(cues)} valid SRT subtitle cue(s).",
                    target_ref={"file": srt_path.name},
                )
            )
            missing_locked = [lc for lc in plan.locked_copy if lc and lc not in srt_text]
            checks.append(
                QualityCheckItem(
                    code="locked_copy_preserved",
                    category="content_review",
                    severity="warning" if missing_locked else "info",
                    passed=len(missing_locked) == 0,
                    actual={"missing": missing_locked},
                    target=plan.locked_copy,
                    message="All locked copy preserved in subtitles."
                    if not missing_locked
                    else f"Missing locked copy in subtitles: {missing_locked}",
                    target_ref={"file": srt_path.name},
                )
            )
        except Exception as exc:
            checks.append(
                QualityCheckItem(
                    code="srt_valid",
                    category="technical",
                    severity="error",
                    passed=False,
                    actual=str(exc),
                    target="valid_srt",
                    message=f"SRT parse failed: {exc}",
                    target_ref={"file": srt_path.name},
                )
            )

    # 6. Programmatic 2D motion clip DOM / safe-zone / font gates & review artifacts
    if contact_sheet_path is not None:
        measurements["contact_sheet_path"] = str(contact_sheet_path)
    if layout_stills:
        measurements["layout_stills"] = {cid: str(p) for cid, p in layout_stills.items()}

    if programmatic_audits:
        measurements["programmatic_audits"] = programmatic_audits
        overflow_clips = [cid for cid, a in programmatic_audits.items() if a.get("dom_overflow")]
        safe_zone_clips = [cid for cid, a in programmatic_audits.items() if a.get("safe_zone_violation")]
        failed_font_clips = {
            cid: a.get("failed_fonts")
            for cid, a in programmatic_audits.items()
            if a.get("failed_fonts")
        }

        checks.append(
            QualityCheckItem(
                code="programmatic_dom_overflow",
                category="technical",
                severity="error" if overflow_clips else "info",
                passed=len(overflow_clips) == 0,
                actual={"overflow_clips": overflow_clips},
                target=0,
                message="All programmatic clips passed DOM overflow check."
                if not overflow_clips
                else f"DOM overflow detected in programmatic clip(s): {overflow_clips}",
                target_ref={"clips": overflow_clips},
            )
        )
        checks.append(
            QualityCheckItem(
                code="programmatic_safe_zone",
                category="content_review",
                severity="warning" if safe_zone_clips else "info",
                passed=len(safe_zone_clips) == 0,
                actual={"safe_zone_clips": safe_zone_clips},
                target=0,
                message="All programmatic clips stayed within safe zone."
                if not safe_zone_clips
                else f"Safe-zone violation detected in programmatic clip(s): {safe_zone_clips}",
                target_ref={"clips": safe_zone_clips},
            )
        )
        checks.append(
            QualityCheckItem(
                code="programmatic_font_fallback",
                category="content_review",
                severity="warning" if failed_font_clips else "info",
                passed=len(failed_font_clips) == 0,
                actual=failed_font_clips,
                target={},
                message="No webfont load failures in programmatic clips."
                if not failed_font_clips
                else f"Font load failure/fallback detected: {failed_font_clips}",
                target_ref={"clips": list(failed_font_clips.keys())},
            )
        )

    # Technical errors fail the report; content_review warnings are surfaced for human review
    passed = all(c.passed for c in checks if c.severity == "error")
    return QualityReport(
        output_id=plan.output_id,
        plan_revision=plan_revision,
        stage=stage,  # type: ignore[arg-type]
        passed=passed,
        checks=checks,
        measurements=measurements,
    )
