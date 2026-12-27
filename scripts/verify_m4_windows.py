"""Run inside the standalone M4 handoff directory using the maker2 venv."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from libs.media_kit import detect_hw_encoders
from maker.maker1.git_sync import compute_bundle_digest
from maker.maker2.engine import HardwareRenderEngine
from maker.maker2.config import Maker2Settings
from maker.maker2.git_sync import process_git_jobs_once, staged_job
from maker.protocol.media import sha256

SLUG = "m4_video_preflight_v2"
EXPECTED = "2b7a3e4664eb1a327ea88135c7d7ee9c1835cb587186426deddf918ef58cc1bc"


def main(repo):
    if os.name != "nt":
        raise SystemExit("Windows maker2 only")
    kit = Path(__file__).resolve().parent
    cfg = Maker2Settings(media_library=kit, worker_budget=4, default_workers=4)
    from maker.maker2.cli import doctor

    doctor()
    import playwright.sync_api

    with playwright.sync_api.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).is_file():
            raise RuntimeError("Chromium is missing")
    if detect_hw_encoders(probe_hardware=True)["preferred_h264"] != "h264_nvenc":
        raise RuntimeError("NVENC unavailable")

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(repo), *args], text=True
        ).strip()

    if git("status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError(
            "Commit or stash tracked changes in makerjobs before running"
        )
    git("pull", "--ff-only")
    job = repo / "jobs" / SLUG
    if compute_bundle_digest(job) != EXPECTED:
        raise ValueError("Unexpected job revision")
    result = repo / "results" / SLUG
    local = repo / "local_outputs" / SLUG
    local.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=local) as scratch:
        cfg.data_dir = Path(scratch) / "data"
        engine = HardwareRenderEngine(cfg)
        with staged_job(job, EXPECTED, kit, scratch) as stage:
            original = (stage / "render_manifest.json").read_text(encoding="utf8")
            runs = []
            for label, expected in [("cold", 0), ("repeat", 2), ("replace_B", 1)]:
                if label == "replace_B":
                    data = json.loads(original)
                    data["acts"][1]["video_clips"][0]["media_path"] = data["acts"][0][
                        "video_clips"
                    ][0]["media_path"]
                    (stage / "render_manifest.json").write_text(
                        json.dumps(data), encoding="utf8"
                    )
                output = engine.execute_bundle(
                    stage, Path(scratch) / label, workers_override=4
                )
                qa = output.qa_summary
                if (
                    not qa["ok"]
                    or qa["actual_frames"] != 180
                    or output.cache_hits != expected
                    or "h264_nvenc" not in output.encoder_used
                ):
                    raise RuntimeError(f"{label} failed: {qa}")
                runs.append(
                    dict(
                        run=label,
                        frames=qa["actual_frames"],
                        cache_hits=output.cache_hits,
                        encoder=output.encoder_used,
                        elapsed=output.elapsed_sec,
                    )
                )
        process_git_jobs_once(
            repo,
            settings=cfg,
            only_job=SLUG,
            workers_override=4,
            sync_remote=False,
            on_log=print,
        )
        state = json.loads((result / "rendered_state.json").read_text(encoding="utf8"))
        if (
            state["status"] != "succeeded"
            or state["bundle_sha256"] != EXPECTED
            or not state["qa_ok"]
        ):
            raise RuntimeError(str(state))
        video = local / f"{SLUG}_preview.mp4"
        qa = json.loads((result / "qa_report.json").read_text(encoding="utf8"))
        lufs = qa["loudness"]["integrated_lufs"]
        if qa["actual_frames"] != 180 or abs(lufs + 14) > 1:
            raise RuntimeError(f"Check QA and loudness {lufs}")
        for frame in (40, 41, 89, 90):
            subprocess.run(
                [
                    cfg.ffmpeg_bin,
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(video),
                    "-vf",
                    f"select=eq(n\\,{frame}),scale=640:-2",
                    "-frames:v",
                    "1",
                    str(result / f"cut_{frame}.png"),
                ],
                check=True,
            )
        evidence = dict(runs=runs, sha256=sha256(video), lufs=lufs)
        (result / "cache_probe.json").write_text(
            json.dumps(evidence, indent=2), encoding="utf8"
        )
        git("add", f"results/{SLUG}")
        if git("diff", "--cached", "--name-only"):
            git(
                "commit",
                "-m",
                f"result({SLUG}): cache probes and cut frames",
                "--",
                f"results/{SLUG}",
            )
        git("push")
        print(video, evidence)


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "D:/makerjobs").resolve())
