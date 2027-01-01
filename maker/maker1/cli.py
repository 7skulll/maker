"""Maker1 CLI — MacBook Creative & Control Plane commands."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from maker.adapters.jianying_cli import jianying_app
from maker.integration.cli import app as cp_app
from maker.maker1.bundler import audit_bundle, pack_bundle
from maker.maker1 import motion_gate
from maker.maker1.client import Maker2Client
from maker.maker1.git_sync import init_jobs_repo, pull_result_from_git, push_bundle_to_git
from maker.maker1.minimax_tts import MiniMaxTTSClient

app = typer.Typer(help="Maker1 (Mac): Layer 1 audit, MiniMax TTS, bundle packing, and remote Maker2 dispatch.")

app.add_typer(cp_app, name="cp")
app.add_typer(jianying_app, name="jianying")


@app.command()
def doctor(
    server: str | None = typer.Option(None, "--server", help="Optional Maker2 server URL (or MAKER2_URL env)"),
    api_key: str | None = typer.Option(None, "--api-key", help="Optional Maker2 X-API-Key"),
    probe_webgl: bool = typer.Option(True, "--probe-webgl/--no-probe-webgl", help="Probe local Chromium WebGL2"),
) -> None:
    """Check local Mac environment, Three.js runtime, WebGL2 capability, and optional remote Maker2 health."""
    from libs.media_kit import detect_hw_encoders
    from maker.renderers.three_runtime import get_three_runtime_info, probe_chromium_webgl

    report: dict[str, object] = {
        "mac_local_hw": detect_hw_encoders(refresh=True),
        "three_runtime": get_three_runtime_info(),
    }
    if probe_webgl:
        report["mac_webgl_probe"] = probe_chromium_webgl("auto")
    if server:
        with Maker2Client(server, api_key=api_key) as client:
            report["maker2_remote"] = client.health()
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))


@app.command("init-three")
def init_three(
    bundle_dir: Path = typer.Argument(..., help="Render bundle directory to inject vendor/maker-three.bundle.js into"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing vendor bundle"),
) -> None:
    """Inject the offline self-contained Three.js + MakerThree runtime into a render bundle's vendor/ folder."""
    from maker.renderers.three_runtime import ensure_three_vendor_in_bundle, get_three_runtime_info, sha256_file

    dest = ensure_three_vendor_in_bundle(bundle_dir, overwrite=overwrite)
    info = get_three_runtime_info()
    typer.echo(
        json.dumps(
            {
                "injected_path": str(dest),
                "bundle_rel_path": info["bundle_rel_path"],
                "three_version": info["three_version"],
                "sdk_version": info["sdk_version"],
                "size_bytes": dest.stat().st_size,
                "sha256": sha256_file(dest),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


@app.command()
def pilot(bundle_dir: Path, shot: str = "auto", critique: bool = False):
    """仅抽查主过程、来源和邻镜。--critique 独立试审，不能签发。"""
    from .pilot import run
    try:
        typer.echo(json.dumps(run(bundle_dir, shot, critique), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("init-motion")
def init_motion(bundle_dir: Path):
    """将镜头、投影、路径、机械触点和资料查验工具安装到工单 vendor 下。"""
    import shutil
    from maker import renderers
    dest = bundle_dir / "vendor"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("camera2d.js", "motion3d.js", "stagekit.js", "mechanics.js"):
        src = Path(renderers.__file__).parent / "templates" / name
        target = dest/name
        if target.exists() and target.read_bytes() != src.read_bytes():
            raise typer.BadParameter(f"保留本地不同版本 {target}")
        if not target.exists():
            shutil.copyfile(src, target)
        typer.echo(str(target))


@app.command()
def audit(
    bundle_dir: Path = typer.Argument(..., help="Directory containing render_manifest.json"),
    stills_dir: Path | None = typer.Option(None, "--stills-dir", help="Where to save Layer 1 still PNGs"),
    fresh: bool = typer.Option(False, "--fresh", help="忽略幕缓存，完整重测"),
    review: Path | None = typer.Option(None, "--review", help="已逐镜看图填写的 motion_review.json"),
    director: Path | None = typer.Option(None, "--director", help="从同版导演包核对并生成动作三帧"),
) -> None:
    """Run Layer 1 DOM overflow/safe-zone hard-check and representative stills on Mac."""
    from maker.maker1.bundler import load_manifest

    bundle_dir = bundle_dir.resolve()
    motion_gate.receipt(bundle_dir).unlink(missing_ok=True)
    if director is None:
        for candidate in (bundle_dir.parent / "director", bundle_dir.parent.parent):
            if (candidate / "storyboard.json").is_file():
                from maker.director.motion import motion_sheet
                sheet = motion_sheet(json.loads((candidate / "storyboard.json").read_text(encoding="utf8")))
                manifest = load_manifest(bundle_dir)
                if (sheet["timing"] == "audio_locked"
                        and sum(a.duration_frames for a in manifest.acts) == sheet["frames"]
                        and all(a.transition_in == "hard_cut" or not a.transition_sec for a in manifest.acts[1:])):
                    director = candidate
                    break
    if director is not None:
        from maker.director.motion import stage_actions

        try:
            stage_actions(director, bundle_dir)
        except (ValueError, OSError, KeyError) as exc:
            raise typer.BadParameter(str(exc)) from exc
    token = motion_gate.fingerprint(bundle_dir)
    out = stills_dir or bundle_dir / "_layer1_stills"
    if out.resolve().is_relative_to(bundle_dir) and not out.resolve().is_relative_to(bundle_dir / "_layer1_stills"):
        raise typer.BadParameter("工单内部抽帧请使用 _layer1_stills，或指定工单外部目录")
    res = audit_bundle(bundle_dir, stills_out_dir=out, incremental=not fresh)
    try:
        motion_gate.finish(bundle_dir, load_manifest(bundle_dir), res, out, token, review)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise typer.BadParameter(f"动作复验失败 {exc}") from exc
    if director is not None and (director / "production_time.jsonl").is_file():
        from maker.director.workflow import record_time
        elapsed = record_time(director, "review" if review else "audit",
                              version=token, passed=res["ok"], **res["timings"])
        res["timings"]["since_direct_s"] = elapsed
        res["timings"]["remaining_to_10min_s"] = max(0, round(600 - elapsed, 2))
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))
    if not res["ok"]:
        raise typer.Exit(code=1)


def _checked(root, mode=None):
    try:
        return motion_gate.require_review(root, mode)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def pack(
    bundle_dir: Path = typer.Argument(..., help="Directory containing render_manifest.json"),
    out: Path | None = typer.Option(None, "--out", help="Output .zip path"),
) -> None:
    """Validate bundle, generate HANDOFF.md, and pack into a portable zip."""
    _checked(bundle_dir)
    try:
        zip_path = pack_bundle(bundle_dir, output_zip=out)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Packed portable bundle: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} MB)")


@app.command()
def submit(
    bundle_path: Path = typer.Argument(..., help="Bundle directory or .zip archive"),
    server: str | None = typer.Option(None, "--server", help="Maker2 server URL (or MAKER2_URL env)"),
    api_key: str | None = typer.Option(None, "--api-key", help="Maker2 X-API-Key (or MAKER2_API_KEY env)"),
    mode: str | None = typer.Option(None, "--mode", help="Override render_mode: preview | final"),
    encoder: str | None = typer.Option(None, "--encoder", help="Override encoder: auto | nvenc | cpu"),
    workers: int | None = typer.Option(None, "--workers", help="Override Chromium shard worker count"),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for remote Maker2 job to finish"),
    pull_dir: Path | None = typer.Option(None, "--pull-dir", help="Directory to download finished deliverables"),
    contact_sheet_only: bool = typer.Option(False, "--contact-sheet-only", help="Only pull 1MB contact sheet + QA"),
) -> None:
    """Submit a render bundle to Maker2 (Windows 14600KF+4060) and optionally wait & pull results."""
    _checked(bundle_path, mode)
    with Maker2Client(server, api_key=api_key) as client:
        job = client.submit_bundle(bundle_path, render_mode=mode, encoder=encoder, workers=workers)
        typer.echo(f"Submitted job {job.job_id} ({job.job_slug}) to {client.base_url} [mode={job.render_mode}]")
        if not wait:
            return
        final_job = client.wait_for_job(
            job.job_id,
            on_progress=lambda p: typer.echo(
                f"  [{p.status}] {p.progress_pct:5.1f}% | stage={p.stage} | act={p.current_act or '-'} | cache_hits={p.cache_hits}"
            ),
        )
        if final_job.status == "waiting_blender":
            typer.echo(f"{job.job_id} 等待 Windows 确认并冻结场景。冻结后同一任务自动继续。")
            if pull_dir:
                client.pull_deliverables(job.job_id, pull_dir, contact_sheet_only=True)
            return
        if final_job.status != "succeeded":
            typer.echo(f"Job failed: {final_job.error}", err=True)
            raise typer.Exit(code=1)
        typer.echo(f"Succeeded in {final_job.elapsed_sec:.1f}s (encoder={final_job.encoder_used}, cache_hits={final_job.cache_hits})")
        if pull_dir is not None:
            files = client.pull_deliverables(final_job.job_id, pull_dir, contact_sheet_only=contact_sheet_only)
            for k, p in files.items():
                typer.echo(f"  Pulled {k}: {p}")


@app.command()
def status(
    job_id: str = typer.Argument(..., help="Maker2 job ID"),
    server: str | None = typer.Option(None, "--server"),
    api_key: str | None = typer.Option(None, "--api-key"),
) -> None:
    """Query status of a Maker2 job."""
    with Maker2Client(server, api_key=api_key) as client:
        prog = client.get_job(job_id)
        typer.echo(prog.model_dump_json(indent=2))


@app.command()
def pull(
    job_id: str = typer.Argument(..., help="Maker2 job ID"),
    out: Path = typer.Option(Path("./pulled_output"), "--out"),
    server: str | None = typer.Option(None, "--server"),
    api_key: str | None = typer.Option(None, "--api-key"),
    contact_sheet_only: bool = typer.Option(False, "--contact-sheet-only"),
) -> None:
    """Download artifacts from a completed Maker2 job."""
    with Maker2Client(server, api_key=api_key) as client:
        files = client.pull_deliverables(job_id, out, contact_sheet_only=contact_sheet_only)
        for k, p in files.items():
            typer.echo(f"Downloaded {k}: {p}")


@app.command()
def tts(
    text: str = typer.Option(..., "--text", help="Line to synthesize"),
    out: Path = typer.Option(..., "--out", help="Output 48kHz stereo WAV path"),
    voice_id: str | None = typer.Option(None, "--voice-id", help="MiniMax voice_id"),
    speed: float = typer.Option(1.04, "--speed"),
) -> None:
    """Synthesize a line via MiniMax Speech-2.8-HD with a local cache."""
    client = MiniMaxTTSClient()
    res = client.synthesize(text, out, voice_id=voice_id, speed=speed)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("init-jobs-repo")
def init_jobs_repo_cmd(
    repo_dir: Path = typer.Argument(..., help="Local clone of shared Gitee/GitHub makerjobs repo"),
) -> None:
    """Initialize standard .gitignore, jobs/, results/, and README.md inside a shared makerjobs repo."""
    p = init_jobs_repo(repo_dir)
    typer.echo(f"Initialized shared makerjobs repo at: {p}")


@app.command("push-git")
def push_git(
    bundle_dir: Path = typer.Argument(..., help="Validated local render_bundle directory"),
    repo: Path = typer.Option(..., "--repo", help="Local clone of shared Gitee/GitHub makerjobs repo"),
    mode: str | None = typer.Option(None, "--mode", help="Optional render_mode override: preview | final"),
    no_push: bool = typer.Option(False, "--no-push", help="Commit locally without git push"),
) -> None:
    """Push a render bundle to shared Gitee/GitHub makerjobs repo for Windows Maker2 to pick up."""
    _checked(bundle_dir, mode)
    res = push_bundle_to_git(bundle_dir, repo, render_mode=mode, push_remote=not no_push)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("pull-git")
def pull_git(
    job_slug: str = typer.Argument(..., help="Job slug to check/pull results for"),
    repo: Path = typer.Option(..., "--repo", help="Local clone of shared Gitee/GitHub makerjobs repo"),
    no_pull: bool = typer.Option(False, "--no-pull", help="Inspect local clone without git pull"),
) -> None:
    """Pull rendered Contact Sheet, cover, and QA report from shared Gitee/GitHub makerjobs repo."""
    res = pull_result_from_git(job_slug, repo, pull_remote=not no_pull)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command()
def direct(
    brief: Path,
    response: Path | None = None,
    output: Path = Path("output"),
    style: str | None = None,
    feedback: str = "",
    verification: Path | None = None,
) -> None:
    """Prepare an Agent request or validate and publish its structured response."""
    from maker.director.workflow import direct as run_direct

    try:
        typer.echo(str(run_direct(brief, response, output, style, feedback, verification, require_motion=True)))
    except (OSError, ValueError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("export-tasks")
def export_director_tasks(
    director: Path,
    select: str | None = None,
    take: str | None = None,
    draft: bool = False,
    assets: Path | None = None,
) -> None:
    """Export selected routes or record a manual take relative to the director folder."""
    from maker.director.export import export_tasks

    try:
        from maker.director.review import review

        checks = review(director, assets=assets)
        blockers = set(checks["errors"])
        if draft or select:
            blockers.discard("timing")
        if blockers:
            raise ValueError(f"Review blocked {sorted(blockers)}. See {director / 'review.html'}")
        record_only = bool(select and "timing" in checks["errors"] and not draft)
        report = export_tasks(director, select, take, selection_only=record_only)
        if select:
            review(director, assets=assets)
        if record_only:
            typer.echo(str(director / "generation" / "selections.json"))
            return
    except (OSError, ValueError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(str(director / "generation" / "manifest.json"))
    for key, job in report["jobs"].items():
        typer.echo(f"{key}  {job['status']}")
    if report["blocked"]:
        typer.echo("生成受预算或授权限制，请查看各镜 fallback。", err=True)
        raise typer.Exit(1)


@app.command("review-plan")
def review_plan(director: Path, decisions: Path | None = None, assets: Path | None = None) -> None:
    """Build offline review and optionally import a revision-bound decision file."""
    from maker.director.review import review

    try:
        report = review(director, decisions, assets)
    except (KeyError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(str(director / "review.html"))
    if report["errors"]:
        typer.echo(", ".join(report["errors"]), err=True)
        raise typer.Exit(1)


@app.command("scan-takes")
def scan_takes(director: Path) -> None:
    """Probe and deduplicate incoming/<task_id> files without editing originals."""
    from maker.assets.footage import scan

    result = scan(director)
    typer.echo(f"{len(result['takes'])} unique, {len(result['errors'])} invalid")
    typer.echo(str(director / "takes.json"))


@app.command("compile-video")
def compile_video(
    director: Path,
    mode: str = "preview",
    assets: Path | None = None,
    backend: str = typer.Option(
        "maker2",
        "--backend",
        help="Editing backend: maker2 (default portable V2 bundle), jianying (official MCP plan), or both.",
    ),
    kind: str = typer.Option("editor", "--kind", help="Jianying workspace kind when backend includes jianying."),
    media_root: Path | None = typer.Option(None, "--media-root", help="Optional local media root for Jianying backend."),
) -> None:
    """Compile edit.json and selected takes into a V2 bundle (maker2), Jianying MCP plan, or both."""
    from maker.adapters.jianying_mcp import compile_with_backend
    from maker.director.compiler import compile_edit

    try:
        if backend == "maker2":
            typer.echo(str(compile_edit(director, mode=mode, inventory_root=assets)))
            return
        results = compile_with_backend(
            director,
            backend=backend,  # type: ignore[arg-type]
            mode=mode,  # type: ignore[arg-type]
            inventory_root=assets,
            kind=kind,
            media_root=media_root,
        )
        for item in results:
            typer.echo(str(item.artifact_path))
    except (OSError, ValueError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("stage-actions")
def stage_actions_command(director: Path, bundle: Path):
    """把已锁音轨的导演动作三帧映射到硬切工单，不覆盖现有动作。"""
    from maker.director.motion import stage_actions

    try:
        typer.echo(str(stage_actions(director, bundle)))
    except (ValueError, OSError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("init-presenter")
def init_presenter_command(bundle: Path, voice: Path, fps: int = 30):
    """用对齐的旁白干声生成离线讲解员脚本，按时间取开口幅度。"""
    from maker.maker1.presenter import init_presenter

    try:
        typer.echo(str(init_presenter(bundle, voice, fps)))
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def compose(director: Path, recipe: Path, variant: str = "main", pilot: str | None = None, pick: Path | None = None, final: bool=False):
    """锁音分镜编译为 Canvas 分幕工单。--pilot 镜号只构建试镜，--variant 切换机位。"""
    from .compose import compile_shots
    try:
        typer.echo(str(compile_shots(director, recipe, variant, pilot, pick=pick, final=final)))
    except (OSError, KeyError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc

@app.command()
def audition(director: Path, recipe: Path, shot: str = "auto",
             variants: str = "all", critique: bool = False):
    """同段试做多个版本，生成匿名对照页。--critique 逐版独立试审，不能签发。"""
    from .audition import compare
    try:
        typer.echo(json.dumps(compare(director, recipe, shot, variants, critique),
                              ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def crew(director: Path, recipe: Path, shot: str="auto", workers: int=2, timeout: int=360,
         critique: bool=False, blender: bool=False, feedback: str="", expand: Path|None=None,
         plan_only: bool=False):
    """锁音后并行调度 Codex 作者。--plan-only 仅列任务，--expand 读取通过试审的候选 JSON。"""
    from .crew import schedule
    try:
        result=schedule(director,recipe,shot,workers,timeout,critique,blender,feedback,expand,plan_only)
        typer.echo(json.dumps(result,ensure_ascii=False,indent=2))
    except (OSError,KeyError,ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
