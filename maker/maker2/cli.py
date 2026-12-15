"""Maker2 CLI — Windows Pure-Hardware Render Server & Direct Local Renderer."""

from __future__ import annotations

import json
import os
import tempfile
import zipfile
from pathlib import Path

import typer
import uvicorn

from libs.media_kit import detect_hw_encoders

from maker.maker2.config import Maker2Settings
from maker.maker2.engine import HardwareRenderEngine
from maker.maker2.git_sync import process_git_jobs_once, watch_git_repo
from maker.maker2.server import create_maker2_app

app = typer.Typer(help="Maker2 (Windows GPU/CPU): hardware render server, local bundle renderer, and GPU doctor.")


@app.command()
def doctor() -> None:
    """Verify local GPU NVENC/VideoToolbox hardware encoders, FFmpeg, Playwright, and CPU core count."""
    settings = Maker2Settings()
    hw = detect_hw_encoders(ffmpeg_bin=settings.ffmpeg_bin, probe_hardware=True, refresh=True)
    playwright_ok = False
    try:
        import playwright  # noqa: F401
        playwright_ok = True
    except ImportError:
        playwright_ok = False
    report = {
        "cpu_count": os.cpu_count() or 1,
        "recommended_workers": settings.default_workers,
        "playwright_installed": playwright_ok,
        "hw_encoders": hw,
    }
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", "--host", help="Bind host (0.0.0.0 for Tailscale/LAN access)"),
    port: int = typer.Option(8090, "--port", help="Bind port"),
    data_dir: Path = typer.Option(Path("./maker2_data"), "--data-dir", help="Job & NVMe cache storage directory"),
    api_key: str = typer.Option("", "--api-key", help="Optional X-API-Key secret"),
    workers: int | None = typer.Option(None, "--workers", help="Default Chromium parallel shard workers"),
) -> None:
    """Start the Maker2 FastAPI GPU/CPU render server with live Web dashboard."""
    overrides: dict[str, object] = {"host": host, "port": port, "data_dir": data_dir}
    if api_key:
        overrides["api_key"] = api_key
    if workers is not None:
        overrides["default_workers"] = workers
    settings = Maker2Settings(**overrides)  # type: ignore[arg-type]
    fastapi_app = create_maker2_app(settings, start_worker=True)
    typer.echo(f"Starting Maker2 Render Server on http://{host}:{port} (data_dir={data_dir})")
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


@app.command("render-local")
def render_local(
    bundle_path: Path = typer.Argument(..., help="Bundle directory or .zip containing render_manifest.json"),
    out: Path = typer.Option(Path("./output"), "--out", help="Output directory for MP4, Contact Sheet, and QA"),
    mode: str | None = typer.Option(None, "--mode", help="Override render_mode: preview | final"),
    encoder: str | None = typer.Option(None, "--encoder", help="Override encoder: auto | nvenc | cpu"),
    workers: int | None = typer.Option(None, "--workers", help="Override Chromium shard worker count"),
    data_dir: Path = typer.Option(Path("./maker2_data"), "--data-dir", help="Cache directory"),
) -> None:
    """Directly render a handoff bundle directory or .zip on this Windows machine (ideal for Windows Agent handoff)."""
    settings = Maker2Settings(data_dir=data_dir)
    engine = HardwareRenderEngine(settings)
    bundle_path = Path(bundle_path).resolve()

    if bundle_path.is_file() and bundle_path.suffix.lower() == ".zip":
        with tempfile.TemporaryDirectory(prefix="maker2_local_") as tmp_dir:
            with zipfile.ZipFile(bundle_path, "r") as zf:
                zf.extractall(tmp_dir)
            res = engine.execute_bundle(
                Path(tmp_dir),
                out,
                render_mode_override=mode,
                encoder_override=encoder,
                workers_override=workers,
                on_progress=lambda st, pct, act, hits: typer.echo(
                    f"  [{st}] {pct:5.1f}% | act={act or '-'} | cache_hits={hits}"
                ),
            )
    else:
        res = engine.execute_bundle(
            bundle_path,
            out,
            render_mode_override=mode,
            encoder_override=encoder,
            workers_override=workers,
            on_progress=lambda st, pct, act, hits: typer.echo(
                f"  [{st}] {pct:5.1f}% | act={act or '-'} | cache_hits={hits}"
            ),
        )

    typer.echo(json.dumps(res.qa_summary, ensure_ascii=False, indent=2))
    typer.echo(f"Final MP4: {res.mp4_path}")
    typer.echo(f"Contact Sheet: {res.contact_sheet_path}")


@app.command("watch-git")
def watch_git(
    repo_dir: Path = typer.Argument(..., help="Local clone of shared Gitee/GitHub makerjobs repo"),
    out_root: Path | None = typer.Option(None, "--out-root", help="Local directory for final .mp4 outputs"),
    poll_sec: float = typer.Option(20.0, "--poll-sec", help="Polling interval in seconds"),
    once: bool = typer.Option(False, "--once", help="Process pending jobs once and exit"),
    no_sync: bool = typer.Option(False, "--no-sync", help="Skip git pull/push (local test mode)"),
    encoder: str | None = typer.Option(None, "--encoder", help="Override encoder: auto | nvenc | cpu"),
    workers: int | None = typer.Option(None, "--workers", help="Override Chromium shard worker count"),
    data_dir: Path = typer.Option(Path("./maker2_data"), "--data-dir", help="Cache directory"),
) -> None:
    """Watch shared Gitee/GitHub makerjobs repo, render new jobs on GPU/CPU, and push Contact Sheet + QA back."""
    settings = Maker2Settings(data_dir=data_dir)
    if once:
        results = process_git_jobs_once(
            repo_dir,
            settings=settings,
            mp4_output_root=out_root,
            sync_remote=not no_sync,
            encoder_override=encoder,
            workers_override=workers,
            on_log=typer.echo,
        )
        typer.echo(json.dumps(results, ensure_ascii=False, indent=2))
        return
    watch_git_repo(
        repo_dir,
        poll_interval_sec=poll_sec,
        settings=settings,
        mp4_output_root=out_root,
        sync_remote=not no_sync,
        encoder_override=encoder,
        workers_override=workers,
        on_log=typer.echo,
    )
