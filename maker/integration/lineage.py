"""Content fingerprints are scoped to nodes, independent of global revisions."""

from .protocol import Error, check_graph, digest
import re


def build(source, shots, *, voice=None, mix=None):
    nodes = {}
    locked = []

    def add(key, value, parents=(), lock=False):
        if key in nodes:
            raise Error("DUPLICATE_ID", key)
        if lock:
            locked.append(key)
        nodes[key] = dict(value=digest(value), parents=list(dict.fromkeys(parents)))

    sentences = source["sentences"]
    beats = source["beats"]
    for cid, value in source["claims"].items():
        add("claim:" + cid, value)
    for sid, s in sentences.items():
        refs = ["claim:" + r["claim_id"] for r in s.get("claim_refs", [])]
        add(
            "sentence:" + sid,
            [s["text"], s.get("kind"), s.get("claim_refs")],
            refs,
            s.get("locked"),
        )
        pronunciation = {
            k: v for k, v in source["pronunciation_map"].items() if k in s["text"]
        }
        pronunciation.update(s.get("pronunciation", {}))
        add(
            "voice:" + sid,
            [s["text"], pronunciation, voice, s.get("context"), "speech-2.8-hd"],
            lock=s.get("locked"),
        )
    for bid, b in beats.items():
        parents = ["sentence:" + s for s in b["sentence_ids"]]
        parents += [
            "beat:" + k for k in b.get("depends_on", []) + b.get("payoff_for", [])
        ]
        add(
            "beat:" + bid,
            {k: v for k, v in b.items() if k not in ("visual", "visual_goal")},
            parents,
            b.get("locked"),
        )
        add(
            "visual:" + bid,
            [b.get("visual"), b.get("visual_goal")],
            lock=b.get("locked"),
        )
    fps = source["brief"]["fps"]
    timeline = []
    cursor = 0
    covered = set()
    covered_beats = set()
    for shot in shots:
        key = shot["shot_id"]
        bids = shot["beat_ids"]
        if not bids or not set(bids) <= beats.keys():
            raise Error("MISSING_BEAT", key)
        covered_beats.update(bids)
        available = list(
            dict.fromkeys(s for b in bids for s in beats[b]["sentence_ids"])
        )
        ids = shot.get("sentence_ids") or available
        if not ids or not set(ids) <= set(available):
            raise Error("INVALID_SENTENCE_LINK", key)
        covered.update(ids)
        refs = [ref for sid in ids for ref in sentences[sid].get("claim_refs", [])]
        duration = shot["duration_frames"]
        if type(duration) is not int or duration <= 0:
            raise Error("INVALID_DURATION", key)
        row = dict(
            shot_id=key,
            beat_ids=bids,
            sentence_ids=ids,
            claim_refs=refs,
            start_frame=cursor,
            end_frame=cursor + duration,
            start_ms=round(cursor * 1000 / fps),
            end_ms=round((cursor + duration) * 1000 / fps),
        )
        timeline.append(row)
        cursor += duration
        parents = ["beat:" + b for b in bids] + ["visual:" + b for b in bids]
        parents += ["shot:" + s for s in shot.get("depends_on", [])]
        add(
            "shot:" + key,
            [shot.get("visual"), ids, source["brief"]["style_version"]],
            parents,
            shot.get("locked"),
        )
        add(
            "time:" + key,
            [fps, row["start_frame"], row["end_frame"]],
            lock=shot.get("locked"),
        )
        add(
            "render:" + key,
            [shot.get("edit"), shot.get("overlay")],
            ["shot:" + key, "time:" + key] + ["voice:" + s for s in ids],
        )
    if (
        source["audio_locked"]
        and cursor != source["brief"]["audio_timeline"]["total_frames"]
    ):
        raise Error("TIMELINE_MISMATCH", source["project_id"])
    if covered != sentences.keys() or covered_beats != beats.keys():
        raise Error("SHOT_COVERAGE", source["project_id"])
    add(
        "master:audio",
        [mix, source["brief"].get("audio_timeline")],
        ["voice:" + s for s in sentences],
    )
    add(
        "output:full",
        source["audio_locked"],
        ["master:audio"] + ["render:" + r["shot_id"] for r in timeline],
    )
    for k in check_graph({k: n["parents"] for k, n in nodes.items()}):
        n = nodes[k]
        n["sha256"] = digest(
            [n["value"], [(p, nodes[p]["sha256"]) for p in n["parents"]]]
        )
    return dict(
        project_id=source["project_id"],
        profile_id=source["profile_id"],
        input_sha256=source["input_sha256"],
        revision=source["revision"],
        fps=fps,
        nodes=nodes,
        locked=locked,
        shots=timeline,
        total_frames=cursor,
    )


def compare(old, new, decisions=()):
    if (old["project_id"], old["profile_id"]) != (new["project_id"], new["profile_id"]):
        raise Error("PROJECT_MISMATCH", new["project_id"])
    a, b = old["nodes"], new["nodes"]
    changed = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    kept = []
    pending = []
    for d in decisions:
        key = d.get("node")
        if not key:
            key = d.get("subject_id", "")
            if ":" not in key:
                key = d.get("scope", "") + ":" + key
        valid = (
            key in a
            and key in b
            and key not in changed
            and d.get("subject_sha256") == a[key]["sha256"]
            and d.get("evidence_ref")
            and re.fullmatch("[a-f0-9]{64}", d.get("observed_artifact_sha256", ""))
            and d["observed_artifact_sha256"] != "0" * 64
            and d.get("actor", "").split(":")[0] == "user"
        )
        (kept if valid else pending).append(d)
    # A changed pronunciation requires checking both joins, without regenerating neighbours.
    joins = set()
    for graph in (old, new):
        voices = [k for k in graph["nodes"] if k.startswith("voice:")]
        for left, right in zip(voices, voices[1:]):
            if left in changed or right in changed:
                joins.add((left, right))
    return dict(
        invalidated=changed,
        lock_conflicts=sorted(set(changed) & set(old["locked"])),
        preserved=kept,
        pending=pending,
        recheck_joins=sorted(joins),
        subtitle_review=[k for k in changed if k.startswith(("voice:", "time:"))],
        timeline=new["shots"],
    )


def for_plan(source, plan, links, staging):
    shots = []
    for seq in plan.sequences:
        for s in seq.shots:
            if s.shot_id not in links:
                raise Error("MISSING_SHOT_LINK", s.shot_id)
            visual = s.model_dump(
                exclude={
                    "start_frame",
                    "end_frame",
                    "review_status",
                    "review_findings",
                    "locked",
                    "beats",
                }
            )
            visual["beats"] = [
                {
                    **b.model_dump(),
                    "start_frame": b.start_frame - s.start_frame,
                    "end_frame": b.end_frame - s.start_frame,
                }
                for b in s.beats
            ]
            shots.append(
                dict(
                    **links[s.shot_id],
                    shot_id=s.shot_id,
                    duration_frames=s.duration_frames,
                    locked=s.locked or seq.locked,
                    overlay=[
                        o.model_dump()
                        for o in plan.overlays
                        if o.start_frame < s.end_frame and s.start_frame < o.end_frame
                    ],
                    visual=[visual, staging[s.shot_id].model_dump()],
                )
            )
    if len(links) != len(shots):
        raise Error("EXTRA_SHOT_LINK", plan.plan_id)
    return build(source, shots, mix=[e.model_dump() for e in plan.sound_events])


def retime(old, source, shots):
    """Project existing cuts through measured cue boundaries, including silence."""
    from bisect import bisect_left
    from copy import deepcopy

    a = old["brief"]["audio_timeline"]
    b = source["brief"]["audio_timeline"]
    if not a or not b or old["brief"]["fps"] != source["brief"]["fps"]:
        raise Error("MEASURED_AUDIO_REQUIRED", source["project_id"])
    if [c["cue_id"] for c in a["cues"]] != [c["cue_id"] for c in b["cues"]]:
        raise Error("CUE_ALIGNMENT_REQUIRED", source["project_id"])
    anchors = {0: 0, a["total_frames"]: b["total_frames"]}
    for before, after in zip(a["cues"], b["cues"]):
        for key in ("start_frame", "end_frame"):
            left, right = before[key], after[key]
            if anchors.setdefault(left, right) != right:
                raise Error("AMBIGUOUS_CUT", before["cue_id"])
    xs = sorted(anchors)
    if sorted(anchors.values()) != [anchors[x] for x in xs]:
        raise Error("CUE_ALIGNMENT_REQUIRED", source["project_id"])
    result = deepcopy(shots)
    cursor = previous = 0
    for shot in result:
        cursor += shot["duration_frames"]
        if cursor > a["total_frames"]:
            raise Error("TIMELINE_MISMATCH", shot["shot_id"])
        i = bisect_left(xs, cursor)
        lo, hi = xs[i - 1], xs[i]
        end = anchors[lo] + round(
            (cursor - lo) * (anchors[hi] - anchors[lo]) / (hi - lo)
        )
        if end <= previous:
            raise Error("COLLAPSED_SHOT", shot["shot_id"])
        shot["duration_frames"] = end - previous
        previous = end
    if cursor != a["total_frames"]:
        raise Error("TIMELINE_MISMATCH", source["project_id"])
    return result
