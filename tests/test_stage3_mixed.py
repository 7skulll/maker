"""Stage 3 tests: mixed delivery (5 cards + 1 video + article), single-page edit partial invalidation, and partial_success."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image


def test_stage3_mixed_delivery_and_single_page_edit_preserves_video(
    app_env: dict[str, Any], sample_media_dir: Path
) -> None:
    client = app_env["client"]
    worker = app_env["worker"]

    proj = client.post("/v1/projects", json={"name": "Mixed Campaign"}).json()
    pid, tok = proj["project_id"], proj["api_token"]
    headers = {"X-Project-Token": tok}

    a_img = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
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
            "goal": "手冲咖啡壶三项易用功能",
            "audience": "新手用户",
            "requirements": ["600 mL 黄金容量", "鹅颈细口控水", "防烫手柄"],
            "locked_copy": ["600 mL"],
        },
        "assets": [
            {"asset_id": a_img["asset_id"], "role": "product_photo"},
            {"asset_id": a_vox["asset_id"], "role": "voiceover"},
        ],
        "outputs": [
            {
                "output_id": "video",
                "kind": "short_video",
                "width_px": 720,
                "height_px": 1280,
                "target_duration_ms": 4000,
                "fps": 24,
            },
            {
                "output_id": "cards",
                "kind": "carousel",
                "width_px": 1080,
                "height_px": 1440,
                "page_count": 5,
            },
            {
                "output_id": "article",
                "kind": "article",
            },
        ],
        "approval": {"plan": "auto", "preview": "auto"},
    }
    job_id = client.post(f"/v1/projects/{pid}/jobs", json=req, headers=headers).json()["job_id"]
    worker.drain_until_idle()

    j1 = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j1["status"] == "succeeded"
    assert j1["outputs"]["video"]["status"] == "succeeded"
    assert j1["outputs"]["cards"]["status"] == "succeeded"
    assert j1["outputs"]["article"]["status"] == "succeeded"

    video_plan_rev_before = j1["outputs"]["video"]["plan_revision"]
    video_rel_rev_before = j1["outputs"]["video"]["release_revision"]
    video_mp4_art_before = next(
        a["artifact_id"] for a in j1["outputs"]["video"]["artifacts"] if a["role"] == "video_final"
    )

    # Verify 5 PNG cards at 1080x1440
    card_arts = [a for a in j1["outputs"]["cards"]["artifacts"] if a["role"].startswith("card_page_")]
    assert len(card_arts) == 5
    first_png = client.get(card_arts[0]["download_url"], headers=headers).content
    with Image.open(io.BytesIO(first_png)) as im:
        assert im.size == (1080, 1440)

    # Edit ONLY page_2 of cards -> video must remain untouched at its original revision & artifact ID!
    rev_resp = client.post(
        f"/v1/jobs/{job_id}/revisions",
        json={
            "base_plan_revision": j1["plan_revision"],
            "output_id": "cards",
            "page_edits": {"page_2": {"headline": "修订后的第二页标题 600 mL"}},
            "actor": "editor",
        },
        headers=headers,
    )
    assert rev_resp.status_code == 200
    worker.drain_until_idle()

    j2 = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j2["status"] == "succeeded"
    assert j2["plan_revision"] == 2
    # Video output preserved!
    assert j2["outputs"]["video"]["plan_revision"] == video_plan_rev_before
    assert j2["outputs"]["video"]["release_revision"] == video_rel_rev_before
    video_mp4_art_after = next(
        a["artifact_id"] for a in j2["outputs"]["video"]["artifacts"] if a["role"] == "video_final"
    )
    assert video_mp4_art_after == video_mp4_art_before
    # Carousel re-rendered with cache hits for the 4 unchanged pages!
    assert j2["outputs"]["cards"]["plan_revision"] == 2
    assert j2["outputs"]["cards"]["quality_report"]["measurements"]["cache_hits"] == 4

    # Download release ZIP and verify manifest + files inside
    zip_bytes = client.get(f"/v1/jobs/{job_id}/manifest?format=zip", headers=headers).content
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        assert "manifest.json" in names
        assert any(n.startswith("video/") and n.endswith(".mp4") for n in names)
        assert any(n.startswith("cards/") and n.endswith(".png") for n in names)
        assert any(n.startswith("article/") and n.endswith(".html") for n in names)


def test_stage3_partial_success_allows_downloading_succeeded_output(
    app_env: dict[str, Any], sample_media_dir: Path
) -> None:
    client = app_env["client"]
    worker = app_env["worker"]

    proj = client.post("/v1/projects", json={"name": "Partial Success"}).json()
    pid, tok = proj["project_id"], proj["api_token"]
    headers = {"X-Project-Token": tok}

    a_img = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()

    # strict_template=True with max_chars_per_page=20 and long text causes cards to fail QA,
    # while article succeeds!
    req = {
        "schema_version": 1,
        "brief": {
            "goal": "这是一个非常非常长的产品介绍文案，一定会超过二十个字符的严格模板限制，用于验证部分成功时其他产物仍然可以下载",
            "locked_copy": ["600 mL"],
        },
        "assets": [{"asset_id": a_img["asset_id"], "role": "product_photo"}],
        "outputs": [
            {
                "output_id": "cards",
                "kind": "carousel",
                "width_px": 600,
                "height_px": 800,
                "page_count": 2,
                "strict_template": True,
                "max_chars_per_page": 20,
            },
            {"output_id": "article", "kind": "article"},
        ],
        "approval": {"plan": "auto", "preview": "auto"},
    }
    job_id = client.post(f"/v1/projects/{pid}/jobs", json=req, headers=headers).json()["job_id"]
    worker.drain_until_idle()

    j = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j["status"] == "partial_success"
    assert j["outputs"]["cards"]["status"] == "failed"
    assert j["outputs"]["article"]["status"] == "succeeded"

    # Succeeded article artifacts remain downloadable
    art_html = next(a for a in j["outputs"]["article"]["artifacts"] if a["role"] == "article_html")
    r_dl = client.get(art_html["download_url"], headers=headers)
    assert r_dl.status_code == 200
    assert "600 mL" in r_dl.text
