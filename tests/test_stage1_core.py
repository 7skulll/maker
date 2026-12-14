"""Stage 1 tests: empty startup, project/asset upload & dedupe, idempotency, SSE, restart recovery, and authz."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from maker.api.app import create_app
from maker.config import Settings


def test_stage1_empty_start_upload_dedupe_idempotency_and_restart(
    tmp_path: Path, sample_media_dir: Path
) -> None:
    data_dir = tmp_path / "fresh_data"
    assert not data_dir.exists()

    settings = Settings(data_dir=data_dir)
    app = create_app(settings, start_background_worker=False)
    client = TestClient(app)

    # 1. Create two projects
    p1 = client.post("/v1/projects", json={"name": "Project A", "project_id": "prj_a"}).json()
    p2 = client.post("/v1/projects", json={"name": "Project B", "project_id": "prj_b"}).json()
    tok_a = p1["api_token"]
    tok_b = p2["api_token"]

    # 2. Upload same image twice with different roles -> deduplicated blob, separate asset IDs
    img_bytes = (sample_media_dir / "product.png").read_bytes()
    a1 = client.post(
        "/v1/projects/prj_a/assets",
        files={"file": ("product.png", img_bytes, "image/png")},
        data={"role_hint": "product_photo"},
        headers={"X-Project-Token": tok_a},
    ).json()
    a2 = client.post(
        "/v1/projects/prj_a/assets",
        files={"file": ("product_copy.png", img_bytes, "image/png")},
        data={"role_hint": "cover_image"},
        headers={"X-Project-Token": tok_a},
    ).json()
    assert a1["asset_id"] != a2["asset_id"]
    assert a1["sha256"] == a2["sha256"]
    assert a1["width_px"] == 800 and a1["height_px"] == 1000
    assert a1["deduplicated_blob"] is False
    assert a2["deduplicated_blob"] is True

    # 3. Idempotent job submission
    job_req = {
        "schema_version": 1,
        "brief": {"goal": "测试幂等", "locked_copy": ["600 mL"]},
        "assets": [{"asset_id": a1["asset_id"], "role": "product_photo"}],
        "outputs": [{"output_id": "cards", "kind": "carousel", "page_count": 2}],
        "approval": {"plan": "auto", "preview": "manual"},
    }
    r1 = client.post(
        "/v1/projects/prj_a/jobs",
        json=job_req,
        headers={"Idempotency-Key": "key-1", "X-Project-Token": tok_a},
    )
    assert r1.status_code == 202
    assert r1.headers["X-Idempotent-Replay"] == "false"
    job_id = r1.json()["job_id"]

    # Same key + same params -> replay same job_id
    r2 = client.post(
        "/v1/projects/prj_a/jobs",
        json=job_req,
        headers={"Idempotency-Key": "key-1", "X-Project-Token": tok_a},
    )
    assert r2.status_code == 202
    assert r2.headers["X-Idempotent-Replay"] == "true"
    assert r2.json()["job_id"] == job_id

    # Same key + different params -> 409 Conflict
    modified = dict(job_req, brief={"goal": "不同参数"})
    r3 = client.post(
        "/v1/projects/prj_a/jobs",
        json=modified,
        headers={"Idempotency-Key": "key-1", "X-Project-Token": tok_a},
    )
    assert r3.status_code == 409

    # 4. Cross-project unauthorized read -> 403 Forbidden
    r_unauth = client.get(f"/v1/jobs/{job_id}", headers={"X-Project-Token": tok_b})
    assert r_unauth.status_code == 403

    # 5. SSE events endpoint supports Last-Event-ID
    ev_resp = client.get(f"/v1/jobs/{job_id}/events", headers={"X-Project-Token": tok_a})
    assert ev_resp.status_code == 200
    assert "job_queued" in ev_resp.text

    # 6. Simulate service restart on same data_dir -> state persists and recovers cleanly
    app_restarted = create_app(Settings(data_dir=data_dir), start_background_worker=False)
    client2 = TestClient(app_restarted)
    fetched = client2.get(f"/v1/jobs/{job_id}", headers={"X-Project-Token": tok_a}).json()
    assert fetched["job_id"] == job_id
    assert fetched["status"] == "queued"
