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


def seal_mapping(registry, project_id, parent_sha256, job, results):
    # Use the actual Git job, whose digest includes the mapping and excludes media.
    def read(root, name):
        return json.loads((root / name).read_bytes())

    index = read(job, "content_map.json")
    if {"release_revision","published_revision","timeline_digest","final_revision"} & index.keys():
        raise Error("RESERVED_REVISION_FIELD", project_id)
    qa = read(results, "qa_report.json")
    state = read(results, "rendered_state.json")
    manifest = read(job, "render_manifest.json")
    bundle = compute_bundle_digest(job)
    cursor = 0
    clips = [(a["act_id"], clip) for a in manifest["acts"] for clip in a["video_clips"]]
    for (act, clip), shot in zip(clips, index["shots"], strict=True):
        if (
            shot["act_id"] != act
            or shot["start_frame"] != cursor
            or shot["media_path"] != clip["media_path"]
            or shot["source_in_ms"] != clip["source_in_ms"]
            or shot["end_frame"] != cursor + clip["duration_frames"]
            or shot["start_ms"] != round(cursor * 1000 / index["fps"])
            or shot["end_ms"] != round(shot["end_frame"] * 1000 / index["fps"])
        ):
            raise Error("EDIT_MISMATCH", shot["shot_id"])
        cursor = shot["end_frame"]
    if not cursor or cursor != index["total_frames"] or manifest["fps"] != index["fps"]:
        raise Error("EDIT_MISMATCH", project_id)
    if (
        index["project_id"] != project_id
        or not all(x["job_slug"] == index["job_slug"] for x in (qa, state, manifest))
        or state["bundle_sha256"] != bundle
        or state["status"] != "succeeded"
        or state["qa_ok"] is not True
        or qa["ok"] is not True
        or qa["render_mode"] != "final"
        or manifest["render_mode"] != "final"
        or qa["fps"] != index["fps"]
        or qa["actual_frames"] != index["total_frames"]
    ):
        raise Error("FINAL_MISMATCH", project_id)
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
        qa_sha256=sha((results / "qa_report.json").read_bytes()),
        state_sha256=sha((results / "rendered_state.json").read_bytes()),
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
    # Technical registration does not imply a final review or a publication.
    receipt = registry.publish_revision(
        project_id=project_id,
        profile_id=m.profile_id,
        parent_sha256=parent_sha256,
        stage="final",
        status="draft",
        files=files,
        artifact_specs=specs,
        decisions=m.decisions,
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
