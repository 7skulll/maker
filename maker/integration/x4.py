"""Read-only X4 joins. Keep the Maker mapping and Reviewer artifacts byte-verifiable."""

import json
import re
from .protocol import Error, digest, load_package, sha


def _revision(record, label):
    if not isinstance(record, dict):
        raise Error("INVALID_REFERENCE", label)
    value = record.get("release_revision")
    if type(value) is not int or value < 1:
        raise Error(
            "EXPLICIT_RELEASE_REQUIRED",
            label,
            "Reviewer",
            "supply original registration with production_ref.release_revision",
        )
    alias = record.get("published_revision")
    if alias is not None and (type(alias) is not int or alias != value):
        raise Error("RELEASE_REVISION_MISMATCH", label)
    return value


def _match(record, expected, label):
    for field, value in expected.items():
        actual = record.get(field)
        if (
            value is None
            or value == ""
            or type(actual) is not type(value)
            or actual != value
        ):
            raise Error(
                field.upper() + "_MISMATCH",
                label,
                "Reviewer",
                "check the same publication and mapping",
            )


def timeline(package):
    manifest, raw, files = load_package(package)
    matches = [
        (a, json.loads(files[a.path]))
        for a in manifest.artifacts
        if a.kind == "timeline_mapping"
    ]
    matches = [
        (a, m) for a, m in matches if m.get("final_revision") == manifest.revision
    ]
    if manifest.stage != "final" or len(matches) != 1:
        raise Error("EXPECTED_FINAL_MAPPING", manifest.project_id)
    artifact, mapping = matches[0]
    _match(
        mapping,
        dict(
            project_id=manifest.project_id,
            account_id=manifest.profile_id,
            final_revision=manifest.revision,
        ),
        "M7",
    )
    if mapping.get("timeline_digest") != digest(
        {k: v for k, v in mapping.items() if k != "timeline_digest"}
    ):
        raise Error("HASH_MISMATCH", artifact.id)
    return mapping, sha(raw), artifact


def bind_release(package, registration, publication, mapping_receipt):
    """Require an explicit pre-default request AND its Reviewer response.

    The mapping import response alone is insufficient: Reviewer may have inferred
    its release_revision from final_revision before any publication existed.
    """
    mapping, project_sha, artifact = timeline(package)
    if not all(
        isinstance(x, dict) for x in (registration, publication, mapping_receipt)
    ):
        raise Error("INVALID_REFERENCE", "registration")
    if "publication_id" in registration or "snapshot_coverage" in registration:
        raise Error("ORIGINAL_REQUEST_REQUIRED", "registration")
    ref = registration.get("production_ref") or {}
    release = _revision(ref, "registration")
    mapping_id = registration.get("mapping_id") or ref.get("mapping_id")
    identity = dict(project_id=mapping["project_id"], account_id=mapping["account_id"])
    post = dict(
        platform=registration.get("platform"),
        platform_post_id=registration.get("platform_post_id"),
    )
    expected = dict(
        mapping_id=mapping_id,
        timeline_digest=mapping["timeline_digest"],
        release_revision=release,
    )
    # Legacy responses can reuse a mapping across releases. Never infer the binding.
    _match(
        mapping_receipt,
        {
            **identity,
            **expected,
            "cp_revision": mapping["final_revision"],
            "package_project_sha256": project_sha,
            "job_slug": mapping["job_slug"],
            "total_frames": mapping["total_frames"],
            "digest_origin": "maker_verified",
        },
        "Reviewer mapping",
    )
    if (
        isinstance(mapping_receipt.get("fps"), bool)
        or mapping_receipt.get("fps") != mapping["fps"]
    ):
        raise Error("FPS_MISMATCH", "Reviewer mapping")
    _match(registration, dict(account_id=identity["account_id"]), "registration")
    _match(publication, {**identity, **post, **expected}, "publication")
    returned = publication.get("production_ref") or {}
    _revision(returned, "publication.production_ref")
    _match(returned, expected, "publication.production_ref")
    if not publication.get("publication_id") or not publication.get("published_at"):
        raise Error("MISSING_PUBLICATION", identity["project_id"])
    for record in (registration, ref, publication, returned, mapping):
        for key, value in {
            **identity,
            **expected,
            **post,
            "final_revision": mapping["final_revision"],
            "published_revision": release,
        }.items():
            if record.get(key) is not None:
                _match(record, {key: value}, "release binding")
    return dict(
        **identity,
        **post,
        **expected,
        publication_id=publication["publication_id"],
        final_revision=mapping["final_revision"],
        script_revision=mapping["script_revision"],
        project_sha256=project_sha,
        mapping_path=artifact.path,
        mapping_sha256=artifact.sha256,
        mapping_receipt_digest=digest(mapping_receipt),
        registration_digest=digest(registration),
        publication_digest=digest(publication),
    )


def check_feedback(binding, package):
    """Check Reviewer CP evidence without importing its revision into Maker's chain."""
    manifest, raw, files = load_package(package)
    identity = {k: binding[k] for k in ("project_id", "account_id")}
    _match(
        dict(project_id=manifest.project_id, account_id=manifest.profile_id),
        identity,
        "feedback package",
    )
    artifacts = {a.id: a for a in manifest.artifacts}
    rows = [a for a in manifest.artifacts if a.kind == "review_feedback"]
    if (
        manifest.stage != "feedback"
        or manifest.status != "ready"
        or len(rows) != 1
        or len(manifest.decisions) != 1
    ):
        raise Error("EXPECTED_REVIEW_FEEDBACK", manifest.project_id)
    row = rows[0]
    fb = json.loads(files[row.path])
    if (
        not all(
            isinstance(fb.get(k), str) and fb[k].strip()
            for k in ("feedback_id", "review_id", "finding_id")
        )
        or type(fb.get("review_version")) is not int
        or fb["review_version"] < 1
    ):
        raise Error("INVALID_REVIEW_FEEDBACK", row.id)
    _match(fb, identity, "feedback")
    ref = fb.get("production_ref") or {}
    _revision(ref, "feedback")
    for extra in (ref, fb):
        for k in ("project_id", "account_id", "final_revision"):
            if extra.get(k) is not None:
                _match(extra, {k: binding[k]}, "feedback")
        if extra.get("published_revision") is not None:
            _match(
                extra, {"published_revision": binding["release_revision"]}, "feedback"
            )
    _match(
        ref,
        {
            k: binding[k]
            for k in (
                "release_revision",
                "timeline_digest",
                "mapping_id",
                "publication_id",
                "platform",
                "platform_post_id",
            )
        },
        "production_ref",
    )
    for k in (
        "platform",
        "platform_post_id",
        "publication_id",
        "timeline_digest",
        "release_revision",
        "mapping_id",
    ):
        if fb.get(k) is not None:
            _match(fb, {k: binding[k]}, "feedback")
    state = fb.get("approval_status")
    if (
        state not in ("approved", "exported", "rejected")
        or not fb.get("approved_by")
        or not fb.get("approved_at")
    ):
        raise Error("MISSING_FEEDBACK_DECISION", row.id)
    decision = artifacts[manifest.decisions[0]]
    d = json.loads(files[decision.path])
    if not isinstance(fb["approved_by"], str):
        raise Error("MISSING_FEEDBACK_DECISION", row.id)
    actor = fb["approved_by"].strip()
    if not actor:
        raise Error("MISSING_FEEDBACK_DECISION", row.id)
    actor = (
        re.sub(r"\s+", "-", actor)
        if actor == "user" or actor.startswith("user:")
        else "user:" + re.sub(r"\s+", "-", actor)
    )
    _match(
        d,
        dict(
            actor=actor,
            subject_id=row.id,
            subject_sha256=row.sha256,
            observed_artifact_sha256=row.sha256,
            decision="rejected" if state == "rejected" else "approved",
        ),
        "decision",
    )
    evidence = [
        json.loads(files[artifacts[key].path])
        for key in decision.depends_on
        if artifacts[key].kind == "evidence_bundle"
    ]
    if len(evidence) != 1 or row.id not in decision.depends_on:
        raise Error("MISSING_EVIDENCE", row.id)
    _match(
        evidence[0],
        {k: fb.get(k) for k in ("project_id", "review_id", "review_version")},
        "evidence",
    )
    scope = (fb.get("recommendation") or {}).get("applicable_scope")
    if state != "rejected":
        if not fb.get("evidence_ids") or not set(fb["evidence_ids"]) <= {
            e["evidence_id"] for e in evidence[0]["evidence"]
        }:
            raise Error("MISSING_EVIDENCE", row.id)
        _check_scope(binding, scope or {}, "recommendation")
        has_retention_attr = False
        for item in evidence[0]["evidence"]:
            if item["evidence_id"] not in fb["evidence_ids"]:
                continue
            _check_scope(binding, item, "evidence")
            if item.get("kind") == "retention_drop_attribution":
                has_retention_attr = True
                _match(
                    item,
                    {
                        k: binding[k]
                        for k in (
                            "publication_id",
                            "release_revision",
                            "timeline_digest",
                        )
                    },
                    "attribution",
                )
        if isinstance(fb.get("retention_drop_interval"), dict):
            _match(
                scope or {},
                {k: binding[k] for k in ("release_revision", "timeline_digest")},
                "recommendation",
            )
            if not has_retention_attr:
                raise Error("MISSING_ATTRIBUTION_EVIDENCE", row.id)
        if fb.get("window_mature") is not True or fb.get("retracted_at"):
            raise Error("INACTIVE_FEEDBACK", row.id)
    elif isinstance(scope, dict):
        _check_scope(binding, scope, "recommendation")
    if fb.get("recommendation", {}).get("target_system") not in (
        None,
        fb.get("target_system"),
    ):
        raise Error("TARGET_MISMATCH", row.id)
    target = {"draft": "D7", "recon": "R6"}.get(fb.get("target_system"))
    if not target:
        raise Error("UNKNOWN_TARGET", row.id)
    return dict(
        **binding,
        feedback_project_sha256=sha(raw),
        feedback_sha256=row.sha256,
        feedback_path=row.path,
        feedback_revision=manifest.revision,
        feedback_id=fb["feedback_id"],
        review_id=fb["review_id"],
        review_version=fb["review_version"],
        finding_id=fb["finding_id"],
        decision_seq=fb.get("decision_seq"),
        target=target,
        approval_status=state,
        action="retract" if state == "rejected" else "deliver",
        consumer_status="unconfirmed",
    )


def consumer_input(package, registration, publication, mapping_receipt, feedback):
    """Produce function arguments, never a modified CP mapping or feedback file."""
    binding = bind_release(package, registration, publication, mapping_receipt)
    delivery = check_feedback(binding, feedback)
    _, raw, files = load_package(feedback)
    if sha(raw) != delivery["feedback_project_sha256"]:
        raise Error("HASH_MISMATCH", "feedback")
    payload = json.loads(files[delivery["feedback_path"]])
    if delivery["target"] == "D7":
        mapping, project_sha, _ = timeline(package)
        if project_sha != binding["project_sha256"]:
            raise Error("HASH_MISMATCH", "project")
        # D7 reads release_revision twice, including for its own interval mapper.
        # timeline_digest references the original M7 body. Hash the adapter separately.
        view = {
            k: mapping[k]
            for k in (
                "project_id",
                "account_id",
                "final_revision",
                "fps",
                "total_frames",
                "shots",
                "timeline_digest",
            )
        }
        view["release_revision"] = binding["release_revision"]
        args = dict(
            timeline_mapping=view,
            review_feedback=payload,
            expected_project_id=binding["project_id"],
            expected_account_id=binding["account_id"],
        )
    else:
        args = dict(project_id=binding["project_id"], feedback_payload=payload)
    return dict(**delivery, arguments=args, arguments_digest=digest(args))


_RELEASE_FIELDS = (
    "project_id",
    "account_id",
    "platform",
    "platform_post_id",
    "publication_id",
    "mapping_id",
    "timeline_digest",
    "release_revision",
    "final_revision",
)


def _check_scope(binding, record, label):
    if not isinstance(record, dict):
        raise Error("INVALID_REFERENCE", label)
    expected = {k: binding[k] for k in _RELEASE_FIELDS}
    expected["published_revision"] = binding["release_revision"]
    _match(
        record, {k: v for k, v in expected.items() if record.get(k) is not None}, label
    )


def plan_feedback(package, events):
    """Replay validated history in order. Only the last entry is a candidate."""
    if not isinstance(events, list) or not events:
        raise Error("EMPTY_HISTORY", "events")
    rows = [
        (_validate_event(package, event), event.get("current_publication"))
        for event in events
    ]
    return _plan(package, events[-1], rows)


def _validate_event(package, event):
    return consumer_input(
        package,
        event["registration"],
        event["publication"],
        event["mapping_receipt"],
        event["feedback"],
    )


def _plan(package, event, rows):
    latest = {}
    owners = {}
    subjects = {}
    latest_review_version = {}
    post_max_release = {}
    for delivery, cur_hint in rows:
        seq = delivery["decision_seq"]
        if type(seq) is not int or seq < 1:
            raise Error("INVALID_DECISION_SEQ", delivery["feedback_id"])
        subject = tuple(
            delivery[k]
            for k in ("project_id", "review_id", "review_version", "finding_id")
        )
        owner = tuple(delivery[k] for k in (*_RELEASE_FIELDS, "target", "feedback_id"))
        feedback_key = (delivery["project_id"], delivery["feedback_id"])
        if (
            owners.setdefault(subject, owner) != owner
            or subjects.setdefault(feedback_key, subject) != subject
        ):
            raise Error("FEEDBACK_REBOUND", delivery["feedback_id"])
        post_keys = (
            ("pub", delivery["project_id"], delivery["publication_id"]),
            (
                "post",
                delivery["project_id"],
                delivery["platform"],
                delivery["account_id"],
                delivery["platform_post_id"],
            ),
        )
        prior_max_release = max(
            (post_max_release.get(k, 0) for k in post_keys), default=0
        )
        rv_key = (delivery["project_id"], delivery["review_id"], delivery["finding_id"])
        prev_rv = latest_review_version.get(rv_key, 0)
        prior = latest.get(subject)
        if prior and seq < prior["decision_seq"]:
            status = "stale"
        elif prior and seq == prior["decision_seq"]:
            if prior["arguments_digest"] != delivery["arguments_digest"]:
                raise Error("DECISION_CONFLICT", delivery["feedback_id"])
            status = "duplicate"
        elif (
            prior
            and prior["action"] == "retract"
            and delivery["action"] == "deliver"
            and delivery["target"] == "D7"
        ):
            raise Error(
                "RETRACTED_FEEDBACK_FINAL",
                delivery["feedback_id"],
                "Reviewer",
                "create a new review_version instead of re-approving a retracted D7 feedback",
            )
        elif delivery["action"] == "deliver" and delivery["review_version"] < prev_rv:
            status = "stale"
        else:
            latest[subject] = delivery
            latest_review_version[rv_key] = max(prev_rv, delivery["review_version"])
            status = delivery["action"]
        seen_release = delivery["release_revision"]
        if (
            isinstance(cur_hint, dict)
            and cur_hint.get("publication_id") == delivery["publication_id"]
            and type(cur_hint.get("release_revision")) is int
            and cur_hint["release_revision"] >= 1
        ):
            seen_release = max(seen_release, cur_hint["release_revision"])
        for k in post_keys:
            post_max_release[k] = max(post_max_release.get(k, 0), seen_release)
    # A cached POST response may describe a superseded version of this post.
    # Allow an old release's withdrawal even after the live post has moved on.
    if status == "deliver":
        current = event.get("current_publication")
        if not isinstance(current, dict):
            raise Error("CURRENT_PUBLICATION_REQUIRED", delivery["publication_id"])
        _match(
            current,
            {"publication_id": delivery["publication_id"]},
            "current publication",
        )
        _match(
            current,
            {"release_revision": delivery["release_revision"]},
            "current publication",
        )
        bind_release(package, event["registration"], current, event["mapping_receipt"])
        if delivery["release_revision"] < prior_max_release:
            raise Error(
                "RELEASE_SUPERSEDED",
                delivery["publication_id"],
                "Reviewer",
                "post already observed at a higher release_revision; verify Reviewer history",
            )
    if status in ("duplicate", "stale"):
        delivery.pop("arguments")
    latest_seq = (
        latest[subject]["decision_seq"]
        if subject in latest
        else delivery["decision_seq"]
    )
    return dict(**delivery, plan=status, latest_decision_seq=latest_seq)
