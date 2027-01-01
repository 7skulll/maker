"""Pure-hardware GPU/CPU render engine for Maker2 (NVENC + lossless qtrle alpha + multi-process sharding + act cache)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from libs.core import ContentCache, cache_key
from libs.media_kit import (
    build_video_encode_args,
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
    render_html_frames,
    render_motion_image_clip,
)

from maker.maker1.bundler import is_three_act
from maker.maker2 import blender_jobs
from maker.maker2.video import video_base, check_frames
from maker.maker2.config import Maker2Settings
from maker.protocol.render_bundle import ActRenderSpec, RenderManifest
from maker.renderers.three_runtime import BUNDLE_VENDOR_REL, merge_three_props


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

    ENGINE_VERSION = "maker2-hw-engine/1.2-three"

    def __init__(self, settings: Maker2Settings) -> None:
        self.settings = settings
        self.settings.ensure_dirs()
        self.act_cache = ContentCache(settings.cache_dir, max_total_bytes=settings.max_cache_bytes)
        self._cache_lock = threading.Lock()
        self._three_gpu_sem = threading.Semaphore(max(1, int(settings.three_parallel_acts)))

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

    def _render_plate_base(
        self,
        *,
        act: ActRenderSpec,
        bundle_dir: Path,
        plate_file: Path | None,
        sec_plate_file: Path | None,
        work_dir: Path,
        width: int,
        height: int,
        fps: int,
        dur_sec: float,
        crf: int,
        preset: str,
        encoder: str,
    ) -> Path:
        """Render the Ken-Burns plate base clip(s) for a hybrid_overlay act."""
        base_mp4 = work_dir / f"base_{act.act_id}.mp4"
        if act.video_clips:
            return video_base(bundle_dir, act, base_mp4, width, height, fps, encoder, crf, preset, self.settings)
        assert plate_file is not None
        common = dict(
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
        if sec_plate_file is not None and act.secondary_plate_cut_sec is not None:
            xf = act.secondary_plate_xfade_sec
            cut = min(dur_sec - 0.5, max(0.5, act.secondary_plate_cut_sec))
            base_a = work_dir / f"base_{act.act_id}_a.mp4"
            base_b = work_dir / f"base_{act.act_id}_b.mp4"
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="maker2-plate") as pool:
                fa = pool.submit(
                    render_motion_image_clip,
                    plate_file,
                    base_a,
                    duration_sec=cut + xf * 0.5,
                    **common,
                )
                fb = pool.submit(
                    render_motion_image_clip,
                    sec_plate_file,
                    base_b,
                    duration_sec=max(0.5, (dur_sec - cut) + xf * 0.5),
                    **common,
                )
                fa.result()
                fb.result()
            try:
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
            finally:
                base_a.unlink(missing_ok=True)
                base_b.unlink(missing_ok=True)
        else:
            render_motion_image_clip(plate_file, base_mp4, duration_sec=dur_sec, **common)
        return base_mp4

    def _concat_copy(self, inputs: list[Path], output: Path, work_dir: Path) -> bool:
        """Stream-copy concatenate homogeneous MP4 segments via concat demuxer (no re-encode)."""
        list_file = work_dir / f"{output.stem}_concat_list.txt"
        lines = []
        for p in inputs:
            escaped = str(Path(p).resolve()).replace("\\", "/").replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp = output.with_name(f"{output.stem}_copy_tmp.mp4")
        cmd = [
            self.settings.ffmpeg_bin,
            "-y", "-v", "error",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-an", "-c", "copy", "-movflags", "+faststart",
            str(tmp),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=self.settings.subprocess_timeout_sec,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            tmp.unlink(missing_ok=True)
            return False
        if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            return False
        os.replace(tmp, output)
        return True

    def _concat_reencode(
        self,
        inputs: list[Path],
        output: Path,
        *,
        width: int,
        height: int,
        fps: int,
        encoder: str,
        crf: int,
        preset: str,
    ) -> None:
        """Re-encode fallback for heterogeneous hard-cut segments using the configured encoder (NVENC)."""
        tmp = output.with_name(f"{output.stem}_enc_tmp.mp4")
        filters: list[str] = []
        labels: list[str] = []
        for idx, _p in enumerate(inputs):
            filters.append(
                f"[{idx}:v:0]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},fps={fps},format=yuv420p,setsar=1,setpts=PTS-STARTPTS[v{idx}]"
            )
            labels.append(f"[v{idx}]")
        filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0[video]")
        v_args = build_video_encode_args(
            encoder=encoder,
            crf=crf,
            preset=preset,
            pix_fmt="yuv420p",
            color_bt709=True,
            ffmpeg_bin=self.settings.ffmpeg_bin,
        )
        cmd: list[str] = [self.settings.ffmpeg_bin, "-y", "-v", "error"]
        for p in inputs:
            cmd.extend(["-i", str(p)])
        cmd.extend(
            [
                "-filter_complex", ";".join(filters),
                "-map", "[video]", "-an",
                *v_args,
                "-movflags", "+faststart",
                str(tmp),
            ]
        )
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=self.settings.subprocess_timeout_sec,
                check=False,
            )
            if proc.returncode != 0 or not tmp.exists():
                err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()[-600:]
                raise RuntimeError(f"maker2 concat re-encode failed: {err}")
            os.replace(tmp, output)
        finally:
            tmp.unlink(missing_ok=True)

    def _concat_hard_cut_groups(
        self,
        group_files: list[Path],
        output: Path,
        *,
        work_dir: Path,
        width: int,
        height: int,
        fps: int,
        encoder: str,
        crf: int,
        preset: str,
    ) -> str:
        """Try stream-copy concat first; fall back to encoder-accelerated re-encode."""
        if self.settings.fast_concat and self._concat_copy(group_files, output, work_dir):
            return "copy"
        self._concat_reencode(
            group_files,
            output,
            width=width,
            height=height,
            fps=fps,
            encoder=encoder,
            crf=crf,
            preset=preset,
        )
        return "reencode"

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
        render_mode: str = "final",
        frozen_scene: dict | None = None,
        encoder: str,
        alpha_codec: str,
        crf: int,
        preset: str,
        workers: int,
    ) -> tuple[Path, bool]:
        html_file = bundle_dir / act.html_path
        plate_file = (bundle_dir / act.plate_path) if act.plate_path else None
        sec_plate_file = (bundle_dir / act.secondary_plate_path) if act.secondary_plate_path else None
        use_three = is_three_act(act, html_file)

        if use_three:
            webgl_enabled = True
            webgl_backend = self.settings.three_webgl_backend or (
                "hardware" if self.settings.gpu_browser else "auto"
            )
            quality_tier = "preview" if render_mode == "preview" else "final"
            overrides = act.three_quality.model_dump(exclude_none=True) if act.three_quality else None
            effective_props = merge_three_props(act.props, tier=quality_tier, overrides=overrides)
            act_workers = min(workers, max(1, int(self.settings.three_max_workers)))
        else:
            webgl_enabled = bool(act.webgl) if act.webgl is not None else self.settings.gpu_browser
            webgl_backend = "hardware" if self.settings.gpu_browser else "auto"
            effective_props = act.props
            act_workers = workers

        dep_hashes: dict[str, str] = {}
        for rel in act.extra_assets:
            dep_path = bundle_dir / rel
            if dep_path.is_file():
                dep_hashes[rel] = _sha256_file(dep_path)
        vendor_path = bundle_dir / BUNDLE_VENDOR_REL
        if use_three and vendor_path.is_file() and BUNDLE_VENDOR_REL not in dep_hashes:
            dep_hashes[BUNDLE_VENDOR_REL] = _sha256_file(vendor_path)

        ckey = cache_key(
            "maker2_act",
            {
                "v": self.ENGINE_VERSION,
                **({"blender": frozen_scene, "tier":render_mode} if frozen_scene else {}),
                **({"video_v1": [c.model_dump() for c in act.video_clips]} if act.video_clips else {}),
                "act_id": act.act_id,
                "mode": act.mode,
                "use_three": use_three,
                "webgl": webgl_enabled,
                "webgl_backend": webgl_backend,
                "html_sha": _sha256_file(html_file),
                "dep_hashes": dep_hashes,
                "plate_sha": _sha256_file(plate_file) if plate_file else None,
                "sec_plate_sha": _sha256_file(sec_plate_file) if sec_plate_file else None,
                "plate_motion": act.plate_motion,
                "plate_scales": [act.plate_start_scale, act.plate_end_scale, list(act.plate_focus)],
                "sec_cut": [act.secondary_plate_cut_sec, act.secondary_plate_xfade_sec],
                "props": effective_props,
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
        with self._cache_lock:
            cached = self.act_cache.get(ckey)
            if cached is not None and Path(cached["path"]).exists():
                shutil.copy2(cached["path"], act_out)
                return act_out, True

        def _render_html_guarded(out_path: Path, *, transparent: bool) -> None:
            kwargs: dict[str, Any] = dict(
                width=width,
                height=height,
                fps=fps,
                duration_frames=duration_frames,
                props=effective_props,
                transparent=transparent,
                crf=crf,
                preset=preset,
                workers=act_workers,
                webgl=webgl_enabled,
                webgl_backend=webgl_backend,
                block_external_requests=True,
                allowed_local_roots=[bundle_dir],
                timeout_seconds=self.settings.subprocess_timeout_sec,
                ffmpeg_bin=self.settings.ffmpeg_bin,
            )
            if transparent:
                kwargs["alpha_codec"] = alpha_codec
            else:
                kwargs["encoder"] = encoder

            if use_three:
                with self._three_gpu_sem:
                    render_html_frames(html_file, out_path, **kwargs)
            else:
                render_html_frames(html_file, out_path, **kwargs)

        if act.blender_scene:
            if not frozen_scene:
                raise ValueError("Blender scene must be frozen")
            base=work_dir/f"base_{act.act_id}.mp4"
            layer=work_dir/f"blender_{act.act_id}.mov"
            try:
                _render_html_guarded(base,transparent=False)
                blender_jobs.render_layer(self.settings,frozen_scene,work_dir,width,height,
                                          fps,duration_frames,render_mode,layer)
                overlay_visual_layer(base,layer,act_out,x=0,y=0,opacity=1.0,crf=crf,preset=preset,
                    encoder=encoder,timeout_seconds=self.settings.subprocess_timeout_sec,
                    ffmpeg_bin=self.settings.ffmpeg_bin,ffprobe_bin=self.settings.ffprobe_bin)
                check_frames(act_out,duration_frames,self.settings)
            finally:
                base.unlink(missing_ok=True)
                layer.unlink(missing_ok=True)
        elif act.mode == "opaque_html":
            _render_html_guarded(act_out, transparent=False)
        else:
            dur_sec = duration_frames / float(fps)
            base_mp4 = work_dir / f"base_{act.act_id}.mp4"
            ext_map = {"qtrle": ".mov", "ffv1": ".mkv", "vp9": ".webm"}
            ov_path = work_dir / f"ov_{act.act_id}{ext_map.get(alpha_codec, '.mov')}"
            plate_kwargs = dict(
                act=act,
                bundle_dir=bundle_dir,
                plate_file=plate_file,
                sec_plate_file=sec_plate_file,
                work_dir=work_dir,
                width=width,
                height=height,
                fps=fps,
                dur_sec=dur_sec,
                crf=crf,
                preset=preset,
                encoder=encoder,
            )
            plate_executor: ThreadPoolExecutor | None = None
            plate_future = None
            if self.settings.overlap_hybrid:
                # Plate Ken-Burns clip and transparent HTML overlay are independent: render concurrently.
                plate_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"maker2-plate-{act.act_id}")
                plate_future = plate_executor.submit(self._render_plate_base, **plate_kwargs)
            else:
                self._render_plate_base(**plate_kwargs)
            try:
                _render_html_guarded(ov_path, transparent=True)
                if plate_future is not None:
                    plate_future.result()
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
                if plate_executor is not None:
                    plate_executor.shutdown(wait=True)
                    if plate_future is not None:
                        plate_future.exception()
                # Immediately reclaim large lossless alpha intermediate & base plate video
                ov_path.unlink(missing_ok=True)
                base_mp4.unlink(missing_ok=True)

        if act.video_clips:
            check_frames(act_out, duration_frames, self.settings)
        with self._cache_lock:
            self.act_cache.put(ckey, act_out)
        return act_out, False

    def _probe_duration(self, video_path: Path) -> float:
        cmd = [
            self.settings.ffprobe_bin,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        try:
            return float((proc.stdout or "").strip())
        except ValueError:
            return 0.0

    def _render_contact_sheet_fast(
        self,
        video_path: Path,
        output_path: Path,
        *,
        cols: int,
        rows: int,
        thumb_width: int,
        annotate: bool = True,
        timeout_seconds: float = 300.0,
    ) -> dict[str, Any]:
        """Contact sheet with parallel frame extraction (libs extracts all frames sequentially)."""
        import tempfile
        from PIL import Image, ImageDraw

        dur = self._probe_duration(video_path)
        count = cols * rows
        if count <= 1:
            sample_ts = [max(0.0, dur * 0.5)]
        else:
            step = dur / (count + 1)
            sample_ts = [round(step * (i + 1), 3) for i in range(count)]
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="contact_sheet_") as td:
            td_path = Path(td)

            def _extract(item: tuple[int, float]) -> tuple[float, Any]:
                idx, ts = item
                frame_p = td_path / f"f_{idx:03d}.png"
                cmd = [
                    self.settings.ffmpeg_bin, "-y", "-v", "error",
                    "-ss", f"{ts:.3f}", "-i", str(video_path),
                    "-frames:v", "1", "-vf", f"scale={thumb_width}:-2",
                    str(frame_p),
                ]
                proc = subprocess.run(cmd, capture_output=True, timeout=timeout_seconds, check=False)
                if proc.returncode != 0 or not frame_p.exists():
                    raise RuntimeError(f"contact sheet frame extraction failed at {ts:.2f}s")
                with Image.open(frame_p) as im:
                    return ts, im.convert("RGB").copy()

            with ThreadPoolExecutor(
                max_workers=min(8, max(1, len(sample_ts))), thread_name_prefix="maker2-sheet"
            ) as pool:
                thumbs = list(pool.map(_extract, enumerate(sample_ts)))

        cell_w, cell_h = thumbs[0][1].size
        pad = 8
        sheet_w = cols * cell_w + (cols + 1) * pad
        sheet_h = rows * cell_h + (rows + 1) * pad
        canvas = Image.new("RGB", (sheet_w, sheet_h), (18, 18, 22))
        draw = ImageDraw.Draw(canvas)
        for idx, (ts, im) in enumerate(thumbs):
            r = idx // cols
            c = idx % cols
            x0 = pad + c * (cell_w + pad)
            y0 = pad + r * (cell_h + pad)
            if im.size != (cell_w, cell_h):
                im = im.resize((cell_w, cell_h))
            canvas.paste(im, (x0, y0))
            if annotate:
                label = f"#{idx + 1} {ts:.2f}s"
                draw.rectangle([x0 + 4, y0 + 4, x0 + 4 + len(label) * 7 + 8, y0 + 22], fill=(0, 0, 0))
                draw.text((x0 + 8, y0 + 6), label, fill=(255, 220, 60))
        tmp = out.with_name(f"{out.stem}_tmp.png")
        try:
            canvas.save(tmp, format="PNG")
            os.replace(tmp, out)
        finally:
            tmp.unlink(missing_ok=True)
        return {"path": str(out), "count": len(thumbs), "timestamps": sample_ts}

    def execute_bundle(
        self,
        bundle_dir: Path,
        output_dir: Path,
        *,
        render_mode_override: str | None = None,
        encoder_override: str | None = None,
        workers_override: int | None = None,
        export_acts: bool | None = None,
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
        if manifest.schema_version == 2 or any(a.blender_scene for a in manifest.acts):
            from maker.maker1.bundler import validate_bundle_files
            missing = validate_bundle_files(bundle_dir, manifest)
            if missing:
                raise FileNotFoundError(f"Missing files: {missing}")
        mode = render_mode_override or manifest.render_mode
        if (manifest.schema_version == 2 or any(a.blender_scene for a in manifest.acts)) and mode == "final" and manifest.render_mode != "final":
            raise ValueError("Compile an approved final edit first")
        frozen = blender_jobs.prepare(self.settings, manifest, output_dir)
        requested_enc = encoder_override or manifest.encoder or self.settings.default_encoder
        encoder, encoder_codec = self._resolve_encoder(requested_enc)
        alpha_codec = manifest.alpha_codec or self.settings.default_alpha_codec
        if workers_override:
            workers = workers_override
        else:
            # Auto-boost manifest shard count up to the local hardware budget (capped by worker_budget).
            workers = max(manifest.workers or 1, self.settings.default_workers)
            workers = min(workers, max(1, int(self.settings.worker_budget)))

        if mode == "preview":
            width = _even(manifest.width // 2)
            height = _even(manifest.height // 2)
            fps = manifest.fps if frozen or manifest.schema_version == 2 else min(15, manifest.fps)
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

        # 1. Render all acts (bounded concurrency, each with its own ContentCache entry)
        total_acts = len(manifest.acts)
        budget = max(1, int(self.settings.worker_budget))
        parallel = min(max(1, int(self.settings.parallel_acts)), total_acts)
        if frozen:
            # Keep Chromium and Cycles from competing for GPU memory across acts.
            parallel = 1
        per_act_workers: list[int] = [workers] * total_acts
        if parallel > 1:
            # Split the manifest's shard budget across concurrent acts so the total number of
            # Chromium processes and NVENC encoder sessions stays bounded (consumer drivers cap
            # concurrent NVENC sessions; this mirrors bounded-concurrency frame renderers).
            parallel = min(parallel, max(1, workers // 2))
            base_w, rem = divmod(workers, parallel)
            per_act_workers = [base_w + (1 if (i % parallel) < rem else 0) for i in range(total_acts)]
            per_act_workers = [max(1, w) for w in per_act_workers]
        cache_hits = 0
        act_timings: dict[str, float] = {}
        t_acts = time.time()
        _report("rendering_acts", 0.0, manifest.acts[0].act_id, cache_hits)

        def _run_act(idx: int, act: ActRenderSpec) -> tuple[int, str, Path, bool, float]:
            st = time.time()
            scaled_frames = max(1, int(round(act.duration_frames * fps_ratio)))
            vid_path, hit = self._render_single_act(
                act=act,
                bundle_dir=bundle_dir,
                work_dir=work_dir,
                width=width,
                height=height,
                fps=fps,
                duration_frames=scaled_frames,
                render_mode=mode,
                encoder=encoder,
                alpha_codec=alpha_codec,
                crf=crf,
                preset=preset,
                workers=per_act_workers[idx],
                frozen_scene=frozen.get(act.act_id),
            )
            return idx, act.act_id, vid_path, hit, round(time.time() - st, 2)

        act_results: dict[int, Path] = {}
        if parallel <= 1 or total_acts <= 1:
            for idx, act in enumerate(manifest.acts):
                ridx, act_id, vid_path, hit, sec = _run_act(idx, act)
                act_results[ridx] = vid_path
                act_timings[act_id] = sec
                if hit:
                    cache_hits += 1
                _report("rendering_acts", round(((idx + 1) / total_acts) * 72.0, 1), act_id, cache_hits)
        else:
            with ThreadPoolExecutor(max_workers=parallel, thread_name_prefix="maker2-act") as pool:
                futures = [pool.submit(_run_act, idx, act) for idx, act in enumerate(manifest.acts)]
                completed = 0
                for fut in as_completed(futures):
                    ridx, act_id, vid_path, hit, sec = fut.result()
                    act_results[ridx] = vid_path
                    act_timings[act_id] = sec
                    if hit:
                        cache_hits += 1
                    completed += 1
                    _report("rendering_acts", round((completed / total_acts) * 72.0, 1), act_id, cache_hits)
        act_videos: list[tuple[ActRenderSpec, Path]] = [
            (act, act_results[i]) for i, act in enumerate(manifest.acts)
        ]
        acts_sec = round(time.time() - t_acts, 2)

        # 2. Stitch acts honoring hard_cut vs fade/dissolve transitions
        _report("stitching", 76.0, None, cache_hits)
        t_stitch = time.time()
        concat_mode = "single"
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
                concat_mode = "single_group"
            else:
                concat_mode = self._concat_hard_cut_groups(
                    group_files,
                    stitched_mp4,
                    work_dir=work_dir,
                    width=width,
                    height=height,
                    fps=fps,
                    encoder=encoder,
                    crf=crf,
                    preset=preset,
                )
        stitch_sec = round(time.time() - t_stitch, 2)

        # 3. Optional unified cinema color grade (NVENC / VideoToolbox accelerated)
        t_grade = time.time()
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
        grade_sec = round(time.time() - t_grade, 2)

        # 4. Audio mux
        _report("muxing", 90.0, None, cache_hits)
        t_mux = time.time()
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
        mux_sec = round(time.time() - t_mux, 2)

        # 5. Subtitles, Contact Sheet, Cover & Verification (independent QA jobs run concurrently)
        _report("verifying", 95.0, None, cache_hits)
        t_verify = time.time()
        srt_path: Path | None = None
        if manifest.subtitles:
            srt_path = output_dir / f"{manifest.job_slug}_{mode}.srt"
            write_srt([c.model_dump() for c in manifest.subtitles], srt_path)

        contact_sheet_path = output_dir / f"{manifest.job_slug}_{mode}_contact_sheet.png"
        thumb_width = min(420, max(160, width // 4))
        has_audio = bool(audio_path and audio_path.exists())
        cover_path = output_dir / f"{manifest.job_slug}_{mode}_cover.png"
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="maker2-qa") as qa_pool:
            fut_sheet = qa_pool.submit(
                self._render_contact_sheet_fast,
                final_mp4,
                contact_sheet_path,
                cols=manifest.contact_sheet_cols,
                rows=manifest.contact_sheet_rows,
                thumb_width=thumb_width,
                annotate=True,
                timeout_seconds=self.settings.subprocess_timeout_sec,
            )
            fut_ver = qa_pool.submit(
                verify_video_output,
                final_mp4,
                expected_width=width,
                expected_height=height,
                expected_pix_fmt="yuv420p",
                require_audio=has_audio,
                ffprobe_bin=self.settings.ffprobe_bin,
            )
            fut_loud = (
                qa_pool.submit(measure_loudness, final_mp4, ffmpeg_bin=self.settings.ffmpeg_bin)
                if has_audio
                else None
            )
            ver = fut_ver.result()
            probe_dur = float((ver.get("probe") or {}).get("duration_sec") or 1.0)
            cover_ts = manifest.cover_time_sec if manifest.cover_time_sec is not None else min(probe_dur * 0.5, max(0.1, probe_dur - 0.2))
            fut_cover = qa_pool.submit(
                extract_frame,
                final_mp4,
                cover_ts,
                cover_path,
                width=width,
                ffmpeg_bin=self.settings.ffmpeg_bin,
            )
            sheet = fut_sheet.result()
            loud = fut_loud.result() if fut_loud is not None else None
            fut_cover.result()
        verify_sec = round(time.time() - t_verify, 2)

        from .motion_scan import scan
        motion_sheet = output_dir / "motion_peaks.jpg"
        scan_start = time.monotonic()
        try:
            motion = scan(bundle_dir, manifest, final_mp4, fps, motion_sheet, self.settings)
        except (OSError, ValueError, KeyError, TypeError, IndexError, ZeroDivisionError,
                subprocess.SubprocessError) as exc:
            # An advisory decode must never turn a completed render into a failed job.
            motion = dict(status="unavailable", reason=str(exc)[:240])
        motion["elapsed_s"] = round(time.monotonic() - scan_start, 3)
        elapsed = round(time.time() - t0, 2)
        three_acts = [a.act_id for a in manifest.acts if is_three_act(a, bundle_dir / a.html_path)]
        three_webgl_backend = self.settings.three_webgl_backend or (
            "hardware" if self.settings.gpu_browser else "auto"
        )
        qa_summary = {
            "ok": bool(ver.get("ok", False)),
            "engine_version": self.ENGINE_VERSION,
            "motion_scan": motion,
            "blender_scenes": frozen,
            "job_slug": manifest.job_slug,
            "render_mode": mode,
            "encoder_used": f"{encoder} ({encoder_codec})",
            "workers": workers,
            "workers_per_act": per_act_workers,
            "parallel_acts": parallel,
            "worker_budget": budget,
            "three_acts": three_acts,
            "three_webgl_backend": three_webgl_backend if three_acts else None,
            "three_max_workers": self.settings.three_max_workers if three_acts else None,
            "three_parallel_acts": self.settings.three_parallel_acts if three_acts else None,
            "concat_mode": concat_mode,
            "alpha_codec": alpha_codec,
            "cache_hits": cache_hits,
            "total_acts": total_acts,
            "elapsed_sec": elapsed,
            "timings": {
                "acts_sec": acts_sec,
                "act_sec": act_timings,
                "stitch_sec": stitch_sec,
                "grade_sec": grade_sec,
                "mux_sec": mux_sec,
                "verify_sec": verify_sec,
            },
            "verify_video_output": ver,
            "contact_sheet_timestamps": (sheet or {}).get("timestamps", []),
            "loudness": loud,
        }
        if frozen or manifest.schema_version == 2:
            expected = sum(a.duration_frames for a in manifest.acts)
            qa_summary["expected_frames"] = expected
            qa_summary["actual_frames"] = check_frames(final_mp4, expected, self.settings)
            qa_summary["fps"] = fps
        qa_report_path = output_dir / "qa_report.json"
        qa_report_path.write_text(json.dumps(qa_summary, ensure_ascii=False, indent=2), encoding="utf-8")

        # Optional: persist per-act rendered MP4s + master audio + acts_manifest.json for downstream Jianying/NLE editing
        do_export_acts = self.settings.export_acts if export_acts is None else bool(export_acts)
        acts_manifest_path: Path | None = None
        exported_audio_path: Path | None = None
        if do_export_acts:
            acts_dir = output_dir / "acts"
            acts_dir.mkdir(parents=True, exist_ok=True)
            if audio_path and audio_path.exists():
                exported_audio_path = output_dir / f"{manifest.job_slug}_{mode}_master{audio_path.suffix}"
                shutil.copy2(audio_path, exported_audio_path)
            act_entries: list[dict[str, Any]] = []
            for idx, (act_spec, act_vid) in enumerate(act_videos, 1):
                scaled_frames = max(1, int(round(act_spec.duration_frames * fps_ratio)))
                dest_act = acts_dir / f"{idx:02d}_{act_spec.act_id}.mp4"
                shutil.copy2(act_vid, dest_act)
                act_entries.append(
                    {
                        "index": idx,
                        "act_id": act_spec.act_id,
                        "duration_frames": scaled_frames,
                        "transition_in": act_spec.transition_in,
                        "transition_sec": act_spec.transition_sec,
                        "video_path": f"acts/{dest_act.name}",
                    }
                )
            acts_manifest = {
                "schema_version": 1,
                "job_slug": manifest.job_slug,
                "render_mode": mode,
                "width": width,
                "height": height,
                "fps": fps,
                "total_frames": sum(item["duration_frames"] for item in act_entries),
                "final_video": final_mp4.name,
                "master_audio": exported_audio_path.name if exported_audio_path else None,
                "subtitles": srt_path.name if srt_path else None,
                "acts": act_entries,
            }
            acts_manifest_path = output_dir / "acts_manifest.json"
            acts_manifest_path.write_text(
                json.dumps(acts_manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        # Cleanup temporary work directory after successful final packaging
        shutil.rmtree(work_dir, ignore_errors=True)
        _report("succeeded", 100.0, None, cache_hits)

        artifacts: dict[str, Path] = {
            "video": final_mp4,
            "contact_sheet": contact_sheet_path,
            "cover": cover_path,
            "qa_report": qa_report_path,
        }
        if motion.get("sheet"):
            artifacts["motion_peaks"] = motion_sheet
        if srt_path is not None:
            artifacts["subtitles"] = srt_path
        if acts_manifest_path is not None:
            artifacts["acts_manifest"] = acts_manifest_path
        if exported_audio_path is not None:
            artifacts["master_audio"] = exported_audio_path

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
