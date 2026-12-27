"""Load two synthetic releases from the same Reviewer database in one store per consumer."""

import json
from pathlib import Path
import sys


def exchange(target, rev, action, label, original, consume):
    if label != "guarded":
        return consume(original)
    name = f"{target}_{rev}_{action}"
    request = json.loads(Path(name + ".request.json").read_bytes())
    assert request["arguments"] == original
    result = consume(request["arguments"])
    receipt = {k: request[k] for k in ("delivery_id", "arguments_digest", "target")}
    receipt["result"] = result
    Path(name + ".receipt.json").write_text(json.dumps(receipt))
    return result


def draft(events, steps, label):
    from planner.config import PlannerConfig
    from planner.store.video_feedback import VideoFeedbackStore

    store = VideoFeedbackStore(
        PlannerConfig(workspace_dir=Path.cwd() / ("draft_" + label))
    )
    calls = []
    for rev, action in steps:
        args = events[rev]["events"]["narrative_" + action]
        res = exchange(
            "draft",
            rev,
            action,
            label,
            args,
            lambda payload: store.ingest_review_feedback(
                **payload, current_draft_revision=10
            ),
        )
        active = store.list_proposals()
        calls.append(
            dict(
                release=int(rev),
                action=action,
                status=res["status"],
                active=sorted(p["release_revision"] for p in active),
                proposals=[
                    dict(
                        release=p["release_revision"],
                        feedback_id=p["source_observation"]["feedback_id"],
                        attribution_release=p["attribution"]["release_revision"],
                        shots=[s["shot_id"] for s in p["attribution"]["overlaps"]],
                    )
                    for p in active
                ],
            )
        )
    return calls


def recon(events, steps, label):
    from workbench.storage import WorkbenchStore
    from workbench.analytics.feedback import (
        ingest_publication_observation,
        import_reviewer_feedback,
        generate_weight_tuning_proposals,
    )

    root = Path.cwd()
    store = WorkbenchStore(
        db_path=root / ("r6_" + label + ".db"),
        cache_dir=root / "cache",
        budget_log_path=root / "budget.jsonl",
        events_log_path=root / "events.jsonl",
    )
    calls = []
    for rev, action in steps:
        event = events[rev]
        pub = event["publication"]
        data = event["daily"]
        args = event["events"]["topic_" + action]
        ref = args["feedback_payload"]["production_ref"]
        obs = ingest_publication_observation(
            store,
            **{
                k: pub[k]
                for k in (
                    "account_id",
                    "project_id",
                    "platform",
                    "platform_post_id",
                    "release_revision",
                    "published_at",
                    "publication_id",
                    "handoff_id",
                )
            },
            observation_window="D1",
            observed_at=data["observed_at"],
            metrics={
                k: v
                for k, v in data.items()
                if k not in ("publication_id", "observed_at")
            },
            production_ref=ref,
            topic_domain="tech",
            tracking_manifest=pub["tracking_manifest"],
            duration_sec=2,
        )
        saved = exchange(
            "recon",
            rev,
            action,
            label,
            args,
            lambda payload: import_reviewer_feedback(
                store, **payload, tracking_manifest=pub["tracking_manifest"]
            ),
        )
        result = generate_weight_tuning_proposals(
            store, account_id=pub["account_id"], min_group_size=1
        )
        calls.append(
            dict(
                release=int(rev),
                action=action,
                approval=saved["approval_status"],
                stale_ignored=saved["stale_event_ignored"],
                duplicate=saved["deduplicated"],
                obs_duplicate=obs["deduplicated"],
                feedback_id=saved["feedback"]["feedback_id"],
                active=sorted(
                    {r for p in result["proposals"] for r in p["release_revisions"]}
                ),
                observation_rows=len(
                    store.list_feedback_observations(
                        account_id=pub["account_id"], mature_only=False
                    )
                ),
            )
        )
    return calls


def draft_edges(events):
    from planner.config import PlannerConfig
    from planner.store.video_feedback import VideoFeedbackStore

    store = VideoFeedbackStore(PlannerConfig(workspace_dir=Path.cwd() / "draft_edges"))
    args7 = events["7"]["events"]["narrative_approved"]
    r1 = store.ingest_review_feedback(**args7, current_draft_revision=10)
    assert r1["status"] == "ingested"
    # Same dedupe_key with mutated release_revision must be blocked by D7.
    tampered_fb = json.loads(json.dumps(args7["review_feedback"]))
    tampered_fb["production_ref"]["release_revision"] = 8
    tampered_map = dict(args7["timeline_mapping"], release_revision=8)
    binding_changed = store.ingest_review_feedback(
        timeline_mapping=tampered_map,
        review_feedback=tampered_fb,
        expected_project_id=args7["expected_project_id"],
        expected_account_id=args7["expected_account_id"],
        current_draft_revision=10,
    )
    # Retract 7, then try re-approving with higher decision_seq -> D7 keeps retracted.
    ret7 = store.ingest_review_feedback(
        **events["7"]["events"]["narrative_retracted"], current_draft_revision=10
    )
    assert ret7["status"] == "retracted"
    reapproved_fb = json.loads(json.dumps(args7["review_feedback"]))
    reapproved_fb["decision_seq"] = 4
    reapprove = store.ingest_review_feedback(
        timeline_mapping=args7["timeline_mapping"],
        review_feedback=reapproved_fb,
        expected_project_id=args7["expected_project_id"],
        expected_account_id=args7["expected_account_id"],
        current_draft_revision=10,
    )
    # Topic (Recon) feedback sent to D7 must be skipped.
    topic_args = events["7"]["events"]["topic_approved"]
    non_draft = store.ingest_review_feedback(
        timeline_mapping=args7["timeline_mapping"],
        review_feedback=topic_args["feedback_payload"],
        expected_project_id=args7["expected_project_id"],
        expected_account_id=args7["expected_account_id"],
        current_draft_revision=10,
    )
    return dict(
        binding_changed_code=binding_changed.get("code"),
        reapprove_retracted_status=reapprove.get("status"),
        active_after_reapprove=len(store.list_proposals()),
        non_draft_target_status=non_draft.get("status"),
        non_draft_target_code=non_draft.get("code"),
    )


def recon_edges(events):
    from workbench.storage import WorkbenchStore
    from workbench.analytics.feedback import (
        ingest_publication_observation,
        import_reviewer_feedback,
    )

    root = Path.cwd()
    store = WorkbenchStore(
        db_path=root / "r6_edges.db",
        cache_dir=root / "cache_edges",
        budget_log_path=root / "budget_edges.jsonl",
        events_log_path=root / "events_edges.jsonl",
    )
    pub7 = events["7"]["publication"]
    data7 = events["7"]["daily"]
    ref7 = events["7"]["events"]["topic_approved"]["feedback_payload"]["production_ref"]
    # Same platform_post_id across release_revision 7 and 8 -> two isolated observation rows.
    obs7 = ingest_publication_observation(
        store,
        account_id=pub7["account_id"],
        project_id=pub7["project_id"],
        platform=pub7["platform"],
        platform_post_id=pub7["platform_post_id"],
        release_revision=7,
        published_at=pub7["published_at"],
        publication_id=pub7["publication_id"],
        handoff_id=pub7["handoff_id"],
        observation_window="D1",
        observed_at=data7["observed_at"],
        metrics={
            k: v for k, v in data7.items() if k not in ("publication_id", "observed_at")
        },
        production_ref=ref7,
        topic_domain="tech",
        tracking_manifest=pub7["tracking_manifest"],
        duration_sec=2,
    )
    obs8 = ingest_publication_observation(
        store,
        account_id=pub7["account_id"],
        project_id=pub7["project_id"],
        platform=pub7["platform"],
        platform_post_id=pub7["platform_post_id"],
        release_revision=8,
        published_at=pub7["published_at"],
        publication_id=pub7["publication_id"],
        handoff_id=pub7["handoff_id"],
        observation_window="D1",
        observed_at=data7["observed_at"],
        metrics={
            k: v for k, v in data7.items() if k not in ("publication_id", "observed_at")
        },
        production_ref=dict(ref7, release_revision=8),
        topic_domain="tech",
        tracking_manifest=pub7["tracking_manifest"],
        duration_sec=2,
    )
    # Narrative feedback must be excluded from topic proposals.
    narr = import_reviewer_feedback(
        store,
        project_id=pub7["project_id"],
        feedback_payload=events["7"]["events"]["narrative_approved"]["review_feedback"],
        tracking_manifest=pub7["tracking_manifest"],
    )
    rows = store.list_feedback_observations(
        account_id=pub7["account_id"], mature_only=False
    )
    return dict(
        same_post_two_releases_obs_rows=len(rows),
        distinct_obs_ids=obs7["observation"]["observation_id"]
        != obs8["observation"]["observation_id"],
        narrative_is_topic=narr["is_topic_feedback"],
        narrative_eligible=narr["eligible_for_proposals"],
    )


if __name__ == "__main__":
    mode = sys.argv[1]
    data = json.loads(Path("controls.json").read_bytes())
    consume = {"draft": draft, "recon": recon}[mode]
    edge_fn = {"draft": draft_edges, "recon": recon_edges}[mode]
    steps = (
        ("7", "approved"),
        ("8", "approved"),
        ("7", "approved"),
        ("7", "retracted"),
        ("7", "approved"),
    )
    plans = json.loads(Path("plans.json").read_bytes())[
        "narrative_plans" if mode == "draft" else "topic_plans"
    ]
    guarded = [
        step
        for step, plan in zip(steps, plans, strict=True)
        if plan in ("deliver", "retract")
    ]
    result = dict(
        raw=consume(data, steps, "raw"),
        guarded=consume(data, guarded, "guarded"),
        edge_checks=edge_fn(data),
    )
    Path(mode + "_isolation.json").write_text(json.dumps(result, indent=2) + "\n")
