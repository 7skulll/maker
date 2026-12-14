"""Stage 2 tests: 30s 1080x1920 short video from image + clip + voiceover, preview approval gate, and SHA-256 verification."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from libs.media_kit import probe_media, read_subtitles


def test_stage2_short_video_30s_1080x1920_preview_approval_and_final(
    app_env: dict[str, Any], sample_media_dir: Path, tmp_path: Path
) -> None:
    client = app_env["client"]
    worker = app_env["worker"]

    proj = client.post("/v1/projects", json={"name": "Coffee Video"}).json()
    pid = proj["project_id"]
    tok = proj["api_token"]
    headers = {"X-Project-Token": tok}

    # Upload product photo, demo video clip, and 30s human voiceover
    a_img = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()
    a_vid = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("demo_clip.mp4", (sample_media_dir / "demo_clip.mp4").read_bytes(), "video/mp4")},
        data={"role_hint": "video_source"},
        headers=headers,
    ).json()
    a_vox = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("voice_30s.wav", (sample_media_dir / "voice_30s.wav").read_bytes(), "audio/wav")},
        data={"role_hint": "voiceover"},
        headers=headers,
    ).json()

    # Submit 30s 1080x1920 short video job with manual preview approval
    req = {
        "schema_version": 1,
        "brief": {
            "goal": "展示手冲咖啡壶的三项易用功能",
            "audience": "第一次购买手冲器具的用户",
            "language": "zh-CN",
            "requirements": ["保留产品名称", "不补写未提供的性能数据"],
            "locked_copy": ["600 mL"],
            "script": "手冲咖啡壶容量600 mL。细口鹅颈壶嘴控水稳定。防烫手柄单手轻松注水。",
        },
        "assets": [
            {"asset_id": a_img["asset_id"], "role": "product_photo"},
            {"asset_id": a_vid["asset_id"], "role": "video_source"},
            {"asset_id": a_vox["asset_id"], "role": "voiceover"},
        ],
        "outputs": [
            {
                "output_id": "video",
                "kind": "short_video",
                "width_px": 1080,
                "height_px": 1920,
                "target_duration_ms": 30000,
                "fps": 30,
            }
        ],
        "approval": {"plan": "auto", "preview": "manual"},
    }
    resp = client.post(f"/v1/projects/{pid}/jobs", json=req, headers=headers)
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]

    # Run worker -> should render preview (540x960) and pause at awaiting_approval
    worker.drain_until_idle()
    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "awaiting_approval"
    assert job["current_stage"] == "preview"
    assert job["release_revision"] == 0  # No final release yet!

    preview_arts = [a for a in job["outputs"]["video"]["artifacts"] if a["stage"] == "preview"]
    assert any(a["role"] == "video_preview" and a["width_px"] == 540 and a["height_px"] == 960 for a in preview_arts)

    # Stale approval (wrong plan_revision) -> 409 Conflict
    stale_resp = client.post(
        f"/v1/jobs/{job_id}/approvals",
        json={"stage": "preview", "plan_revision": 99, "decision": "approve", "actor": "human"},
        headers=headers,
    )
    assert stale_resp.status_code == 409

    # Valid approval -> worker renders 1080x1920 final MP4, cover, SRT, timeline
    ok_resp = client.post(
        f"/v1/jobs/{job_id}/approvals",
        json={"stage": "preview", "plan_revision": job["plan_revision"], "decision": "approve", "actor": "human"},
        headers=headers,
    )
    assert ok_resp.status_code == 200
    worker.drain_until_idle()

    final_job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert final_job["status"] == "succeeded"
    assert final_job["release_revision"] == 1

    # Verify manifest and download + probe final MP4 and SRT
    manifest = client.get(f"/v1/jobs/{job_id}/manifest", headers=headers).json()
    final_mp4_entry = next(a for a in manifest["artifacts"] if a["role"] == "video_final")
    final_srt_entry = next(a for a in manifest["artifacts"] if a["role"] == "subtitles_srt" and a["stage"] == "final")
    final_cover_entry = next(a for a in manifest["artifacts"] if a["role"] == "cover" and a["stage"] == "final")

    mp4_bytes = client.get(final_mp4_entry["download_url"], headers=headers).content
    assert hashlib.sha256(mp4_bytes).hexdigest() == final_mp4_entry["sha256"]
    mp4_local = tmp_path / "final.mp4"
    mp4_local.write_bytes(mp4_bytes)

    probed = probe_media(mp4_local)
    assert probed["width"] == 1080
    assert probed["height"] == 1920
    assert probed["pix_fmt"] == "yuv420p"
    assert probed["has_audio"] is True
    assert 28.0 <= float(probed["duration_sec"]) <= 31.5

    srt_bytes = client.get(final_srt_entry["download_url"], headers=headers).content
    srt_local = tmp_path / "final.srt"
    srt_local.write_bytes(srt_bytes)
    cues = read_subtitles(srt_local, subtitle_format="srt")
    assert len(cues) >= 1
    assert "600 mL" in " ".join(c["text"] for c in cues)

    cover_bytes = client.get(final_cover_entry["download_url"], headers=headers).content
    assert cover_bytes.startswith(b"\x89PNG")
