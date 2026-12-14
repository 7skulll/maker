"""Short-video renderer powered end-to-end by libs.media_kit and libs.image_kit."""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from libs.core import ContentCache, SourceUnavailableError, cache_key, write_json
from libs.image_kit import fit_text_in_box, plan_image_fit
from libs.media_kit import (
    AudioDucking,
    AudioTrack,
    concatenate_videos,
    extract_frame,
    merge_subtitle_cues,
    mix_audio_tracks,
    mux_video_audio,
    normalize_audio_loudness,
    render_image_clip,
    trim_media,
    write_srt,
)
from libs.motion_kit import (
    audit_html_frames,
    burn_subtitles as motion_burn_subtitles,
    concatenate_with_transitions,
    render_contact_sheet,
    render_html_frames,
    render_html_still,
    render_motion_image_clip,
    write_styled_ass,
)

from maker.config import Settings
from maker.contracts.errors import MakerError
from maker.contracts.plans import VideoClipPlan, VideoOutputPlan
from maker.renderers.motion_blocks import render_motion_block_html, resolve_preview_frame


@dataclass
class VideoRenderResult:
    mp4_path: Path
    cover_path: Path
    srt_path: Path
    timeline_path: Path
    width_px: int
    height_px: int
    contact_sheet_path: Path | None = None
    ass_path: Path | None = None
    layout_stills: dict[str, Path] = field(default_factory=dict)
    programmatic_audits: dict[str, dict[str, Any]] = field(default_factory=dict)
    clip_cache_hits: int = 0
    source_asset_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


def _file_fingerprint(path: Path) -> str:
    st = path.stat()
    return f"{path.resolve()}:{st.st_size}:{st.st_mtime_ns}"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _even(val: int) -> int:
    return max(2, val - (val % 2))


def _find_system_font() -> str | None:
    candidates = [
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    return None


class VideoRenderer:
    """Renders short videos (preview and final), covers, SRT subtitles, and editable timelines via libs.media_kit."""

    TOOL_VERSION = "maker-video-renderer/2.1"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.clip_cache = ContentCache(
            settings.cache_dir / "video_clips",
            max_total_bytes=1024 * 1024 * 1024,
        )

    def _resolve_programmatic_html(
        self,
        clip: VideoClipPlan,
        asset_paths: dict[str, Path],
        *,
        width: int,
        height: int,
        fps: int,
        duration_frames: int,
    ) -> tuple[str, list[Path]]:
        if clip.html_asset_id:
            html_path = asset_paths.get(clip.html_asset_id)
            if html_path is None or not html_path.exists():
                raise MakerError(
                    "missing_clip_asset",
                    f"Programmatic clip '{clip.clip_id}' references missing html_asset_id '{clip.html_asset_id}'",
                    status_code=422,
                )
            return html_path.read_text(encoding="utf-8"), [html_path.parent]

        assert clip.block_template is not None
        try:
            html = render_motion_block_html(
                clip.block_template,
                width=width,
                height=height,
                theme_id=clip.theme_id,
                props=clip.props,
                camera_keyframes=[kf.model_dump(mode="json") for kf in clip.camera_keyframes],
                fps=fps,
                duration_frames=duration_frames,
            )
        except KeyError as exc:
            raise MakerError(
                "invalid_programmatic_clip",
                f"Clip '{clip.clip_id}': {exc}",
                status_code=422,
            ) from exc
        return html, []

    def render_layout_stills(
        self,
        *,
        plan: VideoOutputPlan,
        asset_paths: dict[str, Path],
        output_dir: Path,
        stage: str = "preview",
    ) -> dict[str, dict[str, Any]]:
        """Layer 1 previs: render settled representative PNG stills and DOM audits for programmatic clips."""
        output_dir.mkdir(parents=True, exist_ok=True)
        scale = self.settings.preview_scale_factor if stage == "preview" else 1.0
        target_w = _even(int(round(plan.width_px * scale)))
        target_h = _even(int(round(plan.height_px * scale)))

        results: dict[str, dict[str, Any]] = {}
        for clip in plan.clips:
            if clip.media_kind != "programmatic":
                continue
            seg_duration_sec = (clip.output_end_ms - clip.output_start_ms) / 1000.0
            duration_frames = max(1, int(round(seg_duration_sec * plan.fps)))
            preview_frame = resolve_preview_frame(
                duration_frames=duration_frames,
                preview_frame=clip.preview_frame,
                block_template=clip.block_template,
            )
            html, local_roots = self._resolve_programmatic_html(
                clip,
                asset_paths,
                width=target_w,
                height=target_h,
                fps=plan.fps,
                duration_frames=duration_frames,
            )
            still_path = output_dir / f"{plan.output_id}_{clip.clip_id}_still.png"
            render_html_still(
                html,
                still_path,
                frame=preview_frame,
                width=target_w,
                height=target_h,
                fps=plan.fps,
                props=clip.props,
                allowed_local_roots=local_roots,
                timeout_seconds=self.settings.subprocess_timeout_sec,
            )
            audit = audit_html_frames(
                html,
                frames=sorted({0, preview_frame, max(0, duration_frames - 1)}),
                width=target_w,
                height=target_h,
                fps=plan.fps,
                props=clip.props,
                allowed_local_roots=local_roots,
                timeout_seconds=self.settings.subprocess_timeout_sec,
            )
            results[clip.clip_id] = {
                "still_path": still_path,
                "preview_frame": preview_frame,
                "duration_frames": duration_frames,
                "audit": audit,
            }
        return results

    def render(
        self,
        *,
        plan: VideoOutputPlan,
        asset_paths: dict[str, Path],
        attempt_dir: Path,
        stage: str,  # "preview" | "final"
        synthesized_audio_paths: dict[str, Path] | None = None,
    ) -> VideoRenderResult:
        attempt_dir.mkdir(parents=True, exist_ok=True)
        work_dir = attempt_dir / "work"
        work_dir.mkdir(parents=True, exist_ok=True)

        scale = self.settings.preview_scale_factor if stage == "preview" else 1.0
        target_w = _even(int(round(plan.width_px * scale)))
        target_h = _even(int(round(plan.height_px * scale)))
        preset = "ultrafast" if stage == "preview" else "medium"
        crf = 28 if stage == "preview" else 20

        segment_paths: list[Path] = []
        used_asset_ids: list[str] = []
        layout_stills: dict[str, Path] = {}
        programmatic_audits: dict[str, dict[str, Any]] = {}
        clip_cache_hits = 0

        # 1. Prepare each clip (with clip-level ContentCache reuse)
        for idx, clip in enumerate(plan.clips):
            seg_duration_sec = (clip.output_end_ms - clip.output_start_ms) / 1000.0
            seg_path = work_dir / f"seg_{idx:03d}.mp4"

            if clip.media_kind == "programmatic":
                if clip.html_asset_id and clip.html_asset_id not in used_asset_ids:
                    used_asset_ids.append(clip.html_asset_id)
                duration_frames = max(1, int(round(seg_duration_sec * plan.fps)))
                preview_frame = resolve_preview_frame(
                    duration_frames=duration_frames,
                    preview_frame=clip.preview_frame,
                    block_template=clip.block_template,
                )
                html, local_roots = self._resolve_programmatic_html(
                    clip,
                    asset_paths,
                    width=target_w,
                    height=target_h,
                    fps=plan.fps,
                    duration_frames=duration_frames,
                )
                ckey = cache_key(
                    "video_clip_programmatic",
                    {
                        "tool": self.TOOL_VERSION,
                        "media_kind": "programmatic",
                        "html_hash": _sha256_text(html),
                        "props": clip.props,
                        "theme_id": clip.theme_id,
                        "camera_keyframes": [kf.model_dump(mode="json") for kf in clip.camera_keyframes],
                        "width": target_w,
                        "height": target_h,
                        "fps": plan.fps,
                        "duration_frames": duration_frames,
                        "stage": stage,
                        "crf": crf,
                        "preset": preset,
                    },
                )
                cached = self.clip_cache.get(ckey)
                if cached is not None and Path(cached["path"]).exists():
                    shutil.copy2(cached["path"], seg_path)
                    clip_cache_hits += 1
                    meta = cached.get("metadata") or {}
                    if "audit" in meta:
                        programmatic_audits[clip.clip_id] = meta["audit"]
                else:
                    render_html_frames(
                        html,
                        seg_path,
                        width=target_w,
                        height=target_h,
                        fps=plan.fps,
                        duration_frames=duration_frames,
                        props=clip.props,
                        crf=crf,
                        preset=preset,
                        block_external_requests=True,
                        allowed_local_roots=local_roots,
                        timeout_seconds=self.settings.subprocess_timeout_sec,
                        ffmpeg_bin=self.settings.ffmpeg_bin,
                    )
                    audit = audit_html_frames(
                        html,
                        frames=sorted({0, preview_frame, max(0, duration_frames - 1)}),
                        width=target_w,
                        height=target_h,
                        fps=plan.fps,
                        props=clip.props,
                        allowed_local_roots=local_roots,
                        timeout_seconds=self.settings.subprocess_timeout_sec,
                    )
                    programmatic_audits[clip.clip_id] = audit
                    self.clip_cache.put(ckey, seg_path, metadata={"audit": audit})

                still_path = attempt_dir / f"{plan.output_id}_{stage}_{clip.clip_id}_still.png"
                render_html_still(
                    html,
                    still_path,
                    frame=preview_frame,
                    width=target_w,
                    height=target_h,
                    fps=plan.fps,
                    props=clip.props,
                    allowed_local_roots=local_roots,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                )
                layout_stills[clip.clip_id] = still_path
                segment_paths.append(seg_path)
                continue

            assert clip.asset_id is not None
            src_path = asset_paths.get(clip.asset_id)
            if src_path is None or not src_path.exists():
                raise MakerError(
                    "missing_clip_asset",
                    f"Clip '{clip.clip_id}' references missing asset '{clip.asset_id}'",
                    status_code=422,
                )
            if clip.asset_id not in used_asset_ids:
                used_asset_ids.append(clip.asset_id)

            ckey = cache_key(
                "video_clip_media",
                {
                    "tool": self.TOOL_VERSION,
                    "media_kind": clip.media_kind,
                    "src_fp": _file_fingerprint(src_path),
                    "source_start_ms": clip.source_start_ms,
                    "source_end_ms": clip.source_end_ms,
                    "duration_sec": round(seg_duration_sec, 4),
                    "width": target_w,
                    "height": target_h,
                    "fps": plan.fps,
                    "image_motion": plan.image_motion if clip.media_kind == "image" else None,
                    "crop": clip.crop.model_dump(mode="json"),
                    "stage": stage,
                    "crf": crf,
                    "preset": preset,
                },
            )
            cached = self.clip_cache.get(ckey)
            if cached is not None and Path(cached["path"]).exists():
                shutil.copy2(cached["path"], seg_path)
                clip_cache_hits += 1
                segment_paths.append(seg_path)
                continue

            if clip.media_kind == "image":
                if plan.image_motion != "static":
                    render_motion_image_clip(
                        src_path,
                        seg_path,
                        duration_sec=seg_duration_sec,
                        width=target_w,
                        height=target_h,
                        fps=plan.fps,
                        motion=plan.image_motion,
                        focus=(clip.crop.focus_x, clip.crop.focus_y),
                        crf=crf,
                        preset=preset,
                        timeout_seconds=self.settings.subprocess_timeout_sec,
                        ffmpeg_bin=self.settings.ffmpeg_bin,
                    )
                else:
                    # Use libs.image_kit.plan_image_fit when a non-default focus is requested;
                    # then delegate still-to-video rendering to libs.media_kit.render_image_clip.
                    img_input = src_path
                    if (clip.crop.focus_x, clip.crop.focus_y) != (0.5, 0.5):
                        prepared_img = work_dir / f"img_{idx:03d}.png"
                        with Image.open(src_path) as im:
                            rgb = im.convert("RGB")
                            fit = plan_image_fit(
                                rgb.size,
                                (target_w, target_h),
                                mode=clip.crop.mode,
                                focus=(clip.crop.focus_x, clip.crop.focus_y),
                                alignment=2,
                            )
                            cropped = rgb.crop(fit["source_box"]).resize(fit["resized_size"], Image.Resampling.LANCZOS)
                            canvas = Image.new("RGB", (target_w, target_h), (0, 0, 0))
                            canvas.paste(cropped, fit["offset"])
                            canvas.save(prepared_img, format="PNG")
                        img_input = prepared_img

                    render_image_clip(
                        img_input,
                        seg_path,
                        duration_sec=seg_duration_sec,
                        width=target_w,
                        height=target_h,
                        fps=plan.fps,
                        fit_mode=clip.crop.mode,
                        crf=crf,
                        preset=preset,
                        timeout_seconds=self.settings.subprocess_timeout_sec,
                        ffmpeg_bin=self.settings.ffmpeg_bin,
                    )
            else:
                trim_media(
                    src_path,
                    seg_path,
                    start_sec=clip.source_start_ms / 1000.0,
                    end_sec=clip.source_end_ms / 1000.0,
                    reencode=True,
                    fps=plan.fps,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )

            self.clip_cache.put(ckey, seg_path)
            segment_paths.append(seg_path)

        # 2. Determine whether to preserve clip source audio (when no separate voiceover/BGM tracks exist)
        total_duration_sec = plan.planned_duration_ms / 1000.0
        libs_tracks: list[AudioTrack] = []
        voice_idx: int | None = None
        bgm_idx: int | None = None

        for tr in plan.audio_tracks:
            audio_file: Path | None = None
            if tr.role == "synthesized_tts":
                if synthesized_audio_paths and tr.track_id in synthesized_audio_paths:
                    audio_file = synthesized_audio_paths[tr.track_id]
            elif tr.asset_id:
                audio_file = asset_paths.get(tr.asset_id)
                if tr.asset_id not in used_asset_ids:
                    used_asset_ids.append(tr.asset_id)

            if audio_file and audio_file.exists():
                track_index = len(libs_tracks)
                libs_tracks.append(
                    AudioTrack(
                        path=audio_file,
                        start_sec=tr.start_ms / 1000.0,
                        gain=tr.gain,
                        loop=tr.loop,
                    )
                )
                if tr.role in {"voiceover", "synthesized_tts"} and voice_idx is None:
                    voice_idx = track_index
                elif tr.role == "bgm" and bgm_idx is None:
                    bgm_idx = track_index

        keep_clip_audio = (not libs_tracks) and any(c.keep_source_audio for c in plan.clips)

        # 3. Unify geometry/fps and concatenate all clips (with optional xfade transitions via libs.motion_kit)
        joined_video_path = work_dir / "video_joined.mp4"
        if plan.transition and len(segment_paths) > 1:
            concatenate_with_transitions(
                segment_paths,
                joined_video_path,
                width=target_w,
                height=target_h,
                fps=plan.fps,
                transition=plan.transition,
                transition_sec=plan.transition_sec,
                fit_mode="cover",
                audio_mode="keep" if keep_clip_audio else "drop",
                crf=crf,
                preset=preset,
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
                ffprobe_bin=self.settings.ffprobe_bin,
            )
        else:
            concatenate_videos(
                segment_paths,
                joined_video_path,
                width=target_w,
                height=target_h,
                fps=plan.fps,
                fit_mode="cover",
                audio_mode="keep" if keep_clip_audio else "drop",
                crf=crf,
                preset=preset,
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
                ffprobe_bin=self.settings.ffprobe_bin,
            )

        # 4. Write SRT subtitles via libs.media_kit
        srt_path = attempt_dir / f"{plan.output_id}_{stage}.srt"
        merged_cues = merge_subtitle_cues(
            [
                {"start_sec": s.start_ms / 1000.0, "end_sec": s.end_ms / 1000.0, "text": s.text}
                for s in plan.subtitles
            ],
            total_duration_sec=total_duration_sec,
        )
        if merged_cues:
            write_srt(merged_cues, srt_path)
        else:
            srt_path.write_text("", encoding="utf-8")

        # 5. Finalize audio & mux into H.264/AAC MP4
        mp4_path = attempt_dir / f"{plan.output_id}_{stage}.mp4"
        if keep_clip_audio:
            if stage == "final":
                normalize_audio_loudness(
                    joined_video_path,
                    mp4_path,
                    target_lufs=plan.target_lufs,
                    sample_rate=48000,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )
            else:
                joined_video_path.replace(mp4_path)
        else:
            final_audio_path: Path | None = None
            if libs_tracks:
                mixed_wav = work_dir / "mixed.wav"
                ducking = (
                    AudioDucking(background_track=bgm_idx, trigger_track=voice_idx)
                    if (voice_idx is not None and bgm_idx is not None)
                    else None
                )
                mix_audio_tracks(
                    libs_tracks,
                    mixed_wav,
                    duration_sec=total_duration_sec,
                    sample_rate=48000,
                    channels=2,
                    ducking=ducking,
                    fade_out_sec=min(0.4, total_duration_sec * 0.1),
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )
                if stage == "final":
                    norm_m4a = work_dir / "audio_norm.m4a"
                    normalize_audio_loudness(
                        mixed_wav,
                        norm_m4a,
                        target_lufs=plan.target_lufs,
                        sample_rate=48000,
                        timeout_seconds=self.settings.subprocess_timeout_sec,
                        ffmpeg_bin=self.settings.ffmpeg_bin,
                    )
                    final_audio_path = norm_m4a
                else:
                    final_audio_path = mixed_wav

            mux_video_audio(
                joined_video_path,
                final_audio_path,
                mp4_path,
                mismatch_policy="pad_audio",
                audio_bitrate="192k",
                sample_rate=48000,
                channels=2,
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
                ffprobe_bin=self.settings.ffprobe_bin,
            )

        # 5b. Optional styled ASS generation & subtitle burn-in via libs.motion_kit
        ass_path: Path | None = None
        burn_subtitles_applied = False
        burn_subtitles_warning: str | None = None
        if plan.burn_subtitles and merged_cues:
            ass_path = attempt_dir / f"{plan.output_id}_{stage}.ass"
            pages = [
                {"text": c["text"], "start_sec": c["start_sec"], "end_sec": c["end_sec"]}
                for c in merged_cues
            ]
            write_styled_ass(
                pages,
                ass_path,
                width=target_w,
                height=target_h,
                preset=plan.subtitle_preset,
            )
            burned_mp4 = work_dir / f"{plan.output_id}_{stage}_burned.mp4"
            try:
                motion_burn_subtitles(
                    mp4_path,
                    ass_path,
                    burned_mp4,
                    crf=crf,
                    preset=preset,
                    timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,
                )
                burned_mp4.replace(mp4_path)
                burn_subtitles_applied = True
            except SourceUnavailableError as exc:
                burn_subtitles_warning = str(exc)

        # 6. Generate cover PNG (extract_frame from rendered video or crop cover_asset_id)
        cover_path = attempt_dir / f"{plan.output_id}_{stage}_cover.png"
        self._render_cover(
            plan=plan,
            mp4_path=mp4_path,
            asset_paths=asset_paths,
            target_w=target_w,
            target_h=target_h,
            cover_path=cover_path,
            work_dir=work_dir,
        )

        # 6b. Generate visual review contact sheet grid via libs.motion_kit.render_contact_sheet
        contact_sheet_path: Path | None = None
        if plan.generate_contact_sheet:
            cs_path = attempt_dir / f"{plan.output_id}_{stage}_contact_sheet.png"
            render_contact_sheet(
                mp4_path,
                cs_path,
                cols=3,
                rows=2,
                thumb_width=320,
                annotate=True,
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
                ffprobe_bin=self.settings.ffprobe_bin,
            )
            contact_sheet_path = cs_path

        # 7. Write editable timeline JSON via libs.core.write_json
        timeline_path = attempt_dir / f"{plan.output_id}_{stage}_timeline.json"
        write_json(timeline_path, plan.model_dump(mode="json"))

        return VideoRenderResult(
            mp4_path=mp4_path,
            cover_path=cover_path,
            srt_path=srt_path,
            timeline_path=timeline_path,
            width_px=target_w,
            height_px=target_h,
            contact_sheet_path=contact_sheet_path,
            ass_path=ass_path,
            layout_stills=layout_stills,
            programmatic_audits=programmatic_audits,
            clip_cache_hits=clip_cache_hits,
            source_asset_ids=used_asset_ids,
            metadata={
                "stage": stage,
                "fps": plan.fps,
                "clip_count": len(plan.clips),
                "clip_cache_hits": clip_cache_hits,
                "programmatic_clip_count": sum(1 for c in plan.clips if c.media_kind == "programmatic"),
                "transition": plan.transition,
                "image_motion": plan.image_motion,
                "burn_subtitles": plan.burn_subtitles,
                "burn_subtitles_applied": burn_subtitles_applied,
                "burn_subtitles_warning": burn_subtitles_warning,
            },
        )

    def _render_cover(
        self,
        *,
        plan: VideoOutputPlan,
        mp4_path: Path,
        asset_paths: dict[str, Path],
        target_w: int,
        target_h: int,
        cover_path: Path,
        work_dir: Path,
    ) -> None:
        raw_cover = work_dir / "cover_raw.png"
        cover_asset = asset_paths.get(plan.cover_asset_id) if plan.cover_asset_id else None
        if cover_asset and cover_asset.exists():
            try:
                with Image.open(cover_asset) as im:
                    rgb = im.convert("RGB")
                    fit = plan_image_fit(rgb.size, (target_w, target_h), mode="cover", alignment=2)
                    cropped = rgb.crop(fit["source_box"]).resize(fit["resized_size"], Image.Resampling.LANCZOS)
                    canvas = Image.new("RGB", (target_w, target_h), (0, 0, 0))
                    canvas.paste(cropped, fit["offset"])
                    canvas.save(raw_cover, format="PNG")
            except Exception:
                extract_frame(mp4_path, 0.2, raw_cover, width=target_w, ffmpeg_bin=self.settings.ffmpeg_bin)
        else:
            extract_frame(mp4_path, 0.2, raw_cover, width=target_w, ffmpeg_bin=self.settings.ffmpeg_bin)

        with Image.open(raw_cover) as base:
            img = base.convert("RGBA")
            if img.size != (target_w, target_h):
                fit = plan_image_fit(img.size, (target_w, target_h), mode="cover", alignment=2)
                cropped = img.crop(fit["source_box"]).resize(fit["resized_size"], Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 255))
                canvas.paste(cropped, fit["offset"])
                img = canvas

            if plan.cover_title:
                overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
                draw = ImageDraw.Draw(overlay)
                band_h = max(80, int(target_h * 0.16))
                band_y = target_h - band_h - int(target_h * 0.08)
                draw.rectangle([0, band_y, target_w, band_y + band_h], fill=(15, 23, 42, 185))
                font_path = _find_system_font()
                if font_path:
                    box_w = max(100, target_w - 80)
                    box_h = max(40, band_h - 32)
                    tfit = fit_text_in_box(
                        plan.cover_title,
                        font_path,
                        (box_w, box_h),
                        min_size=14,
                        max_size=max(24, int(target_w * 0.065)),
                    )
                    font = ImageFont.truetype(font_path, tfit["font_size"])
                else:
                    font = ImageFont.load_default()
                draw.text((40, band_y + 18), plan.cover_title, fill=(255, 255, 255, 255), font=font)
                img = Image.alpha_composite(img, overlay)

            img.convert("RGB").save(cover_path, format="PNG")
