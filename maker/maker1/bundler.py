"""Maker1 Layer 1 bundle auditor and portable Render Bundle packer (for Maker2 server or Windows Agent handoff)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from libs.motion_kit import audit_html_frames, render_html_still

from maker.maker1.action_review import action_review
from maker.protocol.render_bundle import ActRenderSpec, RenderManifest
from maker.protocol.media import check_media, contained, media_paths
from maker.renderers.three_runtime import (
    BUNDLE_VENDOR_REL,
    audit_three_html_frames,
    detect_three_html,
    merge_three_props,
)


def is_three_act(act: ActRenderSpec, html_file: Path) -> bool:
    """Resolve whether an act should execute on the Three.js / WebGL pipeline."""
    if act.renderer == "three":
        return True
    if act.renderer == "html2d":
        return bool(act.webgl)
    if act.webgl is not None:
        return bool(act.webgl)
    return detect_three_html(html_file)


def load_manifest(bundle_dir: Path) -> RenderManifest:
    manifest_path = bundle_dir / "render_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"render_manifest.json not found in {bundle_dir}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return RenderManifest.model_validate(data)


def validate_bundle_files(bundle_dir: Path, manifest: RenderManifest) -> list[str]:
    """Verify every relative file referenced in render_manifest.json exists inside bundle_dir."""
    missing = check_media(bundle_dir, manifest)
    for act in manifest.acts:
        for rel in (act.html_path, act.plate_path, act.secondary_plate_path, *act.extra_assets):
            if rel and not contained(bundle_dir, rel).is_file():
                missing.append(rel)
        html_path = contained(bundle_dir, act.html_path)
        if html_path.is_file() and BUNDLE_VENDOR_REL in html_path.read_text(encoding="utf-8", errors="ignore"):
            if not contained(bundle_dir, BUNDLE_VENDOR_REL).is_file() and BUNDLE_VENDOR_REL not in missing:
                missing.append(BUNDLE_VENDOR_REL)
    if manifest.audio.master_audio_path and not contained(bundle_dir, manifest.audio.master_audio_path).is_file():
        missing.append(manifest.audio.master_audio_path)
    if manifest.color_grade.lut_path and not contained(bundle_dir, manifest.color_grade.lut_path).is_file():
        missing.append(manifest.color_grade.lut_path)
    return missing


def audit_bundle(
    bundle_dir: Path,
    *,
    stills_out_dir: Path | None = None,
    only: set[str] | None = None,
    incremental: bool = False,
    sample_ratios: tuple[float, ...] = (0.0, 0.55, 0.95),
) -> dict[str, Any]:
    """Run Layer 1 DOM/WebGL hard-check and representative still capture on Mac before dispatching to Maker2."""
    bundle_dir = Path(bundle_dir).resolve()
    manifest = load_manifest(bundle_dir)
    selected = [a for a in manifest.acts if only is None or a.act_id in only]
    if not selected:
        raise ValueError("没有可审阅的幕")
    missing = validate_bundle_files(bundle_dir, manifest.model_copy(update={"acts":selected}))
    if missing:
        raise FileNotFoundError(f"Bundle is missing referenced files: {missing}")

    stills_dir = stills_out_dir or (bundle_dir / "_layer1_stills")
    stills_dir.mkdir(parents=True, exist_ok=True)

    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic
    from . import iteration
    start = monotonic()
    current, cached = {}, {}
    if only is None and incremental and (bundle_dir / "actions.json").is_file():
        try:
            current, cached = iteration.load(bundle_dir, manifest, sample_ratios, stills_dir)
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            pass  # malformed actions still go through the normal diagnostic path

    def technical(act):
        if act.act_id in cached:
            return cached[act.act_id]["act"]
        html_file = bundle_dir / act.html_path
        tf = act.duration_frames
        frames = sorted({max(0, min(tf - 1, int(round((tf - 1) * r)))) for r in sample_ratios})
        rep_frame = frames[len(frames) // 2]
        still_path = stills_dir / f"{act.act_id}_f{rep_frame}.png"
        use_three = is_three_act(act, html_file)

        if use_three:
            overrides = act.three_quality.model_dump(exclude_none=True) if act.three_quality else None
            audit_props = merge_three_props(act.props, tier="audit", overrides=overrides)
            audit = audit_three_html_frames(
                html_file,
                frames=frames,
                width=manifest.width,
                height=manifest.height,
                fps=manifest.fps,
                props=audit_props,
                transparent=(act.mode == "hybrid_overlay"),
                block_external_requests=True,
                allowed_local_roots=[bundle_dir],
                webgl_backend="auto",
                still_out_path=still_path,
            )
            ok = bool(audit.get("ok", False))
            return {
                "ok": ok,
                "renderer": "three",
                "webgl_ok": audit.get("webgl_ok"),
                "webgl_renderer": audit.get("webgl_renderer"),
                "console_errors": audit.get("console_errors"),
                "non_empty_ratio": audit.get("non_empty_ratio"),
                "deterministic_ok": audit.get("deterministic_ok"),
                "dom_overflow": audit.get("dom_overflow"),
                "safe_zone_violation": audit.get("safe_zone_violation"),
                "failed_fonts": audit.get("failed_fonts"),
                "still_path": str(still_path),
                "frames_checked": frames,
            }
        else:
            audit = audit_html_frames(
                html_file,
                frames=frames,
                width=manifest.width,
                height=manifest.height,
                fps=manifest.fps,
                props=act.props,
                block_external_requests=True,
                allowed_local_roots=[bundle_dir],
            )
            render_html_still(
                html_file,
                still_path,
                frame=rep_frame,
                width=manifest.width,
                height=manifest.height,
                fps=manifest.fps,
                props=act.props,
                transparent=(act.mode == "hybrid_overlay"),
                block_external_requests=True,
                allowed_local_roots=[bundle_dir],
            )
            ok = bool(audit.get("ok", False))
            return {
                "ok": ok,
                "renderer": "html2d",
                "dom_overflow": audit.get("dom_overflow"),
                "safe_zone_violation": audit.get("safe_zone_violation"),
                "failed_fonts": audit.get("failed_fonts"),
                "still_path": str(still_path),
                "frames_checked": frames,
            }

    # Each worker owns its Playwright instances. Keep GPU-heavy audits serial.
    workers = 1 if any(is_three_act(a, bundle_dir/a.html_path) for a in selected) else 2
    with ThreadPoolExecutor(max_workers=workers) as pool:
        act_reports = dict(zip((a.act_id for a in selected), pool.map(technical, selected)))
    all_ok = all(x["ok"] for x in act_reports.values())
    three_act_ids = [k for k,v in act_reports.items() if v["renderer"] == "three"]
    split = monotonic()
    summary = {
        "ok": all_ok,
        "job_slug": manifest.job_slug,
        "act_count": len(selected),
        "three_acts": three_act_ids,
        "acts": act_reports,
        "action_review": action_review(bundle_dir, manifest, stills_dir, three_act_ids, cached, only) if all_ok else {"status": "skipped"},
    }
    if current and summary["action_review"]["status"] == "sampled":
        iteration.save(stills_dir, current, summary)
    summary["timings"] = dict(technical_s=round(split-start,3), samples_s=round(monotonic()-split,3),
                              cached=list(cached), checked=[k for k in act_reports if k not in cached])
    (stills_dir / "layer1_audit.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def write_handoff_readme(bundle_dir: Path, manifest: RenderManifest) -> Path:
    """Generate HANDOFF.md inside the bundle so a Windows Agent can execute it directly via `maker2 render-local`."""
    audio_note = (
        f"含主音轨，目标响度 {manifest.audio.target_lufs:g} LUFS"
        if manifest.audio.master_audio_path
        else "无音轨"
    )
    lines = [
        f"# Maker2 渲染交接单 — {manifest.project_name}",
        "",
        f"- **Job Slug**: `{manifest.job_slug}`",
        f"- **目标规格**: `{manifest.width}x{manifest.height}` @ `{manifest.fps}fps` (`render_mode={manifest.render_mode}`)",
        f"- **推荐硬件参数**: `encoder={manifest.encoder}` | `alpha_codec={manifest.alpha_codec}` | `workers={manifest.workers}`",
        f"- **幕数**: `{len(manifest.acts)}` 幕（总帧数 `{sum(a.duration_frames for a in manifest.acts)}`）",
        "",
        "## Windows 端一键执行命令（Maker2 本地渲染）",
        "",
        "```powershell",
        "maker2 render-local . --out ./output",
        "```",
        "",
        "执行完成后将产出：",
        f"- `{manifest.job_slug}_{manifest.render_mode}.mp4`（{audio_note}）",
        f"- `{manifest.job_slug}_{manifest.render_mode}_contact_sheet.png`（{manifest.contact_sheet_cols}×{manifest.contact_sheet_rows} 审片网格）",
        f"- `{manifest.job_slug}_{manifest.render_mode}_cover.png`、`{manifest.job_slug}_{manifest.render_mode}.srt`、`qa_report.json`",
    ]
    three_acts = [a.act_id for a in manifest.acts if is_three_act(a, bundle_dir / a.html_path)]
    if three_acts:
        lines.extend(
            [
                "",
                "## Three.js 3D / WebGL 渲染说明",
                f"- **含 Three.js 3D 幕**: `{', '.join(three_acts)}`",
                "- Windows `maker2` 会自动启用硬件 WebGL2（RTX 4060 ANGLE/D3D11），并按 `preview` / `final` 注入对应画质档位（终片自动开启 4x MSAA + 2048 软阴影 + ACES + UnrealBloom）。",
                "- 显存保护：3D 幕自动受 `MAKER2_THREE_MAX_WORKERS` / `MAKER2_THREE_PARALLEL_ACTS` 限流，避免多进程 WebGL 显存争抢。",
            ]
        )
    if manifest.schema_version == 2:
        lines.extend(["", "## V2 视频素材", "请先更新 maker2，运行 doctor。按 SHA-256 预置以下文件到工单仓库根目录下的 media/，再运行 watch-git。预演保留原帧率。"])
        lines.extend(f"- `{rel}`" for rel in media_paths(manifest))
    handoff_path = bundle_dir / "HANDOFF.md"
    handoff_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return handoff_path


def pack_bundle(bundle_dir: Path, output_zip: Path | None = None) -> Path:
    """Validate bundle_dir, write HANDOFF.md, and pack into a portable zip archive."""
    bundle_dir = Path(bundle_dir).resolve()
    manifest = load_manifest(bundle_dir)
    missing = validate_bundle_files(bundle_dir, manifest)
    if missing:
        raise FileNotFoundError(f"Cannot pack bundle; missing files: {missing}")

    from . import motion_gate
    record = motion_gate.verify_release(bundle_dir)
    write_handoff_readme(bundle_dir, manifest)
    out_zip = Path(output_zip) if output_zip else bundle_dir.parent / f"{manifest.job_slug}_bundle.zip"
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    skip_dirs = {"_layer1_stills", "output", "__pycache__"}
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if not file_path.is_file():
                continue
            rel = file_path.relative_to(bundle_dir)
            if any(part in skip_dirs or part.startswith(".") for part in rel.parts):
                continue
            zf.write(file_path, arcname=rel.as_posix())
    record["input"] = motion_gate.fingerprint(out_zip)
    motion_gate.write(motion_gate.receipt(out_zip), record)
    return out_zip
