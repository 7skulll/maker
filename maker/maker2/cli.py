"""Maker2 CLI — Windows Pure-Hardware Render Server & Direct Local Renderer."""

from __future__ import annotations

import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

import typer
import uvicorn

from libs.media_kit import detect_hw_encoders

from maker.adapters.blender_cli import blender_app
from maker.adapters.jianying_cli import jianying_app
from maker.maker2.config import Maker2Settings
from maker.maker2.engine import HardwareRenderEngine
from maker.maker2.git_sync import process_git_jobs_once, watch_git_repo
from maker.maker2.server import create_maker2_app

app = typer.Typer(help="Maker2 (Windows GPU/CPU): hardware render server, local bundle renderer, and GPU doctor.")
app.add_typer(blender_app, name="blender")
app.add_typer(jianying_app, name="jianying")


@app.command()
def doctor(
    probe_webgl: bool = typer.Option(True, "--probe-webgl/--no-probe-webgl", help="Probe Chromium WebGL2 GPU backend"),
) -> None:
    """Verify local GPU NVENC/VideoToolbox hardware encoders, FFmpeg, Playwright, WebGL2 GPU, and Three.js runtime."""
    from maker.renderers.three_runtime import get_three_runtime_info, probe_chromium_webgl

    settings = Maker2Settings()
    hw = detect_hw_encoders(ffmpeg_bin=settings.ffmpeg_bin, probe_hardware=True, refresh=True)
    playwright_ok = False
    try:
        import playwright  # noqa: F401
        playwright_ok = True
    except ImportError:
        playwright_ok = False
    webgl_backend = settings.three_webgl_backend or ("hardware" if settings.gpu_browser else "auto")
    report: dict[str, object] = {
        "cpu_count": os.cpu_count() or 1,
        "recommended_workers": settings.default_workers,
        "three_max_workers": settings.three_max_workers,
        "three_parallel_acts": settings.three_parallel_acts,
        "gpu_browser": settings.gpu_browser,
        "playwright_installed": playwright_ok,
        "three_runtime": get_three_runtime_info(),
        "hw_encoders": hw,
    }
    if probe_webgl and playwright_ok:
        report["chromium_webgl"] = probe_chromium_webgl(webgl_backend)  # type: ignore[arg-type]
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", "--host", help="Bind host (0.0.0.0 for Tailscale/LAN access)"),
    port: int = typer.Option(8090, "--port", help="Bind port"),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Job & NVMe cache storage directory"),
    api_key: str = typer.Option("", "--api-key", help="Optional X-API-Key secret"),
    workers: int | None = typer.Option(None, "--workers", help="Default Chromium parallel shard workers"),
) -> None:
    """Start the Maker2 FastAPI GPU/CPU render server with live Web dashboard."""
    overrides: dict[str, object] = {"host": host, "port": port}
    if data_dir is not None:
        overrides["data_dir"] = data_dir
    if api_key:
        overrides["api_key"] = api_key
    if workers is not None:
        overrides["default_workers"] = workers
    settings = Maker2Settings(**overrides)  # type: ignore[arg-type]
    fastapi_app = create_maker2_app(settings, start_worker=True)
    typer.echo(f"Starting Maker2 Render Server on http://{host}:{port} (data_dir={settings.data_dir})")
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


@app.command("render-local")
def render_local(
    bundle_path: Path = typer.Argument(..., help="Bundle directory or .zip containing render_manifest.json"),
    out: Path = typer.Option(Path("./output"), "--out", help="Output directory for MP4, Contact Sheet, and QA"),
    mode: str | None = typer.Option(None, "--mode", help="Override render_mode: preview | final"),
    encoder: str | None = typer.Option(None, "--encoder", help="Override encoder: auto | nvenc | cpu"),
    workers: int | None = typer.Option(None, "--workers", help="Override Chromium shard worker count"),
    export_acts: bool = typer.Option(
        False,
        "--export-acts",
        help="Also save per-act rendered MP4s + master audio + acts_manifest.json for Jianying/NLE editing",
    ),
    jianying_plan: bool = typer.Option(
        False,
        "--jianying-plan",
        help="After rendering, generate an offline Jianying official MCP plan from the rendered outputs",
    ),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Cache directory"),
) -> None:
    """Directly render a handoff bundle directory or .zip on this Windows machine (ideal for Windows Agent handoff)."""
    settings = Maker2Settings(data_dir=data_dir) if data_dir else Maker2Settings()
    engine = HardwareRenderEngine(settings)
    bundle_path = Path(bundle_path).resolve()

    def execute(*args,**kwargs):
        from .blender_jobs import WaitingBlender
        try:
            return engine.execute_bundle(*args,**kwargs)
        except WaitingBlender as exc:
            typer.echo(json.dumps(dict(status="waiting_blender",scenes=exc.pending),indent=2))
            raise typer.Exit(3) from exc

    if bundle_path.is_file() and bundle_path.suffix.lower() == ".zip":
        with tempfile.TemporaryDirectory(prefix="maker2_local_") as tmp_dir:
            with zipfile.ZipFile(bundle_path, "r") as zf:
                zf.extractall(tmp_dir)
            res = execute(
                Path(tmp_dir),
                out,
                render_mode_override=mode,
                encoder_override=encoder,
                workers_override=workers,
                export_acts=export_acts or None,
                on_progress=lambda st, pct, act, hits: typer.echo(
                    f"  [{st}] {pct:5.1f}% | act={act or '-'} | cache_hits={hits}"
                ),
            )
    else:
        res = execute(
            bundle_path,
            out,
            render_mode_override=mode,
            encoder_override=encoder,
            workers_override=workers,
            export_acts=export_acts or None,
            on_progress=lambda st, pct, act, hits: typer.echo(
                f"  [{st}] {pct:5.1f}% | act={act or '-'} | cache_hits={hits}"
            ),
        )

    typer.echo(json.dumps(res.qa_summary, ensure_ascii=False, indent=2))
    typer.echo(f"Final MP4: {res.mp4_path}")
    typer.echo(f"Contact Sheet: {res.contact_sheet_path}")
    if res.artifacts.get("acts_manifest"):
        typer.echo(f"Acts Manifest: {res.artifacts['acts_manifest']}")
    if jianying_plan:
        from maker.adapters.jianying_mcp import build_jianying_plan

        _, jy_plan_path = build_jianying_plan(Path(out).resolve())
        typer.echo(f"Jianying MCP Plan: {jy_plan_path}")


@app.command("watch-git")
def watch_git(
    repo_dir: Path = typer.Argument(..., help="Local clone of shared Gitee/GitHub makerjobs repo"),
    only_job: str | None = typer.Option(None, "--only-job", help="Process only this exact job slug, on every poll"),
    out_root: Path | None = typer.Option(None, "--out-root", help="Local directory for final .mp4 outputs"),
    poll_sec: float = typer.Option(20.0, "--poll-sec", help="Polling interval in seconds"),
    once: bool = typer.Option(False, "--once", help="Process pending jobs once and exit"),
    no_sync: bool = typer.Option(False, "--no-sync", help="Skip git pull/push (local test mode)"),
    encoder: str | None = typer.Option(None, "--encoder", help="Override encoder: auto | nvenc | cpu"),
    workers: int | None = typer.Option(None, "--workers", help="Override Chromium shard worker count"),
    export_acts: bool = typer.Option(
        False,
        "--export-acts",
        help="Also save per-act rendered MP4s locally for Jianying MCP post-editing (not pushed to Git)",
    ),
    jianying_plan: bool = typer.Option(
        False,
        "--jianying-plan",
        help="After each render, generate an offline Jianying MCP plan alongside local_outputs/<job_slug>/",
    ),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Cache directory"),
) -> None:
    """Watch shared Gitee/GitHub makerjobs repo, render new jobs on GPU/CPU, and push Contact Sheet + QA back."""
    if only_job is not None and not re.fullmatch(r"[A-Za-z0-9_-]+", only_job):
        raise typer.BadParameter("Expected one exact job slug", param_hint="--only-job")
    settings = Maker2Settings(data_dir=data_dir) if data_dir else Maker2Settings()
    if once:
        results = process_git_jobs_once(
            repo_dir,
            only_job=only_job,
            settings=settings,
            mp4_output_root=out_root,
            sync_remote=not no_sync,
            encoder_override=encoder,
            workers_override=workers,
            export_acts=export_acts or None,
            jianying_plan=jianying_plan,
            on_log=typer.echo,
        )
        typer.echo(json.dumps(results, ensure_ascii=False, indent=2))
        return
    watch_git_repo(
        repo_dir,
        only_job=only_job,
        poll_interval_sec=poll_sec,
        settings=settings,
        mp4_output_root=out_root,
        sync_remote=not no_sync,
        encoder_override=encoder,
        workers_override=workers,
        export_acts=export_acts or None,
        jianying_plan=jianying_plan,
        on_log=typer.echo,
    )


@app.command("motion-scan")
def motion_scan(bundle_dir: Path, video: Path, output: Path):
    """对已有同版预演或终片逐帧查找变化峰值。输出到新目录，不签发。"""
    from maker.maker1.bundler import load_manifest
    from .motion_scan import scan
    manifest = load_manifest(bundle_dir)
    fps = manifest.fps
    if manifest.render_mode == "preview" and manifest.schema_version == 1 and not any(a.blender_scene for a in manifest.acts):
        fps = min(15, fps)
    output.mkdir(parents=True, exist_ok=False)
    report = scan(bundle_dir, manifest, video, fps, output/"motion_peaks.jpg", Maker2Settings())
    path = output/"motion_scan.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    typer.echo(str(path))
