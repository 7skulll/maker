"""M7 outputs technical attribution only. Reviewer owns publication and findings."""

import json
from .protocol import Error, digest, encode, load_package, sha
from maker.maker1.git_sync import compute_bundle_digest


def render_index(graph, manifest, edit, audio_sha256):
    shots = []
    cursor = 0
    for act, sequence in zip(manifest.acts, edit.acts, strict=True):
        for clip, cut in zip(act.video_clips, sequence.cuts, strict=True):
            row = graph["shots"][len(shots)]
            cursor += clip.duration_frames
            if row["shot_id"] != cut.shot_id or row["end_frame"] != cursor:
                raise Error("EDIT_MISMATCH", cut.shot_id)
            shots.append(
                dict(
                    **row,
                    act_id=act.act_id,
                    media_path=clip.media_path,
                    source_in_ms=clip.source_in_ms,
                    render_sha256=digest(
                        [
                            graph["nodes"]["render:" + cut.shot_id]["sha256"],
                            clip.model_dump(),
                            act.props,
                        ]
                    ),
                )
            )
    if (
        len(shots) != len(graph["shots"])
        or cursor != graph["total_frames"]
        or graph["fps"] != manifest.fps
    ):
        raise Error("EDIT_MISMATCH", manifest.job_slug)
    return dict(
        project_id=graph["project_id"],
        account_id=graph["profile_id"],
        script_revision=graph["revision"],
        script_project_sha256=graph["input_sha256"],
        job_slug=manifest.job_slug,
        fps=graph["fps"],
        audio_sha256=audio_sha256,
        total_frames=cursor,
        dependencies=graph["nodes"],
        shots=shots,
    )


def seal_mapping(
    registry,
    project_id,
    parent_sha256,
    job,
    results,
    *,
    media=None,
    preview=None,
    final_review=None,
    board=None,
):
    from .evidence import (
        check_edit,
        check_job,
        check_result,
        read_evidence,
        check_source,
        require,
        review,
    )
    from .protocol import read_file
    from maker.protocol.render_bundle import RenderManifest

    index = read_evidence(read_file(job, "content_map.json"))
    if {
        "release_revision",
        "published_revision",
        "timeline_digest",
        "final_revision",
        "mp4_sha256",
        "mp4_size_bytes",
        "bundle_sha256",
        "qa_sha256",
        "state_sha256",
    } & index.keys():
        raise Error("RESERVED_REVISION_FIELD", project_id)
    evidence = {
        name: read_file(results, name)
        for name in ("qa_report.json", "rendered_state.json")
    }
    qa = read_evidence(evidence["qa_report.json"])
    state = read_evidence(evidence["rendered_state.json"])
    evidence["render_manifest.json"] = read_file(job, "render_manifest.json")
    raw_manifest = read_evidence(evidence["render_manifest.json"])
    bundle = compute_bundle_digest(job)
    require(index["project_id"] == project_id, project_id)
    meta = {}
    # Retain the unversioned clip-only technical interchange. Never eligible for ready.
    if "schema_version" not in raw_manifest and "content_digest" not in index:
        require(
            final_review is None
            and preview is None
            and set(raw_manifest) == {"job_slug", "render_mode", "fps", "acts"},
            "legacy draft",
        )
        from .evidence import match

        match(
            [qa, state, qa.get("verify_video_output", {}).get("probe", {})],
            bundle_sha256=bundle,
            render_mode="final",
            actual_frames=index["total_frames"],
            fps=index["fps"],
        )
        require(
            len({s["shot_id"] for s in index["shots"]}) == len(index["shots"]),
            "shot_ids",
        )
        clips = [
            (a["act_id"], c) for a in raw_manifest["acts"] for c in a["video_clips"]
        ]
        cursor = 0
        for (act, clip), shot in zip(clips, index["shots"], strict=True):
            require(clip["duration_frames"] > 0, act)
            end = cursor + clip["duration_frames"]
            require(
                shot["act_id"] == act
                and shot["start_frame"] == cursor
                and shot["end_frame"] == end
                and shot["media_path"] == clip["media_path"]
                and shot["source_in_ms"] == clip["source_in_ms"]
                and shot["start_ms"] == round(cursor * 1000 / index["fps"])
                and shot["end_ms"] == round(end * 1000 / index["fps"]),
                act,
                "EDIT_MISMATCH",
            )
            cursor = end
        require(
            cursor
            and cursor == index["total_frames"] == qa["actual_frames"]
            and raw_manifest["fps"] == index["fps"] == qa["fps"]
            and all(
                x["job_slug"] == index["job_slug"] for x in (state, qa, raw_manifest)
            )
            and state["bundle_sha256"] == bundle
            and state["status"] == "succeeded"
            and state["qa_ok"] is True
            and qa["ok"] is True
            and qa["render_mode"] == raw_manifest["render_mode"] == "final",
            project_id,
        )
    else:
        check_job(job, index, bundle)
        manifest = RenderManifest.model_validate(raw_manifest)
        cuts = check_edit(index, manifest, job, media)
        artifacts = state["git_artifacts"]
        for k in ("subtitles", "contact_sheet", "cover"):
            if k in artifacts:
                name = artifacts[k]
                require(
                    name not in evidence
                    and "/" not in name
                    and name.lower().endswith((".srt", ".png", ".jpg", ".jpeg")),
                    name,
                )
                evidence[name] = read_file(results, name)
        meta = check_result(
            index,
            manifest,
            qa,
            state,
            bundle,
            cuts,
            evidence.get(artifacts.get("subtitles")),
        )
        for sample in qa.get("review_frames", {}).get("samples", []):
            name = sample["path"]
            require(
                name == f"frame_{sample['frame']:07d}.jpg"
                and name == artifacts[f"sample_{sample['frame']}"],
                name,
            )
            evidence[name] = read_file(results, name)
            require(sha(evidence[name]) == sample["sha256"], name, "HASH_MISMATCH")
        if (job / "source_map.json").exists():
            evidence["source_map.json"] = read_file(job, "source_map.json")
    history = registry.rebuild(project_id)

    def find(h):
        return next((r for r in history if r["project_json_sha256"] == h), None)

    parent = find(parent_sha256)
    script = find(index["script_project_sha256"])
    if (
        not parent
        or not script
        or script["revision"] > parent["revision"]
        or script["revision"] != index["script_revision"]
    ):
        raise Error("REVISION_MISMATCH", project_id)
    if load_package(script["package_dir"])[0].stage != "script":
        raise Error("EXPECTED_SCRIPT", project_id)
    if any(
        load_package(row["package_dir"])[0].stage == "script"
        for row in history[script["revision"] : parent["revision"]]
    ):
        raise Error("STALE_SCRIPT", project_id)
    m, _, files = load_package(parent["package_dir"])
    if index["account_id"] != m.profile_id:
        raise Error("ACCOUNT_MISMATCH", project_id)
    rev = m.revision + 1
    mapping = dict(
        **index,
        final_revision=rev,
        bundle_sha256=bundle,
        qa_sha256=sha(evidence["qa_report.json"]),
        state_sha256=sha(evidence["rendered_state.json"]),
        **meta,
    )
    mapping["timeline_digest"] = digest(mapping)
    path = f"render/{rev}/timeline_mapping.json"
    files[path] = encode(mapping)
    # Legacy consumers pick the first timeline_mapping. Retain historical IDs.
    specs = [
        dict(
            id=f"timeline_{rev}",
            kind="timeline_mapping",
            path=path,
            depends_on=[
                a.id
                for a in m.artifacts
                if a.kind in ("script", "beats", "direction", "edit")
            ],
        )
    ]
    specs.extend(a.model_dump() for a in m.artifacts)
    decisions = list(m.decisions)
    if preview or final_review:
        require(preview and meta, "preview", "REVIEW_REQUIRED")
        evidence["preview_review.json"] = preview.read_bytes()
        source = (
            read_evidence(evidence["source_map.json"])
            if "source_map.json" in evidence
            else None
        )
        check_source(
            index,
            source,
            evidence["preview_review.json"],
            cuts,
            {a.sha256 for a in m.artifacts if a.kind == "script"},
            board,
        )
    if final_review:
        script_manifest, _, script_files = load_package(script["package_dir"])
        approved = [
            json.loads(script_files[a.path])
            for a in script_manifest.artifacts
            if a.id in script_manifest.decisions
        ]
        require(
            script_manifest.status == "ready"
            and any(
                d["scope"] == "script" and d["decision"] == "approved" for d in approved
            ),
            "script",
            "REVIEW_REQUIRED",
        )
        evidence["review_evidence.json"] = final_review.read_bytes()
        record = read_evidence(evidence["review_evidence.json"])
        review(mapping, record, "final")
        key = f"decision_final_{rev}"
        decisions.append(key)
        decision = dict(
            scope="final",
            actor=record["actor"],
            decision="approved",
            subject_id=f"state_{rev}",
            subject_sha256=mapping["state_sha256"],
            observed_artifact_sha256=mapping["mp4_sha256"],
            time_utc=record.get("recorded_at_utc", record.get("time_utc")),
            evidence_ref=f"render/{rev}/review_evidence.json",
        )
        dest = f"decisions/{key}.json"
        files[dest] = encode(decision)
        specs.append(
            dict(
                id=key,
                kind="decision",
                path=dest,
                depends_on=[f"state_{rev}", f"review_{rev}"],
            )
        )
    for n, (name, content) in enumerate(evidence.items()):
        key = {"rendered_state.json": "state", "review_evidence.json": "review"}.get(
            name, f"evidence_{n}"
        )
        dest = f"render/{rev}/{name}"
        files[dest] = content
        specs.append(
            dict(
                id=f"{key}_{rev}",
                kind="render_evidence",
                path=dest,
                depends_on=[f"timeline_{rev}"],
            )
        )
    require(bundle == compute_bundle_digest(job), "bundle_sha256")

    receipt = registry.publish_revision(
        project_id=project_id,
        profile_id=m.profile_id,
        parent_sha256=parent_sha256,
        stage="final",
        status="ready" if final_review else "draft",
        **m.model_extra,
        files=files,
        artifact_specs=specs,
        decisions=decisions,
        gaps=m.gaps,
        input_digest=mapping["timeline_digest"],
        config_digest="CP/1.0",
        tool_version="M7/1",
    )
    return dict(
        **receipt, mapping_path=path, timeline_digest=mapping["timeline_digest"]
    )


def overlap(mapping, start_ms, end_ms):
    if mapping["timeline_digest"] != digest(
        {k: v for k, v in mapping.items() if k != "timeline_digest"}
    ):
        raise Error("HASH_MISMATCH", "timeline_digest")
    rows = []
    for row in mapping["shots"]:
        n = min(end_ms, row["end_ms"]) - max(start_ms, row["start_ms"])
        if n > 0:
            rows.append(
                dict(
                    **row,
                    overlap_ms=n,
                    interval_coverage_ratio=n / (end_ms - start_ms),
                    shot_coverage_ratio=n / (row["end_ms"] - row["start_ms"]),
                )
            )
    return rows


def require_preview(index, record):
    """Check operator-supplied observation bindings. Never synthesize a review."""
    import re

    for field in ("bundle_sha256", "observed_artifact_sha256"):
        value = record.get(field, "")
        if not re.fullmatch("[a-f0-9]{64}", value) or value == "0" * 64:
            raise Error("MISSING_PREVIEW_EVIDENCE", field)
    if (
        record.get("scope") != "preview"
        or record.get("decision") != "approved"
        or not re.fullmatch(r"user(?::\S+)?", record.get("actor", ""))
        or not record.get("evidence_ref")
        or not record.get("time_utc")
        or record.get("watched_with_audio") is not True
        or record.get("content_digest") != index["content_digest"]
        or record.get("shot_ids") != [s["shot_id"] for s in index["shots"]]
    ):
        raise Error("REVIEW_REQUIRED", index["job_slug"])
