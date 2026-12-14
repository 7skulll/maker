"""Integration tests for six-dimension creator profiles (libs.profile_kit) and new libs QA hooks."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def test_profile_lifecycle_memory_deltas_diff_and_authz(app_env: dict[str, Any]) -> None:
    client = app_env["client"]

    p1 = client.post("/v1/projects", json={"name": "Profile Proj A"}).json()
    p2 = client.post("/v1/projects", json={"name": "Profile Proj B"}).json()
    pid, tok_a, tok_b = p1["project_id"], p1["api_token"], p2["api_token"]
    headers = {"X-Project-Token": tok_a}

    # 1. Create two six-dimension profiles
    r_create = client.post(
        f"/v1/projects/{pid}/profiles",
        json={
            "name": "古风导演号",
            "dimensions": {
                "identity.md": "# 身份定位\n\n国风武侠剧情短片创作者。\n",
                "audience.md": "# 目标受众\n\n喜爱东方美学与武侠叙事的年轻观众。\n",
                "preferences.md": "# 偏好与红线\n\n禁用现代网络热梗。\n",
            },
        },
        headers=headers,
    )
    assert r_create.status_code == 201
    assert "古风导演号" == r_create.json()["name"]

    client.post(
        f"/v1/projects/{pid}/profiles",
        json={
            "name": "数码测评号",
            "dimensions": {"identity.md": "# 身份定位\n\n硬核拆机测评。\n"},
        },
        headers=headers,
    )

    # 2. List profiles & layered load (`produce` layer includes preferences.md redlines)
    listed = client.get(f"/v1/projects/{pid}/profiles", headers=headers).json()["profiles"]
    assert len(listed) == 2
    layered = client.get(f"/v1/projects/{pid}/profiles/古风导演号?layer=produce", headers=headers).json()
    assert "禁用现代网络热梗" in layered["rendered_text"]

    # 3. Diff two profiles
    diffs = client.get(
        f"/v1/projects/{pid}/profiles/diff",
        params={"name_a": "古风导演号", "name_b": "数码测评号"},
        headers=headers,
    ).json()["diffs"]
    assert any(d["filename"] == "identity.md" and d["status"] == "changed" for d in diffs)

    # 4. Append memory idempotently
    mem_payload = {
        "date_str": "2026-12-13",
        "source": "job:snow_story",
        "finding": "首尾呼应的雪山痛哭镜头完播率高",
        "action_hint": "后续剧情短片继续采用倒叙+尾声留白结构",
    }
    m1 = client.post(f"/v1/projects/{pid}/profiles/古风导演号/memory", json=mem_payload, headers=headers).json()
    m2 = client.post(f"/v1/projects/{pid}/profiles/古风导演号/memory", json=mem_payload, headers=headers).json()
    assert m1["written"] is True and m1["duplicate"] is False
    assert m2["written"] is False and m2["duplicate"] is True

    # 5. Apply review_kit-style deltas (dry_run preview -> commit)
    deltas = [
        {
            "action": "reinforce",
            "target_file": "memory.md",
            "dimension": "fps",
            "value": "24fps 电影画幅",
            "rationale": "24fps 电影画幅互动率提升",
            "source": {"ref": "review://weekly", "fetched_at": "2026-12-13T10:00:00Z"},
        }
    ]
    d_dry = client.post(
        f"/v1/projects/{pid}/profiles/古风导演号/deltas",
        json={"deltas": deltas, "date_str": "2026-12-13", "dry_run": True},
        headers=headers,
    ).json()
    assert d_dry["dry_run"] is True
    assert d_dry["results"][0]["written"] is False and d_dry["results"][0]["duplicate"] is False

    d_commit = client.post(
        f"/v1/projects/{pid}/profiles/古风导演号/deltas",
        json={"deltas": deltas, "date_str": "2026-12-13", "dry_run": False},
        headers=headers,
    ).json()
    assert d_commit["results"][0]["written"] is True

    # 6. Cross-project authz check -> 403
    r_denied = client.get(f"/v1/projects/{pid}/profiles", headers={"X-Project-Token": tok_b})
    assert r_denied.status_code == 403


def test_job_with_profile_context_missing_recovery_and_persona_gate(
    app_env: dict[str, Any], sample_media_dir: Path
) -> None:
    client = app_env["client"]
    worker = app_env["worker"]

    proj = client.post("/v1/projects", json={"name": "Profile Job"}).json()
    pid, tok = proj["project_id"], proj["api_token"]
    headers = {"X-Project-Token": tok}

    a_img = client.post(
        f"/v1/projects/{pid}/assets",
        files={"file": ("product.png", (sample_media_dir / "product.png").read_bytes(), "image/png")},
        data={"role_hint": "product_photo"},
        headers=headers,
    ).json()

    # 1. Submit job referencing a profile that does not exist yet -> waiting_for_input
    req = {
        "schema_version": 1,
        "profile_name": "咖啡主理人",
        "persona_scores": {
            "positioning": 35,  # triggers 59.0 cap -> major_drift
            "format": 85,
            "audience": 80,
            "tone_narrative": 88,
            "persona_voice": 86,
            "platform_fit": 82,
            "preferences_memory": 80,
        },
        "persona_blocking": False,  # default: remind without blocking
        "brief": {"goal": "介绍手冲咖啡壶 600 mL", "locked_copy": ["600 mL"]},
        "assets": [{"asset_id": a_img["asset_id"], "role": "product_photo"}],
        "outputs": [{"output_id": "cards", "kind": "carousel", "width_px": 540, "height_px": 720, "page_count": 2}],
        "approval": {"plan": "auto", "preview": "auto"},
    }
    job_id = client.post(f"/v1/projects/{pid}/jobs", json=req, headers=headers).json()["job_id"]
    worker.drain_until_idle()

    j_wait = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j_wait["status"] == "waiting_for_input"
    assert j_wait["waiting_fields"][0]["code"] == "missing_profile"

    # 2. Create the profile and retry -> succeeds with profile_context + non-blocking persona warning + ai_style_score!
    client.post(
        f"/v1/projects/{pid}/profiles",
        json={
            "name": "咖啡主理人",
            "dimensions": {
                "audience.md": "# 目标受众\n\n居家手冲入门爱好者。\n",
                "preferences.md": "# 偏好与红线\n\n不夸大保温时长。\n",
            },
        },
        headers=headers,
    )
    client.post(f"/v1/jobs/{job_id}/retry", headers=headers)
    worker.drain_until_idle()

    j_ok = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert j_ok["status"] == "succeeded"
    assert j_ok["plan"]["validation_summary"]["profile_context"]["profile_name"] == "咖啡主理人"
    qa_checks = {c["code"]: c for c in j_ok["outputs"]["cards"]["quality_report"]["checks"]}
    assert "ai_style_score" in qa_checks
    assert qa_checks["persona_consistency"]["actual"]["overall_score"] == 59.0
    assert qa_checks["persona_consistency"]["actual"]["verdict"] == "major_drift"
    assert qa_checks["persona_consistency"]["actual"]["publish_allowed"] is True

    # 3. Same drift with persona_blocking=True -> blocks output (status=failed)
    req_blocking = dict(req, persona_blocking=True)
    job_id_2 = client.post(f"/v1/projects/{pid}/jobs", json=req_blocking, headers=headers).json()["job_id"]
    worker.drain_until_idle()
    j_blocked = client.get(f"/v1/jobs/{job_id_2}", headers=headers).json()
    assert j_blocked["status"] == "failed"
    assert j_blocked["outputs"]["cards"]["status"] == "failed"
