"""Git-based asynchronous job bus for Maker1 (Mac -> Gitee/GitHub -> Maker2 Windows)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from maker.maker1.bundler import load_manifest, validate_bundle_files, write_handoff_readme


def _run_git(repo_dir: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def compute_bundle_digest(bundle_dir: Path) -> str:
    """Compute a deterministic SHA-256 over all portable bundle files."""
    h = hashlib.sha256()
    skip_dirs = {"_layer1_stills", "output", "_work", "__pycache__", ".git"}
    # WindowsPath sorts case-insensitively. Use the same byte order for marked jobs on both hosts.
    order = (lambda f: f.relative_to(bundle_dir).as_posix()) if (bundle_dir / ".gitattributes").is_file() else None
    for fp in sorted(bundle_dir.rglob("*"), key=order):
        if not fp.is_file():
            continue
        rel = fp.relative_to(bundle_dir)
        if any(part in skip_dirs or part.startswith(".") for part in rel.parts):
            continue
        if rel.name == "job_trigger.json":
            continue
        h.update(rel.as_posix().encode("utf-8"))
        h.update(b"\0")
        with fp.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        h.update(b"\0")
    return h.hexdigest()


def init_jobs_repo(repo_dir: Path) -> Path:
    """Ensure standard .gitignore (blocking large MP4/MOV/WAV from Git history), jobs/, results/, and README.md."""
    repo_dir = Path(repo_dir).resolve()
    (repo_dir / "jobs").mkdir(parents=True, exist_ok=True)
    (repo_dir / "results").mkdir(parents=True, exist_ok=True)
    (repo_dir / "jobs" / ".gitkeep").touch(exist_ok=True)
    (repo_dir / "results" / ".gitkeep").touch(exist_ok=True)

    gitignore = repo_dir / ".gitignore"
    rules = [
        "# Never commit large rendered videos or raw intermediates into Git history",
        "*.mp4",
        "*.mov",
        "*.mkv",
        "*.webm",
        "*.avi",
        "*.wav",
        "*.aiff",
        "_work/",
        "_layer1_stills/",
        "local_outputs/",
        ".DS_Store",
        "__pycache__/",
    ]
    if not gitignore.exists():
        gitignore.write_text("\n".join(rules) + "\n", encoding="utf-8")

    readme = repo_dir / "README.md"
    if not readme.exists():
        readme.write_text(
            "# Maker Jobs Shared Bus (Mac Maker1 <-> Windows Maker2)\n\n"
            "- `jobs/<job_slug>/`: Mac `maker1 push-git` 推送的渲染工单（HTML / 底板 PNG / 主音轨 `.m4a` / `render_manifest.json`）\n"
            "- `results/<job_slug>/`: Windows `maker2 watch-git` 渲染完成后回传的审片产物（`contact_sheet.png` / `cover.png` / `qa_report.json` / `.srt`）\n"
            "- 大体积终片 `.mp4` 默认保存在 Windows 本地 `local_outputs/`（不进入 Git 历史，避免触发 100MB 仓库限制）。\n",
            encoding="utf-8",
        )
    return repo_dir


def push_bundle_to_git(
    bundle_dir: Path,
    repo_dir: Path,
    *,
    render_mode: str | None = None,
    push_remote: bool = True,
) -> dict[str, Any]:
    """Copy a validated render bundle into <repo>/jobs/<job_slug>/ and commit + push to Gitee/GitHub."""
    bundle_dir = Path(bundle_dir).resolve()
    repo_dir = Path(repo_dir).resolve()
    manifest = load_manifest(bundle_dir)
    missing = validate_bundle_files(bundle_dir, manifest)
    if missing:
        raise FileNotFoundError(f"Bundle missing referenced files: {missing}")

    if (manifest.schema_version == 2 or any(a.blender_scene for a in manifest.acts)) and render_mode == "final" and manifest.render_mode != "final":
        raise ValueError("Compile an approved final edit first")
    if render_mode:
        manifest = manifest.model_copy(update={"render_mode": render_mode})

    from .motion_gate import verify_release
    verify_release(bundle_dir, render_mode)
    init_jobs_repo(repo_dir)
    if push_remote:
        _run_git(repo_dir, "pull", "--rebase", check=False)

    dest_job_dir = repo_dir / "jobs" / manifest.job_slug
    if dest_job_dir.exists():
        shutil.rmtree(dest_job_dir)
    dest_job_dir.mkdir(parents=True, exist_ok=True)

    skip_dirs = {"_layer1_stills", "output", "_work", "__pycache__", ".git"}
    for fp in sorted(bundle_dir.rglob("*")):
        if not fp.is_file():
            continue
        rel = fp.relative_to(bundle_dir)
        if any(part in skip_dirs or part.startswith(".") for part in rel.parts):
            continue
        if rel.parts[0] == "media" or fp.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".wav"}:
            continue
        if not fp.resolve().is_relative_to(bundle_dir.resolve()):
            raise ValueError(f"Outside bundle: {rel}")
        target = dest_job_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(fp, target)

    # Write updated manifest (in case render_mode was overridden) + HANDOFF.md
    (dest_job_dir / "render_manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    write_handoff_readme(dest_job_dir, manifest)

    (dest_job_dir / ".gitattributes").write_bytes(b"* -text\n")
    digest = compute_bundle_digest(dest_job_dir)
    trigger = {
        "job_slug": manifest.job_slug,
        "render_mode": manifest.render_mode,
        "bundle_sha256": digest,
        "submitted_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    (dest_job_dir / "job_trigger.json").write_text(json.dumps(trigger, ensure_ascii=False, indent=2), encoding="utf-8")

    paths = [".gitignore", "README.md", f"jobs/{manifest.job_slug}"]
    _run_git(repo_dir, "add", "--", *paths)
    status = _run_git(repo_dir, "status", "--porcelain", "--", *paths).stdout.strip()
    committed = False
    if status:
        _run_git(repo_dir, "commit", "-m", f"job({manifest.job_slug}): submit {manifest.render_mode} [{digest[:8]}]", "--only", "--", *paths)
        committed = True
    if push_remote:
        _run_git(repo_dir, "push")

    return {
        "job_slug": manifest.job_slug,
        "bundle_sha256": digest,
        "repo_job_dir": str(dest_job_dir),
        "committed": committed,
        "pushed": push_remote,
    }


def pull_result_from_git(job_slug: str, repo_dir: Path, *, pull_remote: bool = True) -> dict[str, Any]:
    """Pull latest results from shared Git repo and return paths to contact_sheet, cover, and QA report."""
    repo_dir = Path(repo_dir).resolve()
    if pull_remote:
        _run_git(repo_dir, "pull", "--rebase", check=False)
    res_dir = repo_dir / "results" / job_slug
    state_file = res_dir / "rendered_state.json"
    if not state_file.exists():
        return {"ready": False, "job_slug": job_slug, "results_dir": str(res_dir)}
    state = json.loads(state_file.read_text(encoding="utf-8"))
    from .motion_feedback import feedback
    motion = feedback(repo_dir/"jobs"/job_slug, res_dir, state)
    return {
        **({"motion_feedback": motion} if motion else {}),
        "ready": state.get("status") == "succeeded",
        "job_slug": job_slug,
        "results_dir": str(res_dir),
        "state": state,
    }
