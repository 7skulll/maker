"""Read only advisory motion data for the current Gitee job."""

import json
from maker.protocol.media import sha256


def feedback(job, results, state):
    from .git_sync import compute_bundle_digest

    artifacts = state.get("git_artifacts", {})
    if state.get("status") != "succeeded" or "qa_report" not in artifacts:
        return None
    if artifacts["qa_report"] != "qa_report.json":
        return {"status": "unavailable"}
    try:
        qa = json.loads((results / "qa_report.json").read_bytes())
        motion = qa.get("motion_scan")
        if not motion or motion.get("status") != "measured":
            return motion
        if (
            compute_bundle_digest(job) != state["bundle_sha256"]
            or motion["manifest_sha256"] != sha256(job / "render_manifest.json")
            or motion["actions_sha256"] != sha256(job / "actions.json")
            or qa["job_slug"] != state["job_slug"]
            or qa["render_mode"] != state["render_mode"]
            or state.get("mp4_sha256", motion["video_sha256"]) != motion["video_sha256"]
        ):
            return {"status": "stale"}
        sheet = None
        if motion.get("sheet"):
            path = results / "motion_peaks.jpg"
            if (
                artifacts.get("motion_peaks") != path.name
                or motion["sheet"] != path.name
                or sha256(path) != motion["sheet_sha256"]
            ):
                return {"status": "stale"}
            sheet = str(path)
        return dict(
            status="measured",
            fps=motion["fps"],
            sheet=sheet,
            inspect=[e for e in motion["events"] if e["status"] != "near"],
            tracks={
                k: [r for r in rows if r["status"] != "within"]
                for k, rows in motion.get("tracks", {}).items()
            },
        )
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return {"status": "unavailable"}
