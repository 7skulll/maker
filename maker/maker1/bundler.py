"""Maker1 Layer 1 bundle auditor and portable Render Bundle packer (for Maker2 server or Windows Agent handoff)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from libs.motion_kit import audit_html_frames, render_html_still

from maker.protocol.render_bundle import RenderManifest


def load_manifest(bundle_dir: Path) -> RenderManifest:
    manifest_path = bundle_dir / "render_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"render_manifest.json not found in {bundle_dir}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return RenderManifest.model_validate(data)


def validate_bundle_files(bundle_dir: Path, manifest: RenderManifest) -> list[str]:
    """Verify every relative file referenced in render_manifest.json exists inside bundle_dir."""
    missing: list[str] = []
    for act in manifest.acts:
        for rel in (act.html_path, act.plate_path, act.secondary_plate_path):
            if rel and not (bundle_dir / rel).exists():
                missing.append(rel)
    if manifest.audio.master_audio_path and not (bundle_dir / manifest.audio.master_audio_path).exists():
        missing.append(manifest.audio.master_audio_path)
    if manifest.color_grade.lut_path and not (bundle_dir / manifest.color_grade.lut_path).exists():
        missing.append(manifest.color_grade.lut_path)
    return missing


def audit_bundle(
    bundle_dir: Path,
    *,
    stills_out_dir: Path | None = None,
    sample_ratios: tuple[float, ...] = (0.0, 0.55, 0.95),
) -> dict[str, Any]:
    """Run Layer 1 DOM hard-check and representative still capture on Mac before dispatching to Maker2."""
    bundle_dir = Path(bundle_dir).resolve()
    manifest = load_manifest(bundle_dir)
    missing = validate_bundle_files(bundle_dir, manifest)
    if missing:
        raise FileNotFoundError(f"Bundle is missing referenced files: {missing}")

    stills_dir = stills_out_dir or (bundle_dir / "_layer1_stills")
    stills_dir.mkdir(parents=True, exist_ok=True)

    act_reports: dict[str, Any] = {}
    all_ok = True

    for act in manifest.acts:
        html_file = bundle_dir / act.html_path
        tf = act.duration_frames
        frames = sorted({max(0, min(tf - 1, int(round((tf - 1) * r)))) for r in sample_ratios})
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
        rep_frame = frames[len(frames) // 2]
        still_path = stills_dir / f"{act.act_id}_f{rep_frame}.png"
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
        if not ok:
            all_ok = False
        act_reports[act.act_id] = {
            "ok": ok,
            "dom_overflow": audit.get("dom_overflow"),
            "safe_zone_violation": audit.get("safe_zone_violation"),
            "failed_fonts": audit.get("failed_fonts"),
            "still_path": str(still_path),
            "frames_checked": frames,
        }

    summary = {
        "ok": all_ok,
        "job_slug": manifest.job_slug,
        "act_count": len(manifest.acts),
        "acts": act_reports,
    }
    (stills_dir / "layer1_audit.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def write_handoff_readme(bundle_dir: Path, manifest: RenderManifest) -> Path:
    """Generate HANDOFF.md inside the bundle so a Windows Agent can execute it directly via `maker2 render-local`."""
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
        f"- `{manifest.job_slug}_final.mp4`（含 `-14 LUFS` 主音轨与电影调色颗粒）",
        f"- `{manifest.job_slug}_contact_sheet.png`（{manifest.contact_sheet_cols}×{manifest.contact_sheet_rows} 审片网格）",
        f"- `{manifest.job_slug}_cover.png`、`{manifest.job_slug}.srt`、`qa_report.json`",
    ]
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
    return out_zip
