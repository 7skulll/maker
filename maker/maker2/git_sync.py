"""Git-based polling worker for Maker2 (Windows 14600KF+4060 watching Gitee/GitHub makerjobs repo)."""

from __future__ import annotations

import json
import tempfile
from contextlib import contextmanager
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from maker.maker1.bundler import load_manifest, validate_bundle_files
from maker.protocol.media import contained, media_paths, check_media, sha256
from .blender_jobs import WaitingBlender
from .review_frames import frame_plan, extract_samples
from maker.maker1.git_sync import compute_bundle_digest, init_jobs_repo
from maker.maker2.config import Maker2Settings
from maker.maker2.engine import HardwareRenderEngine


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _run_git(repo_dir: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        check=check,
    )


class WaitingMedia(FileNotFoundError):
    pass


@contextmanager
def staged_job(job_dir, digest, library, scratch):
    manifest = load_manifest(job_dir)
    if manifest.schema_version == 1 and not (job_dir / ".gitattributes").exists():
        yield job_dir
        return
    trigger = json.loads((job_dir / "job_trigger.json").read_text(encoding="utf-8"))
    if trigger["bundle_sha256"] != digest or manifest.job_slug != job_dir.name or trigger["job_slug"] != job_dir.name:
        raise ValueError("Job trigger mismatch")
    if trigger["render_mode"] != manifest.render_mode:
        raise ValueError("Job mode mismatch")
    if manifest.schema_version == 1:
        yield job_dir
        return
    missing = check_media(library, manifest)
    if missing:
        raise WaitingMedia(f"Missing media: {missing}")
    if any(p.is_symlink() for p in job_dir.rglob("*")):
        raise ValueError("Symlinks are not supported in jobs")
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        stage = Path(temp) / "bundle"
        shutil.copytree(job_dir, stage, ignore=shutil.ignore_patterns("media"))
        (stage / "media").mkdir()
        for rel in media_paths(manifest):
            shutil.copy2(contained(library, rel), stage / rel)
        missing = validate_bundle_files(stage, manifest)
        if missing:
            raise FileNotFoundError(str(missing))
        yield stage


def process_git_jobs_once(
    repo_dir: Path,
    *,
    settings: Maker2Settings | None = None,
    only_job: str | None = None,
    mp4_output_root: Path | None = None,
    sync_remote: bool = True,
    encoder_override: str | None = None,
    workers_override: int | None = None,
    export_acts: bool | None = None,
    jianying_plan: bool = False,
    jianying_kind: str = "editor",
    on_log: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Pull shared Git repo, render any new/changed jobs on local GPU/CPU, and push review artifacts back."""
    log = on_log or (lambda msg: None)
    repo_dir = Path(repo_dir).resolve()
    cfg = settings or Maker2Settings()
    engine = HardwareRenderEngine(cfg)
    local_mp4_root = Path(mp4_output_root).resolve() if mp4_output_root else (repo_dir / "local_outputs")
    local_mp4_root.mkdir(parents=True, exist_ok=True)

    init_jobs_repo(repo_dir)
    if sync_remote:
        res_pull = _run_git(repo_dir, "pull", "--rebase", check=False)
        if res_pull.returncode != 0:
            log(f"[warn] git pull returned {res_pull.returncode}: {res_pull.stderr.strip()}")
            if only_job is not None:
                log(f"[maker2] Skipping '{only_job}' until the shared repo is up to date.")
                return []

    jobs_root = repo_dir / "jobs"
    processed: list[dict[str, Any]] = []
    if not jobs_root.exists():
        return processed

    for manifest_path in sorted(jobs_root.glob("*/render_manifest.json")):
        job_dir = manifest_path.parent
        job_slug = job_dir.name
        if only_job is not None and job_slug != only_job:
            continue
        digest = compute_bundle_digest(job_dir)
        res_dir = repo_dir / "results" / job_slug
        state_file = res_dir / "rendered_state.json"

        # Repeated polls of the same waiting job must not rewrite its timestamps.
        received_at = _utc_now()
        proof_at = None
        if state_file.exists():
            try:
                prev = json.loads(state_file.read_text(encoding="utf-8"))
                if prev.get("bundle_sha256") == digest:
                    if prev.get("status") == "succeeded":
                        continue
                    if prev.get("status") == "waiting_blender":
                        received_at = prev.get("received_at") or received_at
                        proof_at = prev.get("blender_preview_at")
            except Exception:
                pass

        log(f"[maker2] Found pending/updated job '{job_slug}' (sha={digest[:8]}). Starting hardware render...")
        mp4_job_dir = local_mp4_root / job_slug
        mp4_job_dir.mkdir(parents=True, exist_ok=True)
        res_dir.mkdir(parents=True, exist_ok=True)

        try:
            with staged_job(job_dir, digest, cfg.media_library or repo_dir, mp4_job_dir) as bundle:
                manifest = load_manifest(bundle)
                render_started_at = _utc_now()
                exec_res = engine.execute_bundle(
                    bundle,
                    mp4_job_dir,
                    encoder_override=encoder_override,
                    workers_override=workers_override,
                    export_acts=export_acts,
                    on_progress=lambda st, pct, act, hits: log(
                        f"  [{job_slug}] {pct:5.1f}% | stage={st} | act={act or '-'} | cache_hits={hits}"
                    ),
                )
                render_finished_at = _utc_now()
            manifest = load_manifest(job_dir)
            qa = exec_res.qa_summary
            metadata = {"render_mode": manifest.render_mode}
            git_artifacts: dict[str, str] = {}
            (res_dir / ".gitattributes").write_bytes(b"* -text\n")
            if manifest.render_mode == "preview" and exec_res.mp4_path.is_file():
                metadata.update(
                    mp4_sha256=sha256(exec_res.mp4_path),
                    mp4_size_bytes=exec_res.mp4_path.stat().st_size,
                )
            if manifest.render_mode == "final":
                probe = qa["verify_video_output"]["probe"]
                video = exec_res.mp4_path
                metadata.update(mp4_sha256=sha256(video), mp4_size_bytes=video.stat().st_size,
                                width=probe["width"], height=probe["height"], fps=manifest.fps,
                                actual_frames=probe["actual_frames"])
                path = job_dir / "content_map.json"
                shots = json.loads(path.read_bytes())["shots"] if path.exists() else None
                plan = frame_plan(manifest, shots, qa["contact_sheet_timestamps"], probe["actual_frames"])
                plan["samples"] = extract_samples(video, plan, res_dir, cfg)
                for sample in plan["samples"]:
                    git_artifacts[f"sample_{sample['frame']}"] = sample["path"]
                for key, value in dict(bundle_sha256=digest, review_frames=plan, **metadata).items():
                    if key in qa and qa[key] != value:
                        raise ValueError(f"Conflicting QA {key}")
                    qa[key] = value
                exec_res.artifacts["qa_report"].write_bytes(json.dumps(qa, ensure_ascii=False, indent=2).encode())
            # Copy lightweight review artifacts into Git results/ (MP4 stays in local_outputs/, ignored by Git!)
            for key in ("contact_sheet", "cover", "qa_report", "subtitles", "motion_peaks"):
                src = exec_res.artifacts.get(key)
                if src and src.exists():
                    if src.suffix.lower() not in {".png", ".jpg", ".json", ".srt"}:
                        raise ValueError("Invalid review artifact")
                    dst = res_dir / src.name
                    shutil.copy2(src, dst)
                    git_artifacts[key] = dst.name

            local_jianying_plan_path: str | None = None
            if jianying_plan:
                from maker.adapters.jianying_mcp import build_jianying_plan

                _, jy_plan_path = build_jianying_plan(
                    mp4_job_dir,
                    kind=jianying_kind,  # type: ignore[arg-type]
                )
                local_jianying_plan_path = str(jy_plan_path)
                log(f"[maker2] Prepared local Jianying MCP plan -> {jy_plan_path}")

            state = {
                "job_slug": job_slug,
                "status": "succeeded",
                **metadata,
                "bundle_sha256": digest,
                "encoder_used": exec_res.encoder_used,
                "cache_hits": exec_res.cache_hits,
                "total_acts": exec_res.total_acts,
                "elapsed_sec": exec_res.elapsed_sec,
                "local_mp4_path": str(exec_res.mp4_path),
                "git_artifacts": git_artifacts,
                "qa_ok": bool(exec_res.qa_summary.get("ok", False)),
                "received_at": received_at,
                "blender_preview_at": proof_at,
                "render_started_at": render_started_at,
                "render_finished_at": render_finished_at,
                "completed_at": _utc_now(),
            }
            if exec_res.artifacts.get("acts_manifest"):
                state["local_acts_manifest_path"] = str(exec_res.artifacts["acts_manifest"])
            if local_jianying_plan_path:
                state["local_jianying_plan_path"] = local_jianying_plan_path
            state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"[maker2] Job '{job_slug}' succeeded in {exec_res.elapsed_sec:.1f}s -> {exec_res.mp4_path}")
        except WaitingBlender as exc:
            pending = {"blender_pending":"blender_pending.json"}
            pending.update({"blender_"+p["act"]:p["preview"] for p in exc.pending})
            for name in set(pending.values()):
                shutil.copy2(mp4_job_dir/name,res_dir/name)
            state = dict(job_slug=job_slug, status="waiting_blender", bundle_sha256=digest,
                         received_at=received_at, blender_preview_at=proof_at or _utc_now(),
                         scenes=exc.pending,git_artifacts=pending,render_mode=manifest.render_mode)
            state_file.write_text(json.dumps(state,indent=2),encoding="utf8")
            log(str(exc))
        except WaitingMedia as exc:
            state = dict(job_slug=job_slug, status="waiting_media", bundle_sha256=digest, error=str(exc))
            state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            log(str(exc))
        except Exception as exc:
            state = {
                "job_slug": job_slug,
                "status": "failed",
                "bundle_sha256": digest,
                "error": str(exc),
                "completed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            }
            state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"[maker2] Job '{job_slug}' FAILED: {exc}")

        names = ["rendered_state.json", *state.get("git_artifacts", {}).values()]
        if (res_dir / ".gitattributes").exists():
            names.append(".gitattributes")
        paths = [f"results/{job_slug}/{name}" for name in names]
        _run_git(repo_dir, "add", "--", *paths)
        if _run_git(repo_dir, "status", "--porcelain", "--", *paths).stdout.strip():
            _run_git(
                repo_dir,
                "commit",
                "-m",
                f"result({job_slug}): {state['status']} [{digest[:8]}]",
                "--only", "--", *paths,
            )
            if sync_remote:
                _run_git(repo_dir, "push")
        processed.append(state)

    return processed


def watch_git_repo(
    repo_dir: Path,
    *,
    only_job: str | None = None,
    poll_interval_sec: float = 20.0,
    settings: Maker2Settings | None = None,
    mp4_output_root: Path | None = None,
    sync_remote: bool = True,
    encoder_override: str | None = None,
    workers_override: int | None = None,
    export_acts: bool | None = None,
    jianying_plan: bool = False,
    jianying_kind: str = "editor",
    on_log: Callable[[str], None] | None = None,
) -> None:
    """Continuously watch a shared Gitee/GitHub jobs repo and render any new/updated jobs."""
    log = on_log or (lambda msg: None)
    scope = f" | only job={only_job}" if only_job is not None else ""
    log(f"[maker2] Watching Git jobs repo: {repo_dir}{scope} (poll every {poll_interval_sec}s)...")
    while True:
        process_git_jobs_once(
            repo_dir,
            only_job=only_job,
            settings=settings,
            mp4_output_root=mp4_output_root,
            sync_remote=sync_remote,
            encoder_override=encoder_override,
            workers_override=workers_override,
            export_acts=export_acts,
            jianying_plan=jianying_plan,
            jianying_kind=jianying_kind,
            on_log=log,
        )
        time.sleep(poll_interval_sec)
