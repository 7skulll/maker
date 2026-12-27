"""Offline M7 checks shared by sealing and historical replay."""

from fractions import Fraction
import json
import re

from libs.media_kit import generate_srt
from maker.maker1.git_sync import compute_bundle_digest
from maker.protocol.media import check_media
from maker.protocol.render_bundle import RenderManifest
from maker.renderers.three_runtime import BUNDLE_VENDOR_REL
from .protocol import Error, digest, read_file, sha, check_graph


def require(ok, field, code="FINAL_MISMATCH"):
    if not ok:
        raise Error(code, field)


def read_evidence(blob):
    """Reject conflicting duplicate JSON keys before a decoder can discard them."""

    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                require(
                    obj[key] == value and type(obj[key]) is type(value),
                    key,
                    "CONFLICTING_FIELD",
                )
            obj[key] = value
        return obj

    return json.loads(blob, object_pairs_hook=unique)


def match(records, **expected):
    for record in records:
        for k, v in expected.items():
            if k in record:
                require(record[k] == v and not isinstance(record[k], bool), k)


def check_edit(index, manifest, job=None, media=None):
    v1 = manifest.schema_version == 1
    shots = index["shots"]
    nodes = index["dependencies"]
    for key in check_graph({k: n["parents"] for k, n in nodes.items()}):
        node = nodes[key]
        require(
            node["sha256"]
            == digest(
                [node["value"], [(k, nodes[k]["sha256"]) for k in node["parents"]]]
            ),
            key,
            "HASH_MISMATCH",
        )
    require(
        nodes["output:full"]["parents"]
        == ["master:audio", *("render:" + s["shot_id"] for s in shots)],
        "shot order",
    )
    require(shots and len({s["shot_id"] for s in shots}) == len(shots), "shot_ids")
    cuts = [0]
    hashes = []
    audio = manifest.audio.master_audio_path
    require(audio and manifest.fps == index["fps"], "audio/fps")
    paths = {audio}
    for act in manifest.acts:
        require(
            act.transition_in == "hard_cut"
            and act.transition_sec == 0
            and (
                act.mode == "opaque_html" and not act.video_clips and not act.plate_path
                if v1
                else bool(act.video_clips)
            ),
            act.act_id,
        )
        paths.add(act.html_path)
        paths.update(p for p in act.extra_assets if p != BUNDLE_VENDOR_REL)
        for clip in act.video_clips or [None]:
            require(len(cuts) <= len(shots), act.act_id)
            s = shots[len(cuts) - 1]
            sid = s["shot_id"]
            start = cuts[-1]
            end = start + (clip or act).duration_frames
            require(
                sid
                and s["act_id"] == act.act_id
                and s["start_frame"] == start
                and s["end_frame"] == end
                and all(
                    type(s[k + "_frame"]) is int
                    and s[k + "_ms"] == round(s[k + "_frame"] * 1000 / manifest.fps)
                    for k in ("start", "end")
                )
                and s["media_path"] == (clip.media_path if clip else act.html_path)
                and s["source_in_ms"] == (clip.source_in_ms if clip else 0),
                sid,
                "EDIT_MISMATCH",
            )
            cuts.append(end)
            node = index["dependencies"].get("render:" + sid)
            require(node, sid, "EDIT_MISMATCH")
            if v1:
                require(sid == act.act_id, sid)
                if job is None:
                    continue
                html = read_file(job, act.html_path)
                require(
                    re.findall(rb"\bconst\s+originFrame\s*=\s*(\d+)\s*;", html)
                    == [str(start).encode()],
                    sid,
                    "HTML_CUT",
                )
                hashes.append(sha(html))
                parts = [hashes[-1]]
            else:
                parts = [clip.model_dump(), act.props]
            require(
                s["render_sha256"] == digest([node["sha256"], *parts]),
                sid,
                "HASH_MISMATCH",
            )
    require(
        len(shots) == len(cuts) - 1 and cuts[-1] == index["total_frames"],
        "total_frames",
    )
    if job is not None:
        require(
            sha(read_file(job, audio)) == index["audio_sha256"], audio, "HASH_MISMATCH"
        )
        base = dict(index)
        expected = base.pop("content_digest")
        if v1:
            content = [base, manifest.model_dump(), hashes]
        else:
            require(
                not check_media(media or job, manifest), "media", "MISSING_ARTIFACT"
            )
            base.pop("job_slug")
            content = [
                base,
                manifest.model_dump(
                    exclude={"job_slug", "project_name", "render_mode", "trace_id"}
                ),
                {p: sha(read_file(job, p)) for p in paths},
            ]
        require(digest(content) == expected, "content_digest", "HASH_MISMATCH")
    return cuts


def check_result(index, manifest, qa, state, bundle, cuts, srt):
    for key in qa.keys() & state.keys():
        require(
            qa[key] == state[key]
            and isinstance(qa[key], bool) == isinstance(state[key], bool),
            key,
            "CONFLICTING_FIELD",
        )
    checks = qa.get("handoff_qa", {})
    work = checks.get("work_order", {})
    floor = checks.get("floor_and_format", {})
    ver = qa.get("verify_video_output", {})
    probe = ver.get("probe", {})
    profile = qa.get("preview_profile", {})
    slug = index["job_slug"]
    require(
        all(
            r.get("job_slug") == slug and r.get("render_mode") == "final"
            for r in (qa, state, manifest.model_dump())
        )
        and state["bundle_sha256"] == bundle
        and state["status"] == "succeeded"
        and state["qa_ok"] is True
        and qa["ok"] is True
        and ver.get("ok", True) is True
        and probe.get("has_audio", True) is True
        and all(
            v["ok"] is True
            for k, v in checks.items()
            if k not in ("work_order", "actual_mp4")
        ),
        slug,
    )
    rows = [qa, state, ver, probe, profile, work, floor, checks]
    require(
        all(r.get("ok", True) is True and r.get("qa_ok", True) is True for r in rows),
        "qa_ok",
    )
    match(
        rows,
        account_id=index["account_id"],
        script_project_sha256=index["script_project_sha256"],
    )
    if probe:
        require(probe.get("has_audio") is True, "has_audio")
    if "actual_mp4" in checks:
        require(
            checks["actual_mp4"].get("sha256") == state.get("mp4_sha256")
            and checks["actual_mp4"].get("size_bytes") == state.get("mp4_size_bytes"),
            "actual_mp4",
        )
    if work:
        require(
            work.get("bundle_sha256") == bundle
            and work.get("job_slug") == slug
            and work.get("render_mode") == "final",
            "work_order",
        )
    require(work or qa.get("bundle_sha256") == bundle, "QA bundle")
    for key in (
        "duration_sec",
        "encoder_used",
        "cache_hits",
        "elapsed_sec",
        "status",
        "content_digest",
        "script_project_sha256",
    ):
        values = [r[key] for r in rows + [index] if key in r]
        if values:
            match(rows + [index], **{key: values[0]})
    match(
        rows,
        job_slug=slug,
        render_mode="final",
        bundle_sha256=bundle,
        actual_frames=cuts[-1],
        expected_frames=cuts[-1],
        total_frames=cuts[-1],
        width=manifest.width,
        height=manifest.height,
        actual_width=manifest.width,
        actual_height=manifest.height,
        expected_width=manifest.width,
        expected_height=manifest.height,
        expected_fps=manifest.fps,
        total_acts=len(manifest.acts),
        script_revision=index["script_revision"],
        project_id=index["project_id"],
        audio_sha256=index["audio_sha256"],
    )
    match([profile], mode="final")
    match([work], acts=len(manifest.acts), schema_version=manifest.schema_version)
    require(any("actual_frames" in r for r in (qa, ver, probe, floor)), "actual_frames")
    require(
        any(
            k in r
            for r in (qa, ver, probe, profile, floor)
            for k in ("fps", "nominal_r_frame_rate", "nominal_fps")
        ),
        "fps",
    )
    for row in rows:
        for key in (
            "fps",
            "nominal_fps",
            "nominal_r_frame_rate",
            "avg_frame_rate",
            "r_frame_rate",
        ):
            if key in row:
                tolerance = (
                    0.001
                    if key in ("avg_frame_rate", "r_frame_rate")
                    or (row is probe and key == "fps")
                    else 0
                )
                require(
                    abs(float(Fraction(str(row[key]))) - manifest.fps) <= tolerance, key
                )
    require(checks.get("cut_check", {}).get("cut_frames", cuts) == cuts, "cut_frames")
    if "review_frames" in qa:
        from maker.maker2.review_frames import frame_plan

        plan = frame_plan(
            manifest, index["shots"], qa["contact_sheet_timestamps"], cuts[-1]
        )
        report = qa["review_frames"]
        require(
            all(report[k] == v for k, v in plan.items())
            and [s["frame"] for s in report["samples"]] == plan["frames"],
            "review_frames",
        )
    if manifest.subtitles:
        expected = generate_srt([c.model_dump() for c in manifest.subtitles])
        require(
            srt
            and srt.decode("utf-8-sig").replace("\r\n", "\n").rstrip()
            == expected.rstrip(),
            "subtitles",
        )
        sub = checks.get("subtitle_check", {})
        require(
            sub.get("matches_manifest", True) is True
            and sub.get("srt_cues", len(manifest.subtitles)) == len(manifest.subtitles),
            "subtitle_check",
        )
    else:
        require(not srt, "unexpected subtitles")
    mp4 = checks.get("actual_mp4", {})
    h = state.get("mp4_sha256")
    size = state.get("mp4_size_bytes")
    require(
        h
        and re.fullmatch("[0-9a-f]{64}", h)
        and h != "0" * 64
        and type(size) is int
        and size > 0
        and mp4.get("sha256", qa.get("mp4_sha256")) == h
        and mp4.get("size_bytes", qa.get("mp4_size_bytes")) == size,
        "mp4",
    )
    match(rows, mp4_sha256=h, mp4_size_bytes=size)
    match([probe], size_bytes=size)
    return dict(mp4_sha256=h, mp4_size_bytes=size)


def review(mapping, record, scope):
    ids = [s["shot_id"] for s in mapping["shots"]]
    require(
        record.get("scope") == scope
        and record.get("decision") == "approved"
        and re.fullmatch(r"user(?::\S+)?", record.get("actor", ""))
        and record.get("evidence_ref")
        and record.get("watched_with_audio") is True
        and record.get("shot_ids") == ids
        and (record.get("recorded_at_utc") or record.get("time_utc"))
        and (
            "segments" not in record
            or (
                [s["shot_id"] for s in record["segments"]] == ids
                and all(s["approved"] is True for s in record["segments"])
            )
        ),
        scope,
        "REVIEW_REQUIRED",
    )
    from datetime import datetime, timedelta

    when = record.get("recorded_at_utc", record.get("time_utc"))
    require(
        datetime.fromisoformat(when).utcoffset() == timedelta(0),
        scope,
        "REVIEW_REQUIRED",
    )
    if "recorded_at_utc" in record:
        match([record], time_utc=record["recorded_at_utc"])
    match(
        [record],
        content_digest=mapping["content_digest"],
        project_id=mapping["project_id"],
        script_revision=mapping["script_revision"],
    )
    if scope == "final":
        require(
            record.get("job_slug") == mapping["job_slug"]
            and record.get("bundle_sha256") == mapping["bundle_sha256"]
            and record.get("observed_artifact_sha256") == mapping["mp4_sha256"]
            and record.get("publication_authorized", False) is False,
            scope,
            "REVIEW_REQUIRED",
        )
        match(
            [record],
            **{
                k: mapping[k]
                for k in (
                    "project_id",
                    "script_revision",
                    "qa_sha256",
                    "state_sha256",
                    "content_digest",
                    "final_revision",
                )
            },
        )


def check_source(index, source, preview, cuts, scripts, board=None):
    record = read_evidence(preview)
    if source is not None:
        require(
            source["project"] == index["project_id"]
            and source["script_revision"] == index["script_revision"]
            and source["script_sha256"] in scripts
            and source["aac_sha256"] == index["audio_sha256"]
            and source["logical_cuts"] == source["final_partition"] == cuts
            and sha(preview) == source["preview_review_sha256"]
            and record["bundle_sha256"] == source["preview_bundle_sha256"],
            "source_map",
        )
        if board:
            require(sha(board.read_bytes()) == source["board_sha256"], "board")
            graph = json.loads(board.read_bytes())["lineage"]
            require(
                graph["input_sha256"] == index["script_project_sha256"]
                and graph["nodes"] == index["dependencies"]
                and all(
                    all(s[k] == v for k, v in row.items())
                    for s, row in zip(index["shots"], graph["shots"], strict=True)
                ),
                "lineage",
            )
    else:
        from .mapping import require_preview

        require_preview(index, record)
    review(index, record, "preview")


def check_job(job, index, bundle):
    require(compute_bundle_digest(job) == bundle, "bundle_sha256")
    require(json.loads(read_file(job, "content_map.json")) == index, "content_map")
    if (job / "job_trigger.json").exists():
        trigger = json.loads(read_file(job, "job_trigger.json"))
        require(
            trigger["bundle_sha256"] == bundle
            and trigger["job_slug"] == index["job_slug"]
            and trigger["render_mode"] == "final",
            "job_trigger",
        )


def verify_archive(package, job=None, media=None, board=None):
    """Validate the original CP bytes. No registry or publication side effects."""
    from .x4 import timeline
    from .protocol import load_package

    m, raw, files = load_package(package)
    mapping, h, artifact = timeline(package)
    require(m.status == "ready", "final", "REVIEW_REQUIRED")
    require(
        h == sha(raw)
        and not {"release_revision", "published_revision"} & mapping.keys(),
        "ready",
    )
    index = dict(mapping)
    for k in (
        "timeline_digest",
        "final_revision",
        "bundle_sha256",
        "qa_sha256",
        "state_sha256",
        "mp4_sha256",
        "mp4_size_bytes",
    ):
        index.pop(k)
    base = artifact.path.rsplit("/", 1)[0] + "/"

    def blob(name):
        require(base + name in files, name, "MISSING_ARTIFACT")
        return files[base + name]

    qa = blob("qa_report.json")
    state = blob("rendered_state.json")
    require(
        sha(qa) == mapping["qa_sha256"] and sha(state) == mapping["state_sha256"],
        "qa/state",
        "HASH_MISMATCH",
    )
    manifest = RenderManifest.model_validate_json(blob("render_manifest.json"))
    if job:
        check_job(job, index, mapping["bundle_sha256"])
        require(
            json.loads(read_file(job, "render_manifest.json"))
            == json.loads(blob("render_manifest.json")),
            "render_manifest",
        )
    cuts = check_edit(index, manifest, job, media)
    qa = read_evidence(qa)
    for sample in qa.get("review_frames", {}).get("samples", []):
        require(
            sha(blob(sample["path"])) == sample["sha256"], "sample", "HASH_MISMATCH"
        )
    state = read_evidence(state)
    srt = state["git_artifacts"].get("subtitles")
    meta = check_result(
        index,
        manifest,
        qa,
        state,
        mapping["bundle_sha256"],
        cuts,
        blob(srt) if srt else None,
    )
    match([mapping], **meta)
    ids = {a.id: a for a in m.artifacts}
    decisions = [json.loads(files[ids[k].path]) for k in m.decisions]
    scripts = {
        d["subject_sha256"]
        for d in decisions
        if d["scope"] == "script" and d["decision"] == "approved"
    }
    require(scripts, "script", "REVIEW_REQUIRED")
    source = (
        json.loads(blob("source_map.json"))
        if base + "source_map.json" in files
        else None
    )
    if job and (job / "source_map.json").exists():
        require(source == json.loads(read_file(job, "source_map.json")), "source_map")
    check_source(index, source, blob("preview_review.json"), cuts, scripts, board)
    record = read_evidence(blob("review_evidence.json"))
    review(mapping, record, "final")
    finals = [
        d
        for d in decisions
        if d["scope"] == "final" and d["evidence_ref"] == base + "review_evidence.json"
    ]
    require(len(finals) == 1, "final", "REVIEW_REQUIRED")
    d = finals[0]
    require(
        d["decision"] == "approved"
        and ids[d["subject_id"]].path == base + "rendered_state.json"
        and d["actor"] == record["actor"]
        and d["observed_artifact_sha256"] == meta["mp4_sha256"]
        and d["time_utc"] == record.get("recorded_at_utc", record.get("time_utc")),
        "decision",
        "REVIEW_REQUIRED",
    )
    return dict(
        project_sha256=h,
        timeline_digest=mapping["timeline_digest"],
        shots=len(cuts) - 1,
        total_frames=cuts[-1],
        sources_checked=job is not None,
        mp4_source="Windows QA + state",
        **meta,
    )
