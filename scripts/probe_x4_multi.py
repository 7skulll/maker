"""Replay one frozen M7 timeline in both registration orders. Local test stores only."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import mkdtemp

from maker.integration.delivery import prepare, acknowledge, status
from maker.integration.protocol import Error, sha
from maker.integration.x4 import (
    bind_release,
    check_feedback,
    consumer_input,
    plan_feedback,
    timeline,
)

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "tests/fixtures/x4_offline/m7"


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def run(repo, script, work, *args):
    root = ROOT.parent / repo
    path = root / "src" if repo == "draft" else root
    env = dict(
        os.environ,
        PYTHONPATH=str(path)
        if path.name == "src"
        else os.pathsep.join(map(str, [path, ROOT.parent])),
        TMPDIR=str(work),
        PYTHONDONTWRITEBYTECODE="1",
        REVIEWER_DATA_DIR=str(work / "api"),
    )
    subprocess.run(
        [root / ".venv/bin/python", "-B", ROOT / "scripts" / script, *args],
        env=env,
        cwd=work,
        check=True,
        timeout=120,
    )


def main():
    if not __debug__:
        raise RuntimeError("Checks require assertions enabled")
    (ROOT / "output").mkdir(exist_ok=True)
    work = Path(mkdtemp(prefix="x4-multi-", dir=ROOT / "output"))
    print(work, flush=True)
    mapping, project_sha, _ = timeline(PACKAGE)
    tracking = (
        ROOT.parent
        / "recon1/samples/draft_integration/01_normal_short_video_60s/reviewer_tracking_manifest.json"
    )
    results = dict(
        fixture_only=True,
        production_status="unconfirmed",
        timeline_digest=mapping["timeline_digest"],
        final_revision=mapping["final_revision"],
        project_sha256=project_sha,
        orders=[],
    )
    results["source_sha256"] = {
        name: sha((ROOT.parent / name).read_bytes())
        for name in (
            "reviewer/docs/reviewer_architecture_upgrade.md",
            "reviewer/docs/cross_system_verification.md",
            "reviewer/api/app.py",
            "reviewer/storage/db.py",
            "reviewer/mappings/service.py",
            "reviewer/ingest/service.py",
            "reviewer/metrics/attribution.py",
            "reviewer/reviews/engine.py",
            "reviewer/feedback/service.py",
            "draft/src/planner/store/video_feedback.py",
            "recon1/workbench/analytics/feedback.py",
            "maker/maker/integration/x4.py",
            "maker/maker/integration/delivery.py",
            "maker/scripts/x4_reviewer_fixture.py",
            "maker/scripts/probe_x4_multi.py",
            "maker/scripts/x4_consumer_isolation.py",
        )
    }
    for first in (7, 8):
        folder = work / str(first)
        folder.mkdir()
        (folder / "fixture-only").touch()
        shutil.copytree(PACKAGE, folder / "package")
        shutil.copyfile(tracking, folder / "tracking.json")
        save(
            folder / "maker.json",
            dict(
                project_id=mapping["project_id"],
                final_revision=mapping["final_revision"],
                profile_id=mapping["account_id"],
                timeline_digest=mapping["timeline_digest"],
                package_dir=str(folder / "package"),
            ),
        )
        save(folder / "multi.json", dict(first=first))
        run("reviewer", "x4_reviewer_fixture.py", folder)
        report = read(folder / "multi_receipt.json")
        second = read(folder / "second.json")
        try:
            binding = bind_release(
                PACKAGE,
                second["registration"],
                second["publication"],
                second["mapping_receipt"],
            )
        except Error as exc:
            report["second_binding"] = exc.code
            raise
        else:
            report["second_binding"] = "matched"
        check_feedback(binding, second["feedback_package"])
        report["second_feedback_evidence_guard"] = "passed"
        report["blockers"] = []
        if report["second_binding"] != "matched":
            report["blockers"].append(report["second_binding"])
        if report["attributions"] != report["registrations"]:
            report["blockers"].append("ATTRIBUTION_MISMATCH")
        if report["evidence_releases"] != report["registrations"]:
            report["blockers"].append("EVIDENCE_RELEASE_MISMATCH")
        revisions = [first, 15 - first]
        ids = report["mapping_ids"]
        if (
            report["scope_releases"] != revisions
            or report["second_pending_ref"] != revisions[1]
            or report["mapping_releases"] != revisions * 2
            or report["stored_mapping_releases"] != [7, 8]
            or report["deduplicated"] != [False, False, True, True]
            or ids[:2] != ids[2:]
            or len(set(ids)) != 2
        ):
            report["blockers"].append("BINDING_OR_DEDUP")
        if first == 7:
            sp = report["same_post"]
            hi = report["history_isolation"]
            if (
                not sp["same_id"]
                or any(
                    sp[k] != 409
                    for k in ("key_conflict", "new_key_status", "unkeyed_status")
                )
                or any(
                    sp[k] != 8
                    for k in (
                        "after_keyed_replay",
                        "after_metadata_only_update",
                        "other_post",
                    )
                )
            ):
                report["blockers"].append("REPLAY_FAILED")
            if (
                hi["after_replace_window_mature"] is not False
                or hi["after_replace_attr_release"] != 8
                or hi["after_replace_shots"] != ["H2"]
                or hi["late_feedback_scope_release"] != 7
            ):
                report["blockers"].append("HISTORY_LEAK")
            if sp["after_unkeyed_replay"] != 8:
                report["blockers"].append("POST_ROLLBACK_UNKEYED")
            if sp["after_new_key_replay"] != 8:
                report["blockers"].append("POST_ROLLBACK_NEW_KEY")
            if sp["after_mapping_only_update"] != 8:
                report["blockers"].append("POST_ROLLBACK_MAPPING_DEFAULT")
            if not hi["revision_history_recorded"]:
                report["blockers"].append("REVISION_HISTORY_MISSING")
            if hi["retention_history_leaked"]:
                report["blockers"].append("RETENTION_HISTORY_LEAK")
            if hi["reused_rev7_snapshots"]:
                report["blockers"].append("SNAPSHOT_HISTORY_LEAK")
            if hi["late_feedback_production_ref_release"] != 7:
                report["blockers"].append("STALE_REVIEW_REBOUND")
        report["receipt_sha256"] = {
            name: sha((folder / name).read_bytes())
            for name in (
                "multi_receipt.json",
                "second.json",
                "registration.json",
                "publication.json",
                "mapping_receipt.json",
                "attribution.json",
            )
        }
        results["orders"].append(report)
        if report["blockers"]:
            save(work / "summary.json", results)
            raise RuntimeError(report["blockers"])
        history = {}
        controls = {}
        inputs = (
            PACKAGE,
            read(folder / "registration.json"),
            read(folder / "publication.json"),
            read(folder / "mapping_receipt.json"),
        )
        events = {}
        for key, package in read(folder / "feedback_packages.json").items():
            result = consumer_input(*inputs, package)
            events[key] = result["arguments"]
            history[str(first), key] = dict(
                registration=inputs[1],
                publication=inputs[2],
                mapping_receipt=inputs[3],
                feedback=package,
                current_publication=read(folder / f"current_{first}.json"),
            )
        assert (
            report["registrations"] == [first, 15 - first]
            and report["repeats_same_publication"]
        )
        if report["mapping_releases"][1] != 15 - first:
            assert report["second_binding"] == "RELEASE_REVISION_MISMATCH"
        if first == 7:
            try:
                plan_feedback(
                    PACKAGE,
                    [
                        dict(
                            history["7", "narrative_approved"],
                            current_publication=read(folder / "current_8.json"),
                        )
                    ],
                )
            except Error as exc:
                assert exc.code == "RELEASE_REVISION_MISMATCH"
                report["cached_response_guard"] = exc.code
            else:
                raise AssertionError("accepted superseded POST")
            # Simulate Reviewer rollback back to 7 after pid was already observed at 8:
            # retract rev-7 with current_publication=8 hint, then attempt rev-7 delivery
            # with rolled-back current_publication=7 -> must fail RELEASE_SUPERSEDED.
            try:
                plan_feedback(
                    PACKAGE,
                    [
                        dict(
                            history["7", "topic_retracted"],
                            current_publication=read(folder / "current_8.json"),
                        ),
                        history["7", "narrative_approved"],
                    ],
                )
            except Error as exc:
                assert exc.code == "RELEASE_SUPERSEDED"
                report["rollback_history_guard"] = exc.code
            else:
                raise AssertionError("accepted post delivery after higher release seen")
        controls[str(first)] = dict(
            events=events, publication=inputs[2], daily=read(folder / "daily.json")
        )
        other = str(15 - first)
        events2 = {}
        for key, path in read(folder / "second_packages.json").items():
            history[other, key] = dict(
                registration=second["registration"],
                publication=second["publication"],
                mapping_receipt=second["mapping_receipt"],
                feedback=path,
                current_publication=read(folder / "second_live.json"),
            )
            events2[key] = consumer_input(
                PACKAGE,
                second["registration"],
                second["publication"],
                second["mapping_receipt"],
                path,
            )["arguments"]
        controls[other] = dict(
            events=events2,
            publication=second["publication"],
            daily=read(folder / "second_daily.json"),
        )
        queue = folder / "registry"
        requests = {}
        for target in ("topic", "narrative"):
            batch = []
            plans = []
            for rev, action in (
                ("7", "approved"),
                ("8", "approved"),
                ("7", "approved"),
                ("7", "retracted"),
                ("7", "approved"),
            ):
                batch.append(history[rev, target + "_" + action])
                check = plan_feedback(PACKAGE, batch)
                pending = prepare(queue, PACKAGE, batch[-1])
                assert pending["plan"] == check["plan"]
                if "arguments" in pending:
                    name = "draft" if target == "narrative" else "recon"
                    requests[f"{name}_{rev}_{action}"] = pending
                    assert (
                        pending["arguments"]
                        == controls[rev]["events"][target + "_" + action]
                    )
                plans.append(pending["plan"])
            assert plans == ["deliver", "deliver", "duplicate", "retract", "stale"]
            report[target + "_plans"] = plans
        for label, item in requests.items():
            save(folder / (label + ".request.json"), item)
        save(folder / "controls.json", controls)
        save(
            folder / "plans.json",
            {k: v for k, v in report.items() if k.endswith("_plans")},
        )
        for repo, name in (("draft", "draft"), ("recon1", "recon")):
            run(repo, "x4_consumer_isolation.py", folder, name)
            report[name] = read(folder / (name + "_isolation.json"))
            assert [r["active"] for r in report[name]["guarded"]] == [[7], [7, 8], [8]]
            assert [r["active"] for r in report[name]["raw"]] == [
                [7],
                [7, 8],
                [7, 8],
                [8],
                [8],
            ]
        for label in requests:
            receipt = read(folder / (label + ".receipt.json"))
            acknowledge(queue, mapping["project_id"], receipt)
        report["deliveries"] = status(queue, mapping["project_id"])
        assert len(report["deliveries"]) == 6 and all(
            r["state"] == "recorded" for r in report["deliveries"]
        )
        assert report["draft"]["edge_checks"] == dict(
            binding_changed_code="FEEDBACK_BINDING_CHANGED",
            reapprove_retracted_status="retracted",
            active_after_reapprove=0,
            non_draft_target_status="ignored_non_draft_target",
            non_draft_target_code="NON_DRAFT_FEEDBACK_TARGET",
        )
        assert report["recon"]["edge_checks"] == dict(
            same_post_two_releases_obs_rows=2,
            distinct_obs_ids=True,
            narrative_is_topic=False,
            narrative_eligible=False,
        )
    results["consumer_source"] = "same Reviewer database per order"
    for name, h in results["source_sha256"].items():
        if sha((ROOT.parent / name).read_bytes()) != h:
            raise RuntimeError(f"{name} changed during probe")
    save(work / "summary.json", results)
    print("Reviewer blockers", [r["blockers"] for r in results["orders"]])
    print("Production unconfirmed")


if __name__ == "__main__":
    main()
