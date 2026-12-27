"""Synthetic events in a brand-new local TestClient database only. No network or user decisions."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from api.app import create_app


def read(name):
    return json.loads(Path(name).read_bytes())


def save(name, obj):
    Path(name).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def main():
    if not Path("fixture-only").is_file() or Path("reviewer").exists():
        raise RuntimeError("Use the isolated Maker X4 runner")
    source = read("maker.json")
    assert source["project_id"] == "fixture_signal" and source["final_revision"] == 3
    account = source["profile_id"]
    client = TestClient(
        create_app(data_dir=Path.cwd() / "reviewer"),
        headers={"X-Project-Id": source["project_id"]},
    )

    def post(route, **data):
        res = client.post("/v1/" + route, json=data)
        if not res.is_success:
            raise RuntimeError((route, res.text))
        return res.json()

    def sample(pub, when, likes):
        data = dict(
            publication_id=pub["publication_id"],
            observed_at=when,
            impressions=2000,
            likes=likes,
            comments=12,
            saves=18,
            shares=5,
        )
        check = post("imports?file_format=json&source=manual", **data)
        assert check["status"] == "validated"
        assert (
            post("imports/" + check["import_id"] + "/commit")["status"] == "committed"
        )
        return data

    tracking = read("tracking.json")
    post("tracking-manifests", manifest=tracking)
    multi = Path("multi.json").exists()
    release = read("multi.json")["first"] if multi else 7
    assert release in (7, 8)
    other = 15 - release
    # Archive the raw response locally and select portable binding fields for tests.
    package = str(Path(source["package_dir"]).relative_to(Path.cwd()))
    mapping = post("mappings", path=package, release_revision=release)
    save("mapping_response_raw.json", mapping)
    save(
        "mapping_receipt.json",
        {
            k: mapping[k]
            for k in (
                "mapping_id",
                "project_id",
                "account_id",
                "release_revision",
                "cp_revision",
                "job_slug",
                "fps",
                "total_frames",
                "timeline_digest",
                "package_project_sha256",
                "digest_origin",
                "deduplicated",
            )
        },
    )
    assert (
        mapping["timeline_digest"] == source["timeline_digest"]
        and mapping["digest_origin"] == "maker_verified"
    )
    assert post("mappings", path=source["package_dir"], release_revision=release)[
        "deduplicated"
    ]
    conflict = post("mappings", path=package, release_revision=other)
    save(
        "duplicate_import.json",
        {k: conflict[k] for k in ("release_revision", "mapping_id", "deduplicated")},
    )
    base = dict(
        platform="bilibili",
        account_id=account,
        format="video",
        timezone="Asia/Shanghai",
        traffic_type="organic",
    )
    registration = dict(
        **base,
        platform_post_id=f"fixture_x4_post_{release}" if multi else "fixture_x4_post",
        published_at="2026-12-08T05:00:00Z",
        dimensions={"topic_domain": "tech"},
        mapping_id=mapping["mapping_id"],
        handoff_id=tracking["handoff_id"],
        production_ref=dict(
            release_revision=release, timeline_digest=source["timeline_digest"]
        ),
    )
    save("registration.json", registration)

    def register(body, key):
        r = client.post("/v1/publications", json=body, headers={"Idempotency-Key": key})
        r.raise_for_status()
        return r.json()

    pub = register(registration, "first")
    save("publication.json", pub)
    assert (
        pub["release_revision"] == release
        and pub["timeline_digest"] == source["timeline_digest"]
    )
    pid = pub["publication_id"]
    daily = sample(pub, "2026-12-09T06:00:00Z", 100)
    save("daily.json", daily)
    sample(pub, "2026-12-15T07:00:00Z", 185)
    post(
        f"publications/{pid}/retention-intervals",
        intervals=[
            dict(
                start_ms=500 if release == 7 else 1100,
                end_ms=1500,
                drop_ratio=0.2,
                window="D7",
            )
        ],
    )
    as_of = "2026-12-20T00:00:00Z"
    single = post(
        "reviews",
        review_type="single",
        publication_id=pid,
        as_of=as_of,
        window_spec={"primary_window": "D7"},
    )
    assert single["status"] == "completed", single.get("error_message")
    attribution = single["result"]["summary"]["retention_attribution"]
    assert (
        attribution["release_revision"] == release
        and attribution["timeline_digest"] == source["timeline_digest"]
    )
    save("attribution.json", attribution)
    findings = single["result"]["findings"]

    def feedback(run, finding, window, publication=pid):
        return post(
            f"reviews/{run['review_id']}/feedback",
            finding_id=finding["finding_id"],
            observation_window=window,
            publication_id=publication,
        )

    non_ret_finding = next(f for f in findings if not f.get("retention_drop_interval"))
    if not multi:
        save("pending.json", feedback(single, non_ret_finding, "D7"))
    ret_finding = next(f for f in findings if f.get("retention_drop_interval"))
    narrative = feedback(single, ret_finding, "D7")
    for i in range(10):
        when = datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(days=i)
        peer = post(
            "publications",
            **base,
            platform_post_id=f"fixture_x4_{i}",
            published_at=when.isoformat(),
            dimensions={"topic_domain": "tech" if i < 5 else "other"},
        )
        sample(peer, (when + timedelta(hours=25)).isoformat(), 120 if i < 5 else 10)

    def make_topic(publication):
        periodic = post(
            "reviews",
            review_type="periodic",
            account_ids=[account],
            platforms=["bilibili"],
            formats=["video"],
            traffic_types=["organic"],
            period_start="2026-12-01T00:00:00",
            period_end="2027-01-01T00:00:00",
            as_of=as_of,
            timezone=base["timezone"],
            window_spec={"primary_window": "D1"},
            comparison_spec={
                "denominator": "impressions",
                "dimensions": ["topic_domain"],
            },
        )
        return feedback(
            periodic,
            next(
                f
                for f in periodic["result"]["findings"]
                if f.get("recommendation", {}).get("target_system") == "recon"
                and f["recommendation"].get("topic_domain") == "tech"
            ),
            "D1",
            publication,
        )

    topic = make_topic(pid)
    packages = {}
    for state in ("approved", "retracted"):
        for name, fb in (("narrative", narrative), ("topic", topic)):
            route = f"feedback/{fb['feedback_id']}"
            result = post(
                route + "/approve",
                approval_status=state,
                approved_by="fixture_x4_only",
                mark_exported=state == "approved",
            )
            if state == "retracted":
                result = post(route + "/export-cp")
            packages[name + "_" + state] = result["cp_package_dir"]
    save("feedback_packages.json", packages)
    if not multi:
        return

    def current(publication_id):
        response = client.get("/v1/publications/" + publication_id)
        response.raise_for_status()
        if publication_id == pid:
            save(
                "current_" + str(response.json()["release_revision"]) + ".json",
                response.json(),
            )
        return response.json()["release_revision"]

    # Reuse the same timeline, with distinct post IDs and distinct drop intervals.
    second = dict(
        registration,
        platform_post_id=f"fixture_x4_post_{other}",
        mapping_id=conflict["mapping_id"],
        production_ref=dict(registration["production_ref"], release_revision=other),
    )
    pub2 = register(second, "second")
    pid2 = pub2["publication_id"]
    assert pid2 != pid
    daily2 = sample(pub2, "2026-12-09T06:00:00Z", 110)
    sample(pub2, "2026-12-15T07:00:00Z", 125)
    post(
        f"publications/{pid2}/retention-intervals",
        intervals=[
            dict(
                start_ms=500 if other == 7 else 1100,
                end_ms=1500,
                drop_ratio=0.3,
                window="D7",
            )
        ],
    )
    run = post(
        "reviews",
        review_type="single",
        publication_id=pid2,
        as_of=as_of,
        window_spec={"primary_window": "D7"},
    )
    second_attr = run["result"]["summary"]["retention_attribution"]
    finding = next(
        f for f in run["result"]["findings"] if f.get("retention_drop_interval")
    )
    pending = post(
        f"reviews/{run['review_id']}/feedback",
        finding_id=finding["finding_id"],
        observation_window="D7",
        publication_id=pid2,
    )
    assert pending["approval_status"] == "pending"
    second_approved = post(
        f"feedback/{pending['feedback_id']}/approve",
        approval_status="approved",
        approved_by="fixture_x4_only",
        mark_exported=True,
    )
    topic2 = make_topic(pid2)
    assert topic2["feedback_id"] != topic["feedback_id"]
    approved2 = post(
        f"feedback/{topic2['feedback_id']}/approve",
        approval_status="approved",
        approved_by="fixture_x4_only",
        mark_exported=True,
    )
    live2 = client.get("/v1/publications/" + pid2)
    live2.raise_for_status()
    save("second_live.json", live2.json())
    save("second_daily.json", daily2)
    packages2 = dict(
        narrative_approved=second_approved["cp_package_dir"],
        topic_approved=approved2["cp_package_dir"],
    )
    if other == 7:
        for kind, fb in (("narrative", pending), ("topic", topic2)):
            route = f"feedback/{fb['feedback_id']}"
            post(
                route + "/approve",
                approval_status="retracted",
                approved_by="fixture_x4_only",
            )
            packages2[kind + "_retracted"] = post(route + "/export-cp")[
                "cp_package_dir"
            ]
    save("second_packages.json", packages2)

    def review_evidence(review_run):
        res = client.get(f"/v1/reviews/{review_run['review_id']}/evidence")
        res.raise_for_status()
        return res.json()

    first_ev = next(
        e
        for e in review_evidence(single)
        if e.get("kind") == "retention_drop_attribution"
    )
    second_ev = next(
        e for e in review_evidence(run) if e.get("kind") == "retention_drop_attribution"
    )
    replay = post("mappings", path=package, release_revision=release)
    repeat = post("mappings", path=package, release_revision=other)
    save(
        "second.json",
        dict(
            registration=second,
            publication=pub2,
            mapping_receipt={k: conflict[k] for k in read("mapping_receipt.json")},
            attribution=second_attr,
            feedback_package=second_approved["cp_package_dir"],
            evidence_release=second_ev.get("release_revision"),
            scope_release=finding["recommendation"]["applicable_scope"].get(
                "release_revision"
            ),
        ),
    )
    listing = client.get("/v1/mappings")
    listing.raise_for_status()
    report = dict(
        stored_mapping_releases=sorted(
            item["release_revision"] for item in listing.json()
        ),
        first=release,
        second=other,
        mapping_releases=[
            mapping["release_revision"],
            conflict["release_revision"],
            replay["release_revision"],
            repeat["release_revision"],
        ],
        deduplicated=[r["deduplicated"] for r in (mapping, conflict, replay, repeat)],
        mapping_ids=[r["mapping_id"] for r in (mapping, conflict, replay, repeat)],
        registrations=[current(pid), current(pid2)],
        attributions=[attribution["release_revision"], second_attr["release_revision"]],
        evidence_releases=[
            first_ev.get("release_revision"),
            second_ev.get("release_revision"),
        ],
        scope_releases=[
            ret_finding["recommendation"]["applicable_scope"].get("release_revision"),
            finding["recommendation"]["applicable_scope"].get("release_revision"),
        ],
        second_pending_ref=pending["production_ref"]["release_revision"],
        repeats_same_publication=register(second, "second")["publication_id"] == pid2,
    )
    # Test same-post 7 -> 8 transition: history isolation first, then replay vectors.
    if release == 7:
        replacement = dict(second, platform_post_id=registration["platform_post_id"])
        replaced = register(replacement, "replace")
        live_after_replace = client.get("/v1/publications/" + pid)
        live_after_replace.raise_for_status()
        live_pub = live_after_replace.json()
        transitions = [
            [item["from_revision"], item["to_revision"]]
            for item in live_pub["publication_revision_history"]
            if item["publication_id"] == pid
        ]
        has_rev_history = [7, 8] in transitions
        # Late feedback created on rev-7 review AFTER pid moved to rev 8.
        late_fb = feedback(single, non_ret_finding, "D7")
        # Add rev-8 retention interval without adding rev-8 snapshots, then run single review.
        post(
            f"publications/{pid}/retention-intervals",
            intervals=[dict(start_ms=1100, end_ms=1500, drop_ratio=0.35, window="D7")],
        )
        after_run = post(
            "reviews",
            review_type="single",
            publication_id=pid,
            as_of="2026-12-21T00:00:00Z",
            window_spec={"primary_window": "D7"},
        )
        after_summary = after_run["result"]["summary"]
        after_attr = after_summary.get("retention_attribution") or {}
        after_shots = [s["shot_id"] for s in after_attr.get("shots") or []]
        reused_snaps = bool(
            set(after_run.get("sample_snapshot_ids") or [])
            & set(single.get("sample_snapshot_ids") or [])
        )
        report["history_isolation"] = dict(
            revision_transitions=transitions,
            revision_history_recorded=has_rev_history,
            late_feedback_production_ref_release=(
                late_fb.get("production_ref") or {}
            ).get("release_revision"),
            late_feedback_scope_release=(
                (late_fb.get("recommendation") or {}).get("applicable_scope") or {}
            ).get("release_revision"),
            after_replace_window_mature=after_summary.get("window_mature"),
            reused_rev7_snapshots=reused_snaps,
            after_replace_shots=after_shots,
            retention_history_leaked="H1" in after_shots,
            after_replace_attr_release=after_attr.get("release_revision"),
        )
        meta_only = dict(
            **base,
            platform_post_id=registration["platform_post_id"],
            published_at=registration["published_at"],
            title="metadata sync without mapping or release",
        )
        mapping_only = dict(
            **base,
            platform_post_id=registration["platform_post_id"],
            published_at=registration["published_at"],
            mapping_id=mapping["mapping_id"],
        )
        report["same_post"] = dict(
            same_id=replaced["publication_id"] == pid,
            before=release,
            after=current(pid),
            old_response=register(registration, "first")["release_revision"],
            after_keyed_replay=current(pid),
            other_post=current(pid2),
            key_conflict=client.post(
                "/v1/publications",
                json=replacement,
                headers={"Idempotency-Key": "first"},
            ).status_code,
            after_metadata_only_update=post("publications", **meta_only)[
                "release_revision"
            ],
            after_mapping_only_update=post("publications", **mapping_only)[
                "release_revision"
            ],
        )
        for label, headers in (
            ("new_key", {"Idempotency-Key": "retry_old_7"}),
            ("unkeyed", {}),
        ):
            response = client.post(
                "/v1/publications", json=registration, headers=headers
            )
            report["same_post"][label + "_status"] = response.status_code
            report["same_post"]["after_" + label + "_replay"] = current(pid)
    save("multi_receipt.json", report)


if __name__ == "__main__":
    main()
