"""Integration tests for libs.motion_kit capabilities in Maker: Ken Burns motion, transitions, burned subtitles, and contact sheet."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def test_video_with_ken_burns_motion_transitions_burned_subtitles_and_contact_sheet(
    app_env: dict[str, Any], sample_media_dir: Path
) -> None:
    client = app_env["client"]
    worker = app_env["worker"]

    proj = client.post("/v1/projects", json={"name": "Motion Video"}).json()
    pid, tok = proj["project_id"], proj["api_token"]
    headers = {"X-Project-Token": tok}

    a_img1 = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()
    a_img2 = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("detail.png", (sample_media_dir / "detail.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()
    a_vox = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("voice_4s.wav", (sample_media_dir / "voice_4s.wav").read_bytes(), "audio/wav")},
        data={"role_hint": "voiceover"},
        headers=headers,
    ).json()

    req = {
        "schema_version": 1,
        "brief": {
            "goal": "动效短视频测试",
            "script": "第一句台词展示产品全貌。第二句台词展示细节工艺。",
            "locked_copy": ["产品全貌"],
        },
        "assets": [
            {"asset_id": a_img1["asset_id"], "role": "product_photo"},
            {"asset_id": a_img2["asset_id"], "role": "product_photo"},
            {"asset_id": a_vox["asset_id"], "role": "voiceover"},
        ],
        "outputs": [
            {
                "output_id": "motion_vid",
                "kind": "short_video",
                "width_px": 540,
                "height_px": 960,
                "target_duration_ms": 4000,
                "fps": 24,
                "image_motion": "zoom_in",
                "transition": "fade",
                "transition_sec": 0.4,
                "burn_subtitles": True,
                "subtitle_preset": "clean_box",
                "generate_contact_sheet": True,
            }
        ],
        "approval": {"plan": "auto", "preview": "auto"},
    }
    job_id = client.post(f"/v1/projects/{pid}/jobs", json=req, headers=headers).json()["job_id"]
    worker.drain_until_idle()

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "succeeded"

    manifest = client.get(f"/v1/jobs/{job_id}/manifest", headers=headers).json()
    roles = {a["role"] for a in manifest["artifacts"] if a["stage"] == "final"}
    assert "video_final" in roles
    assert "contact_sheet" in roles
    assert "subtitles_ass" in roles
    assert "subtitles_srt" in roles

    cs_art = next(a for a in manifest["artifacts"] if a["role"] == "contact_sheet")
    cs_bytes = client.get(cs_art["download_url"], headers=headers).content
    assert cs_bytes.startswith(b"\x89PNG")
