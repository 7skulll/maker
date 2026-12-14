"""Regression tests for consecutive local revisions merge and multi-worker lease exclusivity / heartbeat."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from maker.api.app import create_app
from maker.config import Settings
from maker.jobs.worker import MakerWorker


def test_consecutive_revisions_merge_both_page_edits(
    app_env: dict[str, Any], sample_media_dir: Path
) -> None:
    client = app_env["client"]
    worker = app_env["worker"]

    proj = client.post("/v1/projects", json={"name": "Merge Revisions"}).json()
    pid, tok = proj["project_id"], proj["api_token"]
    headers = {"X-Project-Token": tok}

    a_img = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()

    req = {
        "schema_version": 1,
        "brief": {"goal": "测试连续修改合并", "locked_copy": ["600 mL"]},
        "assets": [{"asset_id": a_img["asset_id"], "role": "product_photo"}],
        "outputs": [{"output_id": "cards", "kind": "carousel", "width_px": 540, "height_px": 720, "page_count": 3}],
        "approval": {"plan": "auto", "preview": "auto"},
    }
    job_id = client.post(f"/v1/projects/{pid}/jobs", json=req, headers=headers).json()["job_id"]
    worker.drain_until_idle()

    j1 = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j1["status"] == "succeeded"
    base_rev = j1["plan_revision"]

    # Submit TWO consecutive revisions against the SAME base_plan_revision BEFORE worker runs!
    r1 = client.post(
        f"/v1/jobs/{job_id}/revisions",
        json={
            "base_plan_revision": base_rev,
            "output_id": "cards",
            "page_edits": {"page_1": {"headline": "第一页已修改 600 mL"}},
            "actor": "agent",
        },
        headers=headers,
    )
    r2 = client.post(
        f"/v1/jobs/{job_id}/revisions",
        json={
            "base_plan_revision": base_rev,
            "output_id": "cards",
            "page_edits": {"page_2": {"headline": "第二页已修改"}},
            "actor": "agent",
        },
        headers=headers,
    )
    assert r1.status_code == 200
    assert r2.status_code == 200

    worker.drain_until_idle()
    j2 = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j2["status"] == "succeeded"
    pages = {p["page_id"]: p for p in j2["plan"]["outputs"]["cards"]["pages"]}
    assert pages["page_1"]["headline"] == "第一页已修改 600 mL"
    assert pages["page_2"]["headline"] == "第二页已修改"


def test_two_workers_cannot_claim_same_queued_job_and_heartbeat_renews_lease(
    tmp_path: Path, sample_media_dir: Path
) -> None:
    settings = Settings(
        data_dir=tmp_path / "lease_data",
        lease_duration_sec=2,
        use_playwright_renderer=False,
    )
    app = create_app(settings, start_background_worker=False)
    client = TestClient(app)

    proj = client.post("/v1/projects", json={"name": "Lease Lock"}).json()
    pid, tok = proj["project_id"], proj["api_token"]
    headers = {"X-Project-Token": tok}
    a_img = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()

    job_id = client.post(
        f"/v1/projects/{pid}/jobs",
        json={
            "schema_version": 1,
            "brief": {"goal": "测试并发领取"},
            "assets": [{"asset_id": a_img["asset_id"], "role": "product_photo"}],
            "outputs": [{"output_id": "article", "kind": "article"}],
            "approval": {"plan": "auto", "preview": "auto"},
        },
        headers=headers,
    ).json()["job_id"]

    w1 = MakerWorker(app.state.db, settings, app.state.assets, worker_id="worker_1")
    w2 = MakerWorker(app.state.db, settings, app.state.assets, worker_id="worker_2")

    # Worker 1 claims the queued job (status is still 'queued' until process_job advances it)
    claimed1 = w1.claim_next_job()
    assert claimed1 is not None and claimed1["job_id"] == job_id

    # Worker 2 MUST NOT overwrite Worker 1's active lease!
    claimed2 = w2.claim_next_job()
    assert claimed2 is None

    # Verify heartbeat keeps the lease alive across a long simulated render (> lease_duration_sec)
    with app.state.db.read_conn() as conn:
        exp_before = conn.execute(
            "SELECT lease_expires_at FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()["lease_expires_at"]

    with w1._lease_heartbeat(job_id):
        time.sleep(1.2)

    with app.state.db.read_conn() as conn:
        row_after = conn.execute(
            "SELECT lease_owner, lease_expires_at FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
    assert row_after["lease_owner"] == "worker_1"
    assert row_after["lease_expires_at"] > exp_before
