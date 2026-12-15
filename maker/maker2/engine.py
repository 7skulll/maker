"""Pure-hardware GPU/CPU render engine for Maker2 (NVENC + lossless qtrle alpha + multi-process sharding + act cache)."""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from libs.core import ContentCache, cache_key
from libs.media_kit import (
    concatenate_videos,
    detect_hw_encoders,
    extract_frame,
    measure_loudness,
    mux_video_audio,
    verify_video_output,
    write_srt,
)
from libs.motion_kit import (
    apply_color_grade,
    concatenate_with_transitions,
    overlay_visual_layer,
    render_contact_sheet,
    render_html_frames,
    render_motion_image_clip,
)

from maker.maker2.config import Maker2Settings
from maker.protocol.render_bundle import ActRenderSpec, RenderManifest


def _even(val: int) -> int:
    return max(2, val - (val % 2))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class RenderExecutionResult:
    mp4_path: Path
    contact_sheet_path: Path
    cover_path: Path
    qa_report_path: Path
    srt_path: Path | None = None
    encoder_used: str = "cpu"
    cache_hits: int = 0
    total_acts: int = 0
    elapsed_sec: float = 0.0
    artifacts: dict[str, Path] = field(default_factory=dict)
    qa_summary: dict[str, Any] = field(default_factory=dict)


class HardwareRenderEngine:
    """Executes a portable RenderManifest using local GPU (NVENC/VideoToolbox) and multi-core Chromium sharding."""

    ENGINE_VERSION = "maker2-hw-engine/1.0"

    def __init__(self, settings: Maker2Settings) -> None:
        self.settings = settings
        self.settings.ensure_dirs()
        self.act_cache = ContentCache(settings.cache_dir, max_total_bytes=settings.max_cache_bytes)

    def _resolve_encoder(self, requested: str) -> tuple[str, str]:
        hw = detect_hw_encoders(ffmpeg_bin=self.settings.ffmpeg_bin, probe_hardware=True)
        if requested == "auto":
            return str(hw["preferred_backend"]), str(hw["preferred_h264"])
        if requested == "cpu":
            return "cpu", "libx264"
        if hw["backends"].get(requested, False):
            codec_map = {
                "nvenc": "h264_nvenc",
                "videotoolbox": "h264_videotoolbox",
                "qsv": "h264_qsv",
                "vaapi": "h264_vaapi",
            }
            return requested, codec_map.get(requested, "libx264")
        return "cpu", "libx264"

    def _render_single_act(
        self,
        *,
        act: ActRenderSpec,
        bundle_dir: Path,
        work_dir: Path,
        width: int,
        height: int,
        fps: int,
        duration_frames: int,
        encoder: str,
        alpha_codec: str,
        crf: int,
        preset: str,
        workers: int,
    ) -> tuple[Path, bool]:
        html_file = bundle_dir / act.html_path
        plate_file = (bundle_dir / act.plate_path) if act.plate_path else None
        sec_plate_file = (bundle_dir / act.secondary_plate_path) if act.secondary_plate_path else None

        ckey = cache_key(
            "maker2_act",
            {
                "v": self.ENGINE_VERSION,
                "act_id": act.act_id,
                "mode": act.mode,
                "html_sha": _sha256_file(html_file),
                "plate_sha": _sha256_file(plate_file) if plate_file else None,
                "sec_plate_sha": _sha256_file(sec_plate_file) if sec_plate_file else None,
                "plate_motion": act.plate_motion,
                "plate_scales": [act.plate_start_scale, act.plate_end_scale, list(act.plate_focus)],
                "sec_cut": [act.secondary_plate_cut_sec, act.secondary_plate_xfade_sec],
                "props": act.props,
                "width": width,
                "height": height,
                "fps": fps,
                "duration_frames": duration_frames,
                "encoder": encoder,
                "alpha_codec": alpha_codec if act.mode == "hybrid_overlay" else None,
                "crf": crf,
                "preset": preset,
            },
        )
        act_out = work_dir / f"act_{act.act_id}.mp4"
        cached = self.act_cache.get(ckey)
        if cached is not None and Path(cached["path"]).exists():
            shutil.copy2(cached["path"], act_out)
            return act_out, True

        if act.mode == "opaque_html":
            render_html_frames(
                html_file,
                act_out,
                width=width,
                height=height,
                fps=fps,
                duration_frames=duration_frames,
                props=act.props,
                transparent=False,
                encoder=encoder,  # type: ignore[arg-type]
                crf=crf,
                preset=preset,
                workers=workers,
                block_external_requests=True,
                allowed_local_roots=[bundle_dir],
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
            )
        else:
            assert plate_file is not None
            dur_sec = duration_frames / float(fps)
            base_mp4 = work_dir / f"base_{act.act_id}.mp4"
            if sec_plate_file is not None and act.secondary_plate_cut_sec is not None:
                xf = act.secondary_plate_xfade_sec
                cut = min(dur_sec - 0.5, max(0.5, act.secondary_plate_cut_sec))
                base_a = work_dir / f"base_{act.act_id}_a.mp4"
                base_b = work_dir / f"base_{act.act_id}_b.mp4"
                render_motion_image_clip(
                    plate_file,
                    base_a,
                    duration_sec=cut + xf * 0.5,
                    width=width,
                    height=height,
                    fps=fps,
                    motion=act.plate_motion,
                    start_scale=act.plate_start_scale,
                    end_scale=act.plate_end_scale,
                    focus=act.plate_focus,
                    crf=crf,
                    preset=preset,
                    encoder=encoder,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )
                render_motion_image_clip(
                    sec_plate_file,
                    base_b,
                    duration_sec=max(0.5, (dur_sec - cut) + xf * 0.5),
                    width=width,
                    height=height,
                    fps=fps,
                    motion=act.plate_motion,
                    start_scale=act.plate_start_scale,
                    end_scale=act.plate_end_scale,
                    focus=act.plate_focus,
                    crf=crf,
                    preset=preset,
                    encoder=encoder,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )
                concatenate_with_transitions(
                    [base_a, base_b],
                    base_mp4,
                    width=width,
                    height=height,
                    fps=fps,
                    transition="fade",
                    transition_sec=xf,
                    audio_mode="drop",
                    crf=crf,
                    preset=preset,
                    encoder=encoder,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                    ffprobe_bin=self.settings.ffprobe_bin,
                )
                base_a.unlink(missing_ok=True)
                base_b.unlink(missing_ok=True)
            else:
                render_motion_image_clip(
                    plate_file,
                    base_mp4,
                    duration_sec=dur_sec,
                    width=width,
                    height=height,
                    fps=fps,
                    motion=act.plate_motion,
                    start_scale=act.plate_start_scale,
                    end_scale=act.plate_end_scale,
                    focus=act.plate_focus,
                    crf=crf,
                    preset=preset,
                    encoder=encoder,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )

            ext_map = {"qtrle": ".mov", "ffv1": ".mkv", "vp9": ".webm"}
            ov_path = work_dir / f"ov_{act.act_id}{ext_map.get(alpha_codec, '.mov')}"
            try:
                render_html_frames(
                    html_file,
                    ov_path,
                    width=width,
                    height=height,
                    fps=fps,
                    duration_frames=duration_frames,
                    props=act.props,
                    transparent=True,
                    alpha_codec=alpha_codec,  # type: ignore[arg-type]
                    crf=crf,
                    preset=preset,
                    workers=workers,
                    block_external_requests=True,
                    allowed_local_roots=[bundle_dir],
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )
                overlay_visual_layer(
                    base_mp4,
                    ov_path,
                    act_out,
                    x=0,
                    y=0,
                    opacity=1.0,
                    crf=crf,
                    preset=preset,
                    encoder=encoder,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                    ffprobe_bin=self.settings.ffprobe_bin,
                )
            finally:
                # Immediately reclaim large lossless alpha intermediate & base plate video
                ov_path.unlink(missing_ok=True)
                base_mp4.unlink(missing_ok=True)

        self.act_cache.put(ckey, act_out)
        return act_out, False

    def execute_bundle(
        self,
        bundle_dir: Path,
        output_dir: Path,
        *,
        render_mode_override: str | None = None,
        encoder_override: str | None = None,
        workers_override: int | None = None,
        on_progress: Callable[[str, float, str | None, int], None] | None = None,
    ) -> RenderExecutionResult:
        """Render a complete RenderManifest end-to-end on local GPU/CPU hardware."""
        t0 = time.time()
        bundle_dir = Path(bundle_dir).resolve()
        output_dir = Path(output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        work_dir = output_dir / "_work"
        work_dir.mkdir(parents=True, exist_ok=True)

        manifest = RenderManifest.model_validate(
            json.loads((bundle_dir / "render_manifest.json").read_text(encoding="utf-8"))
        )
        mode = render_mode_override or manifest.render_mode
        requested_enc = encoder_override or manifest.encoder or self.settings.default_encoder
        encoder, encoder_codec = self._resolve_encoder(requested_enc)
        alpha_codec = manifest.alpha_codec or self.settings.default_alpha_codec
        workers = workers_override or manifest.workers or self.settings.default_workers

        if mode == "preview":
            width = _even(manifest.width // 2)
            height = _even(manifest.height // 2)
            fps = min(15, manifest.fps)
            fps_ratio = fps / float(manifest.fps)
            crf = max(manifest.crf, 26)
            preset = "ultrafast"
        else:
            width = _even(manifest.width)
            height = _even(manifest.height)
            fps = manifest.fps
            fps_ratio = 1.0
            crf = manifest.crf
            preset = manifest.preset

        def _report(stage: str, pct: float, current_act: str | None = None, hits: int = 0) -> None:
            if on_progress:
                on_progress(stage, pct, current_act, hits)

        # 1. Render all acts (with per-act ContentCache)
        act_videos: list[tuple[ActRenderSpec, Path]] = []
        cache_hits = 0
        total_acts = len(manifest.acts)
        for idx, act in enumerate(manifest.acts):
            _report("rendering_acts", round((idx / max(1, total_acts)) * 72.0, 1), act.act_id, cache_hits)
            scaled_frames = max(1, int(round(act.duration_frames * fps_ratio)))
            vid_path, hit = self._render_single_act(
                act=act,
                bundle_dir=bundle_dir,
                work_dir=work_dir,
                width=width,
                height=height,
                fps=fps,
                duration_frames=scaled_frames,
                encoder=encoder,
                alpha_codec=alpha_codec,
                crf=crf,
                preset=preset,
                workers=workers,
            )
            if hit:
                cache_hits += 1
            act_videos.append((act, vid_path))

        # 2. Stitch acts honoring hard_cut vs fade/dissolve transitions
        _report("stitching", 76.0, None, cache_hits)
        stitched_mp4 = work_dir / "stitched_silent.mp4"
        if len(act_videos) == 1:
            shutil.copy2(act_videos[0][1], stitched_mp4)
        else:
            # Group contiguous transition runs separated by hard_cut
            groups: list[list[tuple[ActRenderSpec, Path]]] = [[act_videos[0]]]
            for item in act_videos[1:]:
                if item[0].transition_in == "hard_cut" or item[0].transition_sec <= 0.0:
                    groups.append([item])
                else:
                    groups[-1].append(item)

            group_files: list[Path] = []
            for gi, grp in enumerate(groups):
                if len(grp) == 1:
                    group_files.append(grp[0][1])
                else:
                    g_out = work_dir / f"group_{gi:02d}.mp4"
                    transitions = [
                        {"type": grp[k + 1][0].transition_in, "duration_sec": grp[k + 1][0].transition_sec}
                        for k in range(len(grp) - 1)
                    ]
                    concatenate_with_transitions(
                        [p for _, p in grp],
                        g_out,
                        width=width,
                        height=height,
                        fps=fps,
                        transitions=transitions,
                        fit_mode="cover",
                        audio_mode="drop",
                        crf=crf,
                        preset=preset,
                        encoder=encoder,
                        timeout_seconds=self.settings.subprocess_timeout_sec,
                        ffmpeg_bin=self.settings.ffmpeg_bin,
                        ffprobe_bin=self.settings.ffprobe_bin,
                    )
                    group_files.append(g_out)

            if len(group_files) == 1:
                shutil.copy2(group_files[0], stitched_mp4)
            else:
                concatenate_videos(
                    group_files,
                    stitched_mp4,
                    width=width,
                    height=height,
                    fps=fps,
                    fit_mode="cover",
                    audio_mode="drop",
                    crf=crf,
                    preset=preset,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                    ffprobe_bin=self.settings.ffprobe_bin,
                )

        # 3. Optional unified cinema color grade (NVENC / VideoToolbox accelerated)
        video_ready = stitched_mp4
        if manifest.color_grade.enabled:
            _report("color_grading", 84.0, None, cache_hits)
            graded_mp4 = work_dir / "graded_silent.mp4"
            lut = (bundle_dir / manifest.color_grade.lut_path) if manifest.color_grade.lut_path else None
            apply_color_grade(
                stitched_mp4,
                graded_mp4,
                lut_path=lut,
                brightness=manifest.color_grade.brightness,
                contrast=manifest.color_grade.contrast,
                saturation=manifest.color_grade.saturation,
                gamma=manifest.color_grade.gamma,
                vignette=manifest.color_grade.vignette,
                grain=manifest.color_grade.grain,
                crf=crf,
                preset=preset,
                encoder=encoder,
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
            )
            video_ready = graded_mp4

        # 4. Audio mux
        _report("muxing", 90.0, None, cache_hits)
        final_mp4 = output_dir / f"{manifest.job_slug}_{mode}.mp4"
        audio_path = (
            (bundle_dir / manifest.audio.master_audio_path)
            if manifest.audio.master_audio_path
            else None
        )
        if audio_path and audio_path.exists():
            mux_video_audio(
                video_ready,
                audio_path,
                final_mp4,
                mismatch_policy="pad_audio",
                audio_bitrate=manifest.audio.audio_bitrate,
                sample_rate=48000,
                channels=2,
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
                ffprobe_bin=self.settings.ffprobe_bin,
            )
        else:
            shutil.copy2(video_ready, final_mp4)

        # 5. Subtitles, Contact Sheet, Cover & Verification
        _report("verifying", 95.0, None, cache_hits)
        srt_path: Path | None = None
        if manifest.subtitles:
            srt_path = output_dir / f"{manifest.job_slug}_{mode}.srt"
            write_srt([c.model_dump() for c in manifest.subtitles], srt_path)

        contact_sheet_path = output_dir / f"{manifest.job_slug}_{mode}_contact_sheet.png"
        render_contact_sheet(
            final_mp4,
            contact_sheet_path,
            cols=manifest.contact_sheet_cols,
            rows=manifest.contact_sheet_rows,
            thumb_width=min(420, max(160, width // 4)),
            annotate=True,
            timeout_seconds=self.settings.subprocess_timeout_sec,
            ffmpeg_bin=self.settings.ffmpeg_bin,
            ffprobe_bin=self.settings.ffprobe_bin,
        )

        ver = verify_video_output(
            final_mp4,
            expected_width=width,
            expected_height=height,
            expected_pix_fmt="yuv420p",
            require_audio=bool(audio_path and audio_path.exists()),
            ffprobe_bin=self.settings.ffprobe_bin,
        )
        probe_dur = float((ver.get("probe") or {}).get("duration_sec") or 1.0)
        cover_ts = manifest.cover_time_sec if manifest.cover_time_sec is not None else min(probe_dur * 0.5, max(0.1, probe_dur - 0.2))
        cover_path = output_dir / f"{manifest.job_slug}_{mode}_cover.png"
        extract_frame(final_mp4, cover_ts, cover_path, width=width, ffmpeg_bin=self.settings.ffmpeg_bin)

        loud = measure_loudness(final_mp4, ffmpeg_bin=self.settings.ffmpeg_bin) if (audio_path and audio_path.exists()) else None
        elapsed = round(time.time() - t0, 2)
        qa_summary = {
            "ok": bool(ver.get("ok", False)),
            "job_slug": manifest.job_slug,
            "render_mode": mode,
            "encoder_used": f"{encoder} ({encoder_codec})",
            "workers": workers,
            "alpha_codec": alpha_codec,
            "cache_hits": cache_hits,
            "total_acts": total_acts,
            "elapsed_sec": elapsed,
            "verify_video_output": ver,
            "loudness": loud,
        }
        qa_report_path = output_dir / "qa_report.json"
        qa_report_path.write_text(json.dumps(qa_summary, ensure_ascii=False, indent=2), encoding="utf-8")

        # Cleanup temporary work directory after successful final packaging
        shutil.rmtree(work_dir, ignore_errors=True)
        _report("succeeded", 100.0, None, cache_hits)

        artifacts: dict[str, Path] = {
            "video": final_mp4,
            "contact_sheet": contact_sheet_path,
            "cover": cover_path,
            "qa_report": qa_report_path,
        }
        if srt_path is not None:
            artifacts["subtitles"] = srt_path

        return RenderExecutionResult(
            mp4_path=final_mp4,
            contact_sheet_path=contact_sheet_path,
            cover_path=cover_path,
            qa_report_path=qa_report_path,
            srt_path=srt_path,
            encoder_used=f"{encoder} ({encoder_codec})",
            cache_hits=cache_hits,
            total_acts=total_acts,
            elapsed_sec=elapsed,
            artifacts=artifacts,
            qa_summary=qa_summary,
        )
