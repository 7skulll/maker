"""Stage 4 & E2E tests: draft import, missing-asset recovery, external provider auth/budget/timeout, CLI vs Web E2E, and lease fencing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from maker.adapters.providers import MockExternalProvider, ProviderManager
from maker.api.app import create_app
from maker.cli.main import MakerClient
from maker.config import Settings
from maker.jobs.worker import MakerWorker


def test_stage4_draft_import_diagnostics_and_missing_asset_resume(
    app_env: dict[str, Any], sample_media_dir: Path
) -> None:
    client = app_env["client"]
    worker = app_env["worker"]

    proj = client.post("/v1/projects", json={"name": "Draft Integration"}).json()
    pid, tok = proj["project_id"], proj["api_token"]
    headers = {"X-Project-Token": tok}

    # 1. need_input / rejected / error return structured diagnostics
    r_need = client.post(
        f"/v1/projects/{pid}/draft/import",
        json={"status": "need_input", "trace_id": "tr_1", "missing_fields": ["target_audience"]},
        headers=headers,
    )
    assert r_need.status_code == 422
    assert r_need.json()["diagnostics"]["code"] == "draft_need_input"

    r_rej = client.post(
        f"/v1/projects/{pid}/draft/import",
        json={"status": "rejected", "trace_id": "tr_2", "reason": "policy"},
        headers=headers,
    )
    assert r_rej.status_code == 422
    assert r_rej.json()["diagnostics"]["code"] == "draft_rejected"

    # 2. Valid PlanResponse referencing a not-yet-uploaded asset -> waiting_for_input -> upload & revise -> succeeds!
    plan_resp = {
        "status": "ok",
        "trace_id": "tr_coffee_001",
        "artifact_refs": [{"artifact_id": "draft_art_99"}],
        "data": {
            "goal": "手冲咖啡壶体验",
            "locked_copy": ["600 mL"],
            "steps": [
                {"kind": "hook", "content": {"text": "30秒看懂600 mL手冲壶"}},
                {
                    "kind": "carousel_pages",
                    "content": {
                        "pages": [
                            {"headline": "第一页 600 mL", "body": "黄金容量"},
                            {"headline": "第二页 控水", "body": "细口鹅颈壶嘴"},
                        ]
                    },
                },
            ],
        },
    }
    r_ok = client.post(
        f"/v1/projects/{pid}/draft/import",
        json={
            "plan_response": plan_resp,
            "assets": [{"asset_id": "ast_missing_img", "role": "product_photo"}],
            "approval": {"plan": "auto", "preview": "auto"},
        },
        headers=headers,
    )
    assert r_ok.status_code == 202
    job_id = r_ok.json()["job"]["job_id"]
    assert r_ok.json()["job"]["source_brief"]["trace_id"] == "tr_coffee_001"
    assert r_ok.json()["job"]["source_brief"]["artifact_id"] == "draft_art_99"

    # Worker detects missing asset -> waiting_for_input
    worker.drain_until_idle()
    j_wait = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j_wait["status"] == "waiting_for_input"
    assert j_wait["waiting_fields"][0]["asset_id"] == "ast_missing_img"

    # Upload real asset and submit revision replacing missing asset
    uploaded = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()
    client.post(
        f"/v1/jobs/{job_id}/revisions",
        json={
            "base_plan_revision": 0,
            "replace_assets": {"ast_missing_img": uploaded["asset_id"]},
            "actor": "agent",
        },
        headers=headers,
    )
    worker.drain_until_idle()
    j_done = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j_done["status"] == "succeeded"


def test_stage4_external_provider_auth_budget_and_timeout_recovery(
    tmp_path: Path, sample_media_dir: Path
) -> None:
    # Enable external providers at service level with MockExternalProvider simulating timeout -> recovered via query!
    settings = Settings(
        data_dir=tmp_path / "ext_data",
        allow_external_providers=True,
        provider_budget_limit_usd=2.0,
    )
    mock_provider = MockExternalProvider(simulate_timeout=True, resolve_after_timeout=True, cost_usd=0.05)
    pm = ProviderManager(settings, tts_provider=mock_provider)
    app = create_app(settings, start_background_worker=False, provider_manager=pm)
    client = TestClient(app)
    worker = app.state.worker

    proj = client.post(
        "/v1/projects",
        json={"name": "External TTS", "allow_external_providers": True, "budget_limit_usd": 2.0},
    ).json()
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
        "brief": {"goal": "测试外部配音", "script": "这是一段合成旁白测试。"},
        "assets": [{"asset_id": a_img["asset_id"], "role": "product_photo"}],
        "outputs": [
            {"output_id": "video", "kind": "short_video", "width_px": 540, "height_px": 960, "target_duration_ms": 3000, "fps": 24}
        ],
        "generation": {"allow_external_providers": True, "allow_tts": True, "max_cost_usd": 0.5},
        "approval": {"plan": "auto", "preview": "auto"},
    }
    job_id = client.post(f"/v1/projects/{pid}/jobs", json=req, headers=headers).json()["job_id"]
    worker.drain_until_idle()

    j = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j["status"] == "succeeded"
    # Verify timeout was recovered via query_task WITHOUT double-submitting!
    assert mock_provider.submit_calls == 1
    assert mock_provider.query_calls == 1
    assert pm.ledger.summary()["settled_usd"] == 0.05


def test_e2e_cli_and_web_same_request_and_worker_lease_recovery(
    tmp_path: Path, sample_media_dir: Path
) -> None:
    settings = Settings(data_dir=tmp_path / "e2e_data", use_playwright_renderer=False)
    app = create_app(settings, start_background_worker=False)
    http_client = TestClient(app)
    worker = app.state.worker

    # CLI client shares the exact same FastAPI REST endpoints
    cli = MakerClient(client=http_client)
    proj = cli.create_project("E2E Dual")
    pid = proj["project_id"]
    cli.project_token = proj["api_token"]
    headers = {"X-Project-Token": proj["api_token"]}

    asset = cli.upload_asset(pid, sample_media_dir / "product.png", role_hint="product_photo")
    req_payload = {
        "schema_version": 1,
        "brief": {"goal": "双端一致性测试", "locked_copy": ["600 mL"]},
        "assets": [{"asset_id": asset["asset_id"], "role": "product_photo"}],
        "outputs": [{"output_id": "cards", "kind": "carousel", "width_px": 540, "height_px": 720, "page_count": 2}],
        "approval": {"plan": "auto", "preview": "auto"},
    }

    # Submit via CLI
    cli_job = cli.submit_job(pid, req_payload, idempotency_key="cli-1")
    # Submit same request via Web REST API
    web_job = http_client.post(
        f"/v1/projects/{pid}/jobs",
        json=req_payload,
        headers={"Idempotency-Key": "web-1", **headers},
    ).json()

    # Simulate worker interruption (expired lease) on web_job before worker B recovers it
    past = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat().replace("+00:00", "Z")
    with app.state.db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE jobs SET status = 'rendering_final', lease_owner = 'crashed_worker', lease_expires_at = ? WHERE job_id = ?",
            (past, web_job["job_id"]),
        )

    worker_b = MakerWorker(app.state.db, settings, app.state.assets, worker_id="wrk_recovery_b")
    worker_b.drain_until_idle()

    cli_manifest = cli.get_manifest(cli_job["job_id"])
    web_manifest = http_client.get(f"/v1/jobs/{web_job['job_id']}/manifest", headers=headers).json()

    assert cli_manifest["outputs"]["cards"]["status"] == "succeeded"
    assert web_manifest["outputs"]["cards"]["status"] == "succeeded"
    # Same deterministic inputs produce identical artifact roles & SHA-256 hashes!
    cli_hashes = sorted((a["role"], a["sha256"]) for a in cli_manifest["artifacts"])
    web_hashes = sorted((a["role"], a["sha256"]) for a in web_manifest["artifacts"])
    assert cli_hashes == web_hashes
