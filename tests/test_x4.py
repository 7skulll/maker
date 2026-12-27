"""Replay captured cross-repo fixture responses locally without writing to a sibling."""

import json
from pathlib import Path
import pytest
from typer.testing import CliRunner

from maker.integration.protocol import Error, digest, sha, load_package
from maker.integration.x4 import bind_release, consumer_input, timeline
from maker.maker1.cli import app

BASE = Path(__file__).parent / "fixtures/x4_offline"
M7 = BASE / "m7"
PACKAGES = BASE / "reviewer/artifacts/fixture_signal/cp_feedback"


def read(name):
    return json.loads((BASE / name).read_bytes())


def inputs():
    return (
        M7,
        read("registration.json"),
        read("publication.json"),
        read("mapping_receipt.json"),
    )


def test_explicit_release_matches_both_consumers():
    index = read("receipt_index.json")
    assert index["fixture_only"] and index["production_status"] == "unconfirmed"
    for name, h in index["receipts"].items():
        assert sha((BASE / name).read_bytes()) == h
    binding = bind_release(*inputs())
    assert binding == read("binding.json")
    assert binding["final_revision"] == 3 and binding["release_revision"] == 7
    assert read("attribution.json")["release_revision"] == 7
    proposal = read("draft_receipt.json")["ingest_first"]["proposal"]
    assert (
        proposal["release_revision"] == proposal["attribution"]["release_revision"] == 7
    )
    assert proposal["attribution"]["timeline_digest"] == binding["timeline_digest"]
    assert read("recon_receipt.json")["proposals_min_group_1"]["sample"][
        "release_revisions"
    ] == [7]
    assert read("recon_receipt.json")["proposals_min_group_3"]["proposal_count"] == 0


@pytest.mark.parametrize("bad", [None, True, False, 0, -1, 7.0, "7"])
def test_no_inferred_release(bad):
    package, request, pub, receipt = inputs()
    request["production_ref"]["release_revision"] = bad
    with pytest.raises(Error, match="EXPLICIT_RELEASE_REQUIRED"):
        bind_release(package, request, pub, receipt)


def test_fallback_and_reimport_blocked():
    package, request, pub, receipt = inputs()
    with pytest.raises(Error, match="ORIGINAL_REQUEST_REQUIRED"):
        bind_release(package, pub, pub, receipt)
    request["production_ref"].pop("release_revision")
    pub["release_revision"] = pub["production_ref"]["release_revision"] = receipt[
        "release_revision"
    ] = 3
    with pytest.raises(Error, match="EXPLICIT_RELEASE_REQUIRED"):
        bind_release(package, request, pub, receipt)
    request["production_ref"]["release_revision"] = 3
    assert bind_release(package, request, pub, receipt)["release_revision"] == 3
    package, request, pub, receipt = inputs()
    request["production_ref"]["release_revision"] = pub["release_revision"] = pub[
        "production_ref"
    ]["release_revision"] = 8
    assert read("duplicate_import.json")["release_revision"] == 7
    with pytest.raises(Error, match="RELEASE_REVISION_MISMATCH"):
        bind_release(package, request, pub, receipt)


@pytest.mark.parametrize(
    "slot,key,bad",
    [
        (1, "account_id", "wrong"),
        (1, "platform_post_id", "another_post"),
        (2, "project_id", "wrong"),
        (2, "timeline_digest", "0" * 64),
        (2, "mapping_id", "map_stale"),
        (3, "cp_revision", 7),
        (3, "package_project_sha256", "1" * 64),
        (3, "digest_origin", "external_label"),
        (3, "release_revision", 3),
        (3, "fps", 25),
    ],
)
def test_mismatched_registration(slot, key, bad):
    args = inputs()
    args[slot][key] = bad
    with pytest.raises(Error, match="MISMATCH"):
        bind_release(*args)


def test_alias_and_reissued_post():
    package, request, pub, receipt = inputs()
    pub["production_ref"]["published_revision"] = 3
    with pytest.raises(Error, match="RELEASE_REVISION_MISMATCH"):
        bind_release(package, request, pub, receipt)
    pub["production_ref"].pop("published_revision")
    pub["publication_id"] = "different-work"
    with pytest.raises(Error, match="PUBLICATION_ID_MISMATCH"):
        consumer_input(package, request, pub, receipt, PACKAGES / "rev_0001")


def test_feedback_chain_and_unmodified_inputs():
    mapping, _, _ = timeline(M7)
    assert "release_revision" not in mapping
    previous = None
    checks = read("checks.json")
    for i, key in enumerate(
        (
            "narrative_approved",
            "topic_approved",
            "narrative_retracted",
            "topic_retracted",
        ),
        1,
    ):
        directory = PACKAGES / f"rev_{i:04d}"
        manifest, raw, files = load_package(directory)
        assert manifest.parent_sha256 == previous
        previous = sha(raw)
        record = consumer_input(*inputs(), directory)
        args = record.pop("arguments")
        assert record == checks[key] and record["arguments_digest"] == digest(args)
        assert record["action"] == ("deliver" if i <= 2 else "retract")
        original = json.loads(files[record["feedback_path"]])
        if i % 2:
            assert args["review_feedback"] == original and record["target"] == "D7"
            view = args["timeline_mapping"]
            assert (
                view["release_revision"] == 7
                and view["timeline_digest"] == mapping["timeline_digest"]
            )
            assert view["shots"] == mapping["shots"]
        else:
            assert args["feedback_payload"] == original and record["target"] == "R6"
    assert mapping == timeline(M7)[0]
    assert (
        read("draft_receipt.json")["retraction_result"]["active_proposals_after"] == 0
    )
    assert read("recon_receipt.json")["reject_transition"]["stale_replay_ignored"]


def test_cli():
    result = CliRunner().invoke(
        app,
        [
            "cp",
            "bind-release",
            str(M7),
            *[
                str(BASE / name)
                for name in (
                    "registration.json",
                    "publication.json",
                    "mapping_receipt.json",
                )
            ],
            "--feedback",
            str(PACKAGES / "rev_0002"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["target"] == "R6"


def event(i):
    _, request, pub, receipt = inputs()
    return dict(
        registration=request,
        publication=pub,
        mapping_receipt=receipt,
        feedback=PACKAGES / f"rev_{i:04d}",
        current_publication=pub,
    )


@pytest.mark.parametrize("i", [1, 2])
def test_decision_order(i):
    from maker.integration.x4 import plan_feedback

    approved = event(i)
    withdrawn = event(i + 2)
    withdrawn.pop("current_publication")
    history = []
    for item, expected in [
        (approved, "deliver"),
        (approved, "duplicate"),
        (withdrawn, "retract"),
        (approved, "stale"),
        (withdrawn, "duplicate"),
    ]:
        history.append(item)
        result = plan_feedback(M7, history)
        assert result["plan"] == expected
        assert ("arguments" in result) == (expected in ("deliver", "retract"))
        assert result["consumer_status"] == "unconfirmed"
    assert result["latest_decision_seq"] == 3


def test_live_post_supersedes_cached_response():
    from maker.integration.x4 import plan_feedback

    candidate = event(1)
    candidate.pop("current_publication")
    with pytest.raises(Error, match="CURRENT_PUBLICATION_REQUIRED"):
        plan_feedback(M7, [candidate])
    candidate["current_publication"] = dict(
        candidate["publication"], release_revision=8
    )
    with pytest.raises(Error, match="RELEASE_REVISION_MISMATCH"):
        plan_feedback(M7, [candidate])


@pytest.mark.parametrize(
    "key,value",
    [
        ("release_revision", 8),
        ("publication_id", "another"),
        ("timeline_digest", "0" * 64),
        ("release_revision", None),
    ],
)
def test_cited_attribution_matches_release(tmp_path, key, value):
    import shutil

    folder = shutil.copytree(PACKAGES / "rev_0001", tmp_path / "cp")
    manifest = folder / "project.json"
    data = json.loads(manifest.read_bytes())
    row = next(a for a in data["artifacts"] if a["kind"] == "evidence_bundle")
    path = folder / row["path"]
    evidence = json.loads(path.read_bytes())
    evidence["evidence"][0][key] = value
    path.write_text(json.dumps(evidence))
    row["sha256"] = sha(path.read_bytes())
    manifest.write_text(json.dumps(data))
    with pytest.raises(Error, match=key.upper() + "_MISMATCH"):
        consumer_input(*inputs(), folder)


def test_plan_cli(tmp_path):
    def entry(i):
        return {
            k: str(
                BASE / (("publication" if k == "current_publication" else k) + ".json")
            )
            if k != "feedback"
            else str(v)
            for k, v in event(i).items()
        }

    index = tmp_path / "events.json"
    index.write_text(json.dumps([entry(1), entry(3), entry(1)]))
    result = CliRunner().invoke(app, ["cp", "plan-feedback", str(M7), str(index)])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["plan"] == "stale"


def _rewrite_feedback_package(src_dir, dst_dir, mutate_fb=None, mutate_ev=None):
    import shutil

    folder = shutil.copytree(src_dir, dst_dir)
    manifest_path = folder / "project.json"
    manifest = json.loads(manifest_path.read_bytes())
    artifacts = {a["kind"]: a for a in manifest["artifacts"]}
    fb_art = artifacts["review_feedback"]
    ev_art = artifacts["evidence_bundle"]
    dec_art = artifacts["decision"]
    if mutate_fb:
        fb_path = folder / fb_art["path"]
        fb = json.loads(fb_path.read_bytes())
        mutate_fb(fb)
        fb_path.write_text(json.dumps(fb))
        fb_art["sha256"] = sha(fb_path.read_bytes())
        dec_path = folder / dec_art["path"]
        dec = json.loads(dec_path.read_bytes())
        dec["subject_sha256"] = fb_art["sha256"]
        dec["observed_artifact_sha256"] = fb_art["sha256"]
        dec_path.write_text(json.dumps(dec))
        dec_art["sha256"] = sha(dec_path.read_bytes())
    if mutate_ev:
        ev_path = folder / ev_art["path"]
        ev = json.loads(ev_path.read_bytes())
        mutate_ev(ev)
        ev_path.write_text(json.dumps(ev))
        ev_art["sha256"] = sha(ev_path.read_bytes())
    manifest_path.write_text(json.dumps(manifest))
    return folder


def test_fps_bool_and_invalid_feedback_identity(tmp_path):
    package, request, pub, receipt = inputs()
    receipt["fps"] = True
    with pytest.raises(Error, match="FPS_MISMATCH"):
        bind_release(package, request, pub, receipt)
    for bad_ver in (True, 0, "1"):
        folder = _rewrite_feedback_package(
            PACKAGES / "rev_0001",
            tmp_path / f"bad_ver_{bad_ver}",
            mutate_fb=lambda fb, v=bad_ver: fb.__setitem__("review_version", v),
        )
        with pytest.raises(Error, match="INVALID_REVIEW_FEEDBACK"):
            consumer_input(*inputs(), folder)


def test_retention_requires_attribution_evidence_and_scope(tmp_path):
    no_attr = _rewrite_feedback_package(
        PACKAGES / "rev_0001",
        tmp_path / "no_attr",
        mutate_ev=lambda ev: ev["evidence"][0].__setitem__("kind", "snapshot_metric"),
    )
    with pytest.raises(Error, match="MISSING_ATTRIBUTION_EVIDENCE"):
        consumer_input(*inputs(), no_attr)

    missing_scope_rev = _rewrite_feedback_package(
        PACKAGES / "rev_0001",
        tmp_path / "missing_scope",
        mutate_fb=lambda fb: fb["recommendation"]["applicable_scope"].pop(
            "release_revision"
        ),
    )
    with pytest.raises(Error, match="RELEASE_REVISION_MISMATCH"):
        consumer_input(*inputs(), missing_scope_rev)

    bad_rejected_scope = _rewrite_feedback_package(
        PACKAGES / "rev_0003",
        tmp_path / "bad_rej_scope",
        mutate_fb=lambda fb: fb["recommendation"]["applicable_scope"].__setitem__(
            "release_revision", 8
        ),
    )
    with pytest.raises(Error, match="RELEASE_REVISION_MISMATCH"):
        consumer_input(*inputs(), bad_rejected_scope)


def test_plan_feedback_release_superseded_and_retract_allowed():
    from maker.integration.x4 import plan_feedback

    # Retract rev-7 carrying a live GET hint at rev 8, then try delivering rev-7
    # even with a rolled-back current_publication at rev 7 -> RELEASE_SUPERSEDED.
    retract_topic = event(4)
    retract_topic["current_publication"] = dict(
        retract_topic["publication"], release_revision=8
    )
    deliver_narr = event(1)
    with pytest.raises(Error, match="RELEASE_SUPERSEDED"):
        plan_feedback(M7, [retract_topic, deliver_narr])

    # Retracting rev-7 after observing rev-8 on the same publication_id stays allowed.
    retract_narr = event(3)
    retract_narr.pop("current_publication")
    result = plan_feedback(M7, [retract_topic, retract_narr])
    assert result["plan"] == "retract" and "arguments" in result


def test_plan_feedback_d7_retracted_final_and_superseded_review_version(tmp_path):
    from maker.integration.x4 import plan_feedback

    # Re-approving a retracted D7 feedback with higher decision_seq must fail.
    reapproved = _rewrite_feedback_package(
        PACKAGES / "rev_0001",
        tmp_path / "reapproved",
        mutate_fb=lambda fb: fb.__setitem__("decision_seq", 4),
    )
    e_reapproved = dict(event(1), feedback=reapproved)
    with pytest.raises(Error, match="RETRACTED_FEEDBACK_FINAL"):
        plan_feedback(M7, [event(1), event(3), e_reapproved])

    # A newer review_version supersedes an older review_version for the same finding.
    rv2_pkg = _rewrite_feedback_package(
        PACKAGES / "rev_0001",
        tmp_path / "rv2",
        mutate_fb=lambda fb: fb.update(review_version=2, feedback_id="fb_rv2_test"),
        mutate_ev=lambda ev: ev.__setitem__("review_version", 2),
    )
    e_rv2 = dict(event(1), feedback=rv2_pkg)
    stale_rv1 = plan_feedback(M7, [e_rv2, event(1)])
    assert stale_rv1["plan"] == "stale" and "arguments" not in stale_rv1


def test_x4_multi_summary_invariants():
    summary = json.loads(
        (Path(__file__).parent / "fixtures/x4_multi/summary.json").read_bytes()
    )
    assert summary["fixture_only"] is True
    assert summary["production_status"] == "unconfirmed"
    assert summary["consumer_source"] == "same Reviewer database per order"
    assert [o["first"] for o in summary["orders"]] == [7, 8]
    for order in summary["orders"]:
        assert order["blockers"] == []
        assert (
            order["second_binding"] == "matched"
            and order["second_feedback_evidence_guard"] == "passed"
        )
        assert order["stored_mapping_releases"] == [7, 8]
        assert order["deduplicated"] == [False, False, True, True]
        assert (
            order["attributions"]
            == order["registrations"]
            == order["evidence_releases"]
            == order["scope_releases"]
        )
        assert (
            len(
                {
                    d["delivery_id"]
                    for d in order["deliveries"]
                    if d["state"] == "recorded"
                }
            )
            == 6
        )
        for target in ("draft", "recon"):
            assert [x["active"] for x in order[target]["raw"]] == [
                [7],
                [7, 8],
                [7, 8],
                [8],
                [8],
            ]
            assert [x["active"] for x in order[target]["guarded"]] == [[7], [7, 8], [8]]
        assert (
            order["draft"]["edge_checks"]["binding_changed_code"]
            == "FEEDBACK_BINDING_CHANGED"
        )
        assert order["recon"]["edge_checks"]["same_post_two_releases_obs_rows"] == 2
    forward = summary["orders"][0]
    assert forward["rollback_history_guard"] == "RELEASE_SUPERSEDED"
    assert (
        forward["same_post"]["new_key_status"]
        == forward["same_post"]["unkeyed_status"]
        == 409
    )
    assert forward["history_isolation"]["revision_transitions"] == [[7, 8]]
    assert forward["history_isolation"]["after_replace_shots"] == ["H2"]


def test_prepare_race_retry_and_ack(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from maker.integration.delivery import prepare, acknowledge, status

    with ThreadPoolExecutor(4) as pool:
        items = list(pool.map(lambda _: prepare(tmp_path, M7, event(1)), range(4)))
    assert sum("arguments" in i for i in items) == 1
    assert len({i["delivery_id"] for i in items}) == 1
    retry = prepare(tmp_path, M7, event(1), True)
    assert retry == next(i for i in items if "arguments" in i)
    with pytest.raises(Error, match="RELEASE_REVISION_MISMATCH"):
        prepare(
            tmp_path,
            M7,
            dict(
                event(1),
                current_publication=dict(event(1)["publication"], release_revision=8),
            ),
            True,
        )
    proposal = read("draft_receipt.json")["ingest_first"]["proposal"]
    receipt = {k: retry[k] for k in ("delivery_id", "arguments_digest", "target")}
    receipt["result"] = dict(
        status="ingested",
        dedupe_key=proposal["dedupe_key"],
        proposal=proposal,
        profile_write_allowed=False,
    )
    project = retry["project_id"]
    with pytest.raises(Error, match="ARGUMENTS_DIGEST_MISMATCH"):
        acknowledge(tmp_path, project, dict(receipt, arguments_digest="stale"))
    with pytest.raises(Error, match="RELEASE_REVISION_MISMATCH"):
        acknowledge(
            tmp_path,
            project,
            dict(
                receipt,
                result=dict(
                    receipt["result"], proposal=dict(proposal, release_revision=8)
                ),
            ),
        )
    assert status(tmp_path, project)[0]["state"] == "pending"
    ack = acknowledge(tmp_path, project, receipt)
    assert (
        ack["production_status"] == "unconfirmed"
        and acknowledge(tmp_path, project, receipt) == ack
    )
    with pytest.raises(Error, match="RECEIPT_CONFLICT"):
        acknowledge(tmp_path, project, dict(receipt, changed=True))
    assert "arguments" not in prepare(tmp_path, M7, event(1), True)
    assert status(tmp_path, project)[0]["state"] == "recorded"


@pytest.mark.parametrize("i", [1, 2])
def test_pending_retry_after_retraction(tmp_path, i):
    from maker.integration.delivery import prepare

    prepare(tmp_path, M7, event(i))
    assert prepare(tmp_path, M7, event(i + 2))["plan"] == "retract"
    replay = prepare(tmp_path, M7, event(i), True)
    assert replay["plan"] == "stale" and "arguments" not in replay


def test_outbox_cli(tmp_path):
    request = {
        k: str(BASE / (("publication" if k == "current_publication" else k) + ".json"))
        if k != "feedback"
        else str(v)
        for k, v in event(2).items()
    }
    index = tmp_path / "event.json"
    index.write_text(json.dumps(request))
    args = ["cp", "prepare-feedback", str(tmp_path), str(M7), str(index)]
    runner = CliRunner()
    first = json.loads(runner.invoke(app, args).stdout)
    assert first["state"] == "pending" and first["target"] == "R6"
    assert "arguments" not in json.loads(runner.invoke(app, args).stdout)
    assert first == json.loads(runner.invoke(app, args + ["--retry"]).stdout)
    res = runner.invoke(
        app, ["cp", "feedback-status", str(tmp_path), first["project_id"]]
    )
    assert json.loads(res.stdout)[0]["delivery_id"] == first["delivery_id"]


def test_consumer_receipts_match_same_database_orders():
    root = BASE.parent / "x4_multi"
    summary = json.loads((root / "summary.json").read_bytes())
    before = json.loads((root / "before.json").read_bytes())
    assert before["timeline_digest"] == summary["timeline_digest"]
    assert len({b for order in before["orders"] for b in order["blockers"]}) == 10
    for order in summary["orders"]:
        records = {r["delivery_id"]: r for r in order["deliveries"]}
        for path in (root / str(order["first"])).glob("*.receipt.json"):
            receipt = json.loads(path.read_bytes())
            record = records.pop(receipt["delivery_id"])
            assert digest(receipt) == record["receipt_digest"]
            assert receipt["target"] == record["target"]
            assert receipt["delivery_id"] == digest(
                [receipt["target"], receipt["arguments_digest"]]
            )
        assert not records
