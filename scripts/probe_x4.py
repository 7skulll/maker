"""Exercise four actual local codebases on synthetic inputs in Maker/output."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import mkdtemp

from maker.integration.protocol import load_package, sha
from maker.integration.x4 import bind_release, consumer_input, timeline

MAKER = Path(__file__).resolve().parents[1]
ROOT = MAKER.parent
REVIEW = ROOT / "reviewer" / "scripts"


def main():
    (MAKER / "output").mkdir(exist_ok=True)
    work = Path(mkdtemp(prefix="x4-", dir=MAKER / "output"))
    print(work, flush=True)
    (work / "fixture-only").touch()

    def read(path):
        return json.loads((work / path).read_bytes())

    def save(path, value):
        (work / path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")

    def run(repo, script, *args):
        root = ROOT / repo
        path = root / "src" if repo == "draft" else root
        env = dict(
            os.environ,
            PYTHONPATH=str(path)
            if path.name == "src"
            else os.pathsep.join(map(str, [path, ROOT])),
            TMPDIR=str(work),
            PYTHONDONTWRITEBYTECODE="1",
            REVIEWER_DATA_DIR=str(work / "api"),
        )
        subprocess.run(
            [root / ".venv/bin/python", "-B", script, *args],
            env=env,
            cwd=work,
            timeout=120,
            check=True,
        )

    shutil.copyfile(
        ROOT
        / "recon1/samples/draft_integration/01_normal_short_video_60s/reviewer_tracking_manifest.json",
        work / "tracking.json",
    )
    run(
        "maker",
        REVIEW / "x4_maker_producer.py",
        "--workdir",
        "maker",
        "--out",
        "maker.json",
    )
    run("reviewer", MAKER / "scripts/x4_reviewer_fixture.py")
    package = read("maker.json")["package_dir"]
    mapping, _, _ = timeline(package)
    pub = read("publication.json")
    inputs = (package, read("registration.json"), pub, read("mapping_receipt.json"))
    binding = bind_release(*inputs)
    save("binding.json", binding)
    packages = read("feedback_packages.json")
    checks = {}
    events = {}
    previous = None
    for key, path in packages.items():
        manifest, raw, _ = load_package(path)
        assert manifest.parent_sha256 == previous
        previous = sha(raw)
        result = consumer_input(*inputs, path)
        args = result.pop("arguments")
        checks[key] = result
        if key.startswith("narrative"):
            assert result["target"] == "D7"
            view = args["timeline_mapping"]
            events[key] = args["review_feedback"]
        else:
            assert result["target"] == "R6"
            events[key] = args["feedback_payload"]
    save("checks.json", checks)
    common = dict(
        project_id=pub["project_id"],
        account_id=pub["account_id"],
        cp_packages=[str(Path(p).relative_to(work)) for p in packages.values()],
        narrative_feedback=events["narrative_approved"],
        pending_feedback=read("pending.json"),
    )
    release = binding["release_revision"]
    save(
        "draft.json",
        dict(
            **common,
            workdir=str(work / "draft"),
            timeline_mapping=view,
            published_revision=release,
            current_draft_revision=10,
            as_of="2026-12-20T00:00:00Z",
            narrative_rejected=events["narrative_retracted"],
        ),
    )
    daily = read("daily.json")
    observation = dict(
        platform=pub["platform"],
        platform_post_id=pub["platform_post_id"],
        publication_id=pub["publication_id"],
        release_revision=release,
        published_at=pub["published_at"],
        project_id=pub["project_id"],
        account_id=pub["account_id"],
        handoff_id=pub["handoff_id"],
        topic_domain="tech",
        duration_sec=round(mapping["total_frames"] / mapping["fps"]),
        production_ref=events["topic_approved"]["production_ref"],
        metrics={
            k: v for k, v in daily.items() if k not in ("publication_id", "observed_at")
        },
    )
    save(
        "recon.json",
        dict(
            **common,
            workdir=str(work / "recon"),
            tracking_manifest=read("tracking.json"),
            topic_feedback=events["topic_approved"],
            topic_rejected_feedback=events["topic_retracted"],
            observations=[
                dict(
                    **observation,
                    observation_window=w,
                    observed_at=daily["observed_at"],
                )
                for w in ("D1", "D7")
            ],
        ),
    )
    for repo, name in (("draft", "draft"), ("recon1", "recon")):
        run(
            repo,
            REVIEW / f"x4_{name}_consumer.py",
            "--input",
            name + ".json",
            "--out",
            name + "_receipt.json",
        )
    draft = read("draft_receipt.json")
    recon = read("recon_receipt.json")
    proposal = draft["ingest_first"]["proposal"]
    sample = recon["proposals_min_group_1"]["sample"]
    assert release == 7 and binding["final_revision"] == 3
    assert (
        proposal["release_revision"]
        == proposal["attribution"]["release_revision"]
        == release
    )
    assert proposal["attribution"]["timeline_digest"] == mapping["timeline_digest"]
    assert (
        proposal["source_observation"]["feedback_id"]
        == events["narrative_approved"]["feedback_id"]
    )
    assert sample["release_revisions"] == [release] and sample[
        "source_feedback_ids"
    ] == [events["topic_approved"]["feedback_id"]]
    assert (
        draft["ingest_repeat_status"] == "deduplicated"
        and recon["import_topic_repeat_deduplicated"]
    )
    assert (
        draft["release_revision_mismatch_result"]["code"] == "RELEASE_REVISION_MISMATCH"
    )
    assert (
        draft["timeline_digest_mismatch_result"]["code"] == "TIMELINE_DIGEST_MISMATCH"
    )
    assert (
        draft["retraction_result"]["active_proposals_after"] == 0
        and recon["reject_transition"]["stale_replay_ignored"]
    )
    assert (
        not recon["import_narrative"]["eligible_for_proposals"]
        and not recon["proposals_min_group_3"]["proposal_count"]
    )
    assert [r["project_sha256"] for r in recon["cp_package_validations"]] == [
        c["feedback_project_sha256"] for c in checks.values()
    ]
    assert [r["overlap_ms"] for r in proposal["attribution"]["overlaps"]] == [500, 500]
    paths = [
        "mapping_receipt.json",
        "attribution.json",
        "duplicate_import.json",
        "registration.json",
        "publication.json",
        "binding.json",
        "checks.json",
        "draft_receipt.json",
        "recon_receipt.json",
    ]
    sources = [
        MAKER / "maker/integration/x4.py",
        MAKER / "maker/integration/mapping.py",
        MAKER / "scripts/probe_x4.py",
        MAKER / "scripts/x4_reviewer_fixture.py",
        ROOT / "draft/src/planner/store/video_feedback.py",
        ROOT / "recon1/workbench/analytics/feedback.py",
        ROOT / "reviewer/feedback/service.py",
        ROOT / "reviewer/mappings/service.py",
        ROOT / "reviewer/ingest/service.py",
        *sorted(REVIEW.glob("x4_*.py")),
    ]
    save(
        "receipt_index.json",
        dict(
            fixture_only=True,
            production_status="unconfirmed",
            receipts={name: sha((work / name).read_bytes()) for name in paths},
            sources={
                str(path.relative_to(ROOT)): sha(path.read_bytes()) for path in sources
            },
        ),
    )
    print("Receipts:", work)


if __name__ == "__main__":
    main()
