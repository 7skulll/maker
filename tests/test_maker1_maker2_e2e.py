"""End-to-end tests for Maker1 (Mac bundler/auditor/client) <-> Maker2 (Windows GPU/CPU render server)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from libs.media_kit import synthesize_pulse_wav, verify_video_output
from maker.maker1.bundler import audit_bundle, pack_bundle
from maker.maker1.client import Maker2Client
from maker.maker2.config import Maker2Settings
from maker.maker2.server import create_maker2_app
from maker.protocol.render_bundle import ActRenderSpec, AudioMixSpec, ColorGradeSpec, RenderManifest, SubtitleCueSpec

OPAQUE_HTML = """<!DOCTYPE html>
<html><body style="margin:0;background:#080C14;color:#F8FAFC;font-family:sans-serif;overflow:hidden;">
<div id="box" data-safe-zone="true" data-overflow-check="true" style="position:absolute;left:15%;top:20%;width:70%;height:60%;display:flex;align-items:center;justify-content:center;font-size:28px;">0</div>
<script>
window.seekFrame = function(frame, fps) {
  document.getElementById('box').textContent = 'ACT1 F' + frame;
};
</script></body></html>"""

OVERLAY_HTML = """<!DOCTYPE html>
<html><body style="margin:0;background:transparent;color:#F59E0B;font-family:sans-serif;overflow:hidden;">
<div id="ov" data-safe-zone="true" data-overflow-check="true" style="position:absolute;left:15%;top:30%;width:70%;height:40%;display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:700;">OV</div>
<script>
window.seekFrame = function(frame, fps) {
  document.getElementById('ov').textContent = 'HYBRID F' + frame;
};
</script></body></html>"""


def test_render_manifest_rejects_absolute_paths() -> None:
    with pytest.raises(ValidationError):
        ActRenderSpec(act_id="bad_mac", html_path="/Users/macbook/Desktop/scene.html", duration_frames=12)
    with pytest.raises(ValidationError):
        ActRenderSpec(act_id="bad_win", html_path="C:\\render\\scene.html", duration_frames=12)
    with pytest.raises(ValidationError):
        ActRenderSpec(act_id="bad_escape", html_path="../secret.html", duration_frames=12)


@pytest.mark.usefixtures("transport_only")
def test_maker1_to_maker2_full_e2e_with_cache_and_auth(tmp_path: Path) -> None:
    # 1. Maker1 prepares portable relative-path bundle
    bundle_dir = tmp_path / "demo_bundle"
    (bundle_dir / "scenes").mkdir(parents=True)
    (bundle_dir / "plates").mkdir(parents=True)
    (bundle_dir / "audio").mkdir(parents=True)

    (bundle_dir / "scenes" / "act1.html").write_text(OPAQUE_HTML, encoding="utf-8")
    (bundle_dir / "scenes" / "act2_ov.html").write_text(OVERLAY_HTML, encoding="utf-8")
    Image.new("RGB", (320, 180), (14, 24, 42)).save(bundle_dir / "plates" / "plate1.png")
    synthesize_pulse_wav(bundle_dir / "audio" / "master.wav", bpm=110.0, duration_sec=1.5)

    manifest = RenderManifest(
        project_name="E2E Dual-Machine Demo",
        job_slug="e2e_dual_demo",
        width=320,
        height=180,
        fps=12,
        render_mode="final",
        encoder="auto",
        alpha_codec="qtrle",
        workers=2,
        acts=[
            ActRenderSpec(act_id="act1", mode="opaque_html", html_path="scenes/act1.html", duration_frames=8),
            ActRenderSpec(
                act_id="act2",
                mode="hybrid_overlay",
                html_path="scenes/act2_ov.html",
                plate_path="plates/plate1.png",
                duration_frames=8,
                transition_in="fade",
                transition_sec=0.2,
            ),
        ],
        audio=AudioMixSpec(master_audio_path="audio/master.wav"),
        color_grade=ColorGradeSpec(enabled=True, contrast=1.03, vignette=0.15, grain=2.0),
        subtitles=[SubtitleCueSpec(start_sec=0.0, end_sec=1.0, text="Maker1 -> Maker2 E2E")],
        contact_sheet_cols=2,
        contact_sheet_rows=2,
    )
    (bundle_dir / "render_manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    # 2. Maker1 Layer 1 DOM audit & portable zip packing
    audit = audit_bundle(bundle_dir)
    assert audit["ok"] is True
    zip_path = pack_bundle(bundle_dir, tmp_path / "demo_bundle.zip")
    assert zip_path.exists()
    assert (bundle_dir / "HANDOFF.md").exists()

    # 3. Boot Maker2 server (with X-API-Key protection & live background render thread)
    m2_settings = Maker2Settings(
        data_dir=tmp_path / "maker2_data",
        api_key="test-secret-key",
        default_workers=2,
    )
    m2_app = create_maker2_app(m2_settings, start_worker=True)

    with TestClient(m2_app) as tc:
        # Unauthorized request must be rejected
        assert tc.get("/v1/health").status_code == 401

        client = Maker2Client(base_url="http://testserver", api_key="test-secret-key", client=tc)
        health = client.health()
        assert health["status"] == "ok"
        assert "libx264" in health["hw_encoders"]["available"]

        # Submit bundle #1 -> cold render
        job1 = client.submit_bundle(zip_path)
        done1 = client.wait_for_job(job1.job_id, poll_interval_sec=0.2, timeout_sec=120.0)
        assert done1.status == "succeeded", done1.error
        assert done1.cache_hits == 0
        assert "video" in done1.artifacts and "contact_sheet" in done1.artifacts

        # Pull deliverables back to Maker1
        pulled = client.pull_deliverables(done1.job_id, tmp_path / "pulled1")
        assert pulled["video"].exists()
        assert pulled["contact_sheet"].exists()
        assert pulled["qa_report"].exists()
        ver = verify_video_output(
            pulled["video"],
            expected_width=320,
            expected_height=180,
            expected_pix_fmt="yuv420p",
            require_audio=True,
        )
        assert ver["ok"] is True, ver["issues"]

        # Submit identical bundle #2 -> BOTH acts must hit Maker2 act_cache!
        job2 = client.submit_bundle(zip_path)
        done2 = client.wait_for_job(job2.job_id, poll_interval_sec=0.2, timeout_sec=120.0)
        assert done2.status == "succeeded", done2.error
        assert done2.cache_hits == 2


@pytest.mark.usefixtures("transport_only")
def test_maker1_push_git_to_maker2_watch_git_e2e(tmp_path: Path) -> None:
    import subprocess
    from maker.maker1.git_sync import pull_result_from_git, push_bundle_to_git
    from maker.maker2.git_sync import process_git_jobs_once

    # Create a bare Git remote simulating https://gitee.com/guanyue-li/makerjobs
    bare_remote = tmp_path / "makerjobs.git"
    subprocess.run(["git", "init", "--bare", str(bare_remote)], check=True, capture_output=True)

    mac_repo = tmp_path / "mac_makerjobs"
    win_repo = tmp_path / "win_makerjobs"
    subprocess.run(["git", "clone", str(bare_remote), str(mac_repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(mac_repo), "config", "user.email", "mac@test.local"], check=True)
    subprocess.run(["git", "-C", str(mac_repo), "config", "user.name", "Maker1"], check=True)

    # Prepare a minimal 1-act bundle on Mac
    bundle_dir = tmp_path / "git_bundle"
    (bundle_dir / "scenes").mkdir(parents=True)
    (bundle_dir / "scenes" / "act1.html").write_text(OPAQUE_HTML, encoding="utf-8")
    manifest = RenderManifest(
        project_name="Git Bus Demo",
        job_slug="git_bus_demo",
        width=320,
        height=180,
        fps=12,
        render_mode="final",
        encoder="auto",
        workers=1,
        acts=[ActRenderSpec(act_id="act1", mode="opaque_html", html_path="scenes/act1.html", duration_frames=6)],
        color_grade=ColorGradeSpec(enabled=False),
        contact_sheet_cols=2,
        contact_sheet_rows=1,
    )
    (bundle_dir / "render_manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    # 1. Maker1 (Mac) pushes job to bare remote
    push_res = push_bundle_to_git(bundle_dir, mac_repo, push_remote=True)
    assert push_res["committed"] is True

    # 2. Maker2 (Windows) clones remote and runs one watch-git pass
    subprocess.run(["git", "clone", str(bare_remote), str(win_repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(win_repo), "config", "user.email", "win@test.local"], check=True)
    subprocess.run(["git", "-C", str(win_repo), "config", "user.name", "Maker2"], check=True)

    m2_settings = Maker2Settings(data_dir=tmp_path / "m2_git_data", default_workers=1)
    processed = process_git_jobs_once(win_repo, settings=m2_settings, sync_remote=True)
    assert len(processed) == 1
    assert processed[0]["status"] == "succeeded"
    assert Path(processed[0]["local_mp4_path"]).exists()

    # Running again immediately must skip already-rendered digest (0 new renders)
    processed_again = process_git_jobs_once(win_repo, settings=m2_settings, sync_remote=True)
    assert processed_again == []

    # 3. Maker1 (Mac) pulls Contact Sheet & QA report back from remote
    pulled = pull_result_from_git("git_bus_demo", mac_repo, pull_remote=True)
    assert pulled["ready"] is True
    assert pulled["state"]["qa_ok"] is True
    assert (mac_repo / "results" / "git_bus_demo" / pulled["state"]["git_artifacts"]["contact_sheet"]).exists()
