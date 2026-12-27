"""D5 → director. Never take a package's self-reported audio lock on trust."""

import json
from datetime import datetime
from pathlib import Path
import re
import subprocess

from maker.director.io import load_director_input
from .protocol import Error, check_graph, digest, load_package, read_file, sha


def keyed(rows, field):
    result = {row[field]: row for row in rows}
    if len(result) != len(rows) or not all(result):
        raise Error("DUPLICATE_ID", field)
    return result


def _beat_graph(narrative):
    """Resolve Draft question references to beat IDs in Maker's local view."""
    beats = keyed(narrative["beats"], "beat_id")
    owners = {}
    for bid, beat in beats.items():
        qid = beat.get("question_id")
        if qid:
            if qid in owners:
                raise Error("DUPLICATE_ID", qid)
            owners[qid] = bid
    questions = keyed(narrative.get("opening_questions", []), "question_id")
    for qid, question in questions.items():
        for field in ("opened_in_beat", "beat_id"):
            owner = question.get(field)
            if owner is not None:
                if owner not in beats:
                    raise Error("DANGLING_REFERENCE", qid, missing=[owner])
                if owners.setdefault(qid, owner) != owner:
                    raise Error("AMBIGUOUS_QUESTION", qid)
        end = question.get("resolved_in_beat")
        if end is not None and qid not in beats.get(end, {}).get("payoff_for", []):
            raise Error("PAYOFF_MISMATCH", qid)
    for qid, owner in owners.items():
        if qid in beats and qid != owner:
            raise Error("AMBIGUOUS_QUESTION", qid)
    resolved = {}
    for bid, beat in beats.items():
        refs = beat.get("payoff_for", [])
        targets = [owners.get(ref, ref) for ref in refs]
        resolved[bid] = dict(beat)
        if targets != refs:
            resolved[bid].update(payoff_for=targets, source_payoff_for=refs)
    check_graph(
        {
            bid: beat.get("depends_on", []) + beat.get("payoff_for", [])
            for bid, beat in resolved.items()
        }
    )
    return resolved


def _reviewed_support(src, link, recon):
    if not recon:
        return src.get("verified") is True and link.get("verified") is True
    try:
        reviewed = datetime.fromisoformat(link["reviewed_at"])
    except (KeyError, TypeError, ValueError):
        return False
    basis = link.get("review_basis")
    return (
        reviewed.tzinfo is not None
        and src.get("state") == "active"
        and src.get("is_test_fixture") is False
        and link.get("status") == "active"
        and not link.get("invalidation_reason")
        and src.get("verified", True) is True
        and link.get("verified", True) is True
        and isinstance(link.get("locator"), str)
        and link["locator"].strip()
        and isinstance(basis, str)
        and basis.strip()
        and not basis.strip().lower().startswith("corroborated_authority_tier:")
    )


def _source_refs(research, sentences, gaps):
    recon = "links" in research
    if recon and "evidence_links" in research:
        raise Error("AMBIGUOUS_EVIDENCE", research.get("project_id"))
    edges = research.get("links" if recon else "evidence_links", [])
    claims = keyed(research.get("claims", []), "claim_id")
    sources = keyed(research.get("sources", []), "source_id")
    used = {}
    for sid, s in sentences.items():
        if s.get("kind") in (None, "fact") and not s.get("claim_refs"):
            gaps.append("MISSING_CLAIM:" + sid)
        for ref in s.get("claim_refs", []):
            cid = ref["claim_id"]
            claim = claims.get(cid, {})
            links = [link for link in edges if link["claim_id"] == cid]
            evidence = [sources.get(link["source_id"]) for link in links]
            used[cid] = digest([claim, links, evidence])
            if (
                not ref.get("version")
                or claim.get("version") != ref["version"]
                or claim.get("state" if recon else "status") != "verified"
                or claim.get("status", "verified") != "verified"
                or any(
                    edge.get("relation") == "contradicts"
                    and edge.get("status", "active") == "active"
                    and edge.get("claim_version") == ref["version"]
                    for edge in links
                )
                or not any(
                    src
                    and _reviewed_support(src, link, recon)
                    and link.get("relation") == "supports"
                    and link.get("claim_version") == ref["version"]
                    and re.fullmatch("[a-f0-9]{64}", src.get("content_sha256", ""))
                    and src["content_sha256"] != "0" * 64
                    and link.get("source_content_sha256") == src["content_sha256"]
                    and ref.get("source_content_sha256")
                    in ("", None, src["content_sha256"])
                    for src, link in zip(evidence, links)
                )
            ):
                gaps.append("RECHECK_CLAIM:" + cid)
    return used


def consume(path, verification=None):
    media_root = None
    if isinstance(verification, Path):
        media_root = verification.parent
        verification = json.loads(verification.read_bytes())
    path = Path(path)
    root = path if path.is_dir() else path.parent
    brief_path = root / "director_input.json"
    if not path.is_dir() and path.name not in ("project.json", "director_input.json"):
        raise Error("EXPECTED_DIRECTOR_INPUT", path.name)
    gaps = []
    upstream_gaps = []
    sentences = {}
    beats = {}
    claims = {}
    approved = False
    if (root / "project.json").exists():
        m, raw, files = load_package(root)
        if m.stage != "script":
            raise Error("EXPECTED_SCRIPT", m.stage)

        def get(name):
            if name not in files:
                raise Error("MISSING_ARTIFACT", name)
            return json.loads(files[name])

        # An append-only revision may keep older D5 packages under different paths.
        by_id = {a.id: a for a in m.artifacts}
        inputs = [a for a in m.artifacts if a.kind == "director_input"]
        active = getattr(m, "active_director_input_id", None)
        if len(inputs) > 1 and not active:
            raise Error("AMBIGUOUS_DIRECTOR_INPUT", m.project_id)
        selected = by_id[active] if active else (inputs[0] if inputs else None)
        if selected and (
            selected.kind != "director_input"
            or Path(selected.path).name != "director_input.json"
        ):
            raise Error("INVALID_DIRECTOR_INPUT", selected.id)
        prefix = selected.path.removesuffix("director_input.json") if selected else ""
        brief_path = root / prefix / "director_input.json"
        data = get(prefix + "director_input.json")
        project = m.project_id
        revision = m.revision
        profile = m.profile_id
        upstream_gaps = [g.model_dump() for g in m.gaps]
        for g in m.gaps:
            if g.blocking:
                gaps.append(g.code + ":" + g.object_id)
        script = get(prefix + "script.json")
        narrative = get(prefix + "beats.json")
        if any(
            obj.get("project_id", project) != project for obj in (script, narrative)
        ):
            raise Error("PROJECT_MISMATCH", project)
        sentences = keyed(script["sentences"], "sentence_id")
        beats = _beat_graph(narrative)
        if (
            not sentences
            or {s for b in beats.values() for s in b["sentence_ids"]}
            != sentences.keys()
        ):
            raise Error("SENTENCE_COVERAGE", project)
        if prefix + "visual_brief.json" in files:
            for visual in get(prefix + "visual_brief.json").get("beat_visuals", []):
                beats[visual["beat_id"]]["visual"] = visual
        views = {
            "sentences": script.get("joiner", "").join(
                s["text"] for s in sentences.values()
            ),
            "director_input.json": data["script"],
            "script.json": script["full_text"],
            "tts_text": script["tts_text"],
        }
        if prefix + "script_full.md" in files:
            body = re.findall(
                r"<!-- SPOKEN_BODY_START -->\r?\n(.*?)\r?\n<!-- SPOKEN_BODY_END -->",
                files[prefix + "script_full.md"].decode(),
                re.S,
            )
            views["script_full.md"] = body[0] if len(body) == 1 else None
        else:
            gaps.append("MISSING_MARKDOWN")
        if len(set(views.values())) != 1:
            raise Error("TEXT_CONFLICT", project, "Draft", views=views)
        if script.get("pronunciation_map", {}) != data.get("pronunciation_map", {}):
            raise Error("PRONUNCIATION_CONFLICT", project)
        research = [get(a.path) for a in m.artifacts if a.kind == "research"]
        claims = _source_refs(
            max(
                research,
                key=lambda r: r.get("research_revision", r.get("revision", 0)),
                default={},
            ),
            sentences,
            gaps,
        )
        for key in m.decisions:
            d = get(by_id[key].path)
            if (
                d["scope"] == "script"
                and by_id[d["subject_id"]].path == prefix + "script.json"
            ):
                approved = (
                    d["decision"].lower()
                    in {"approve", "approved", "accept", "finalize"}
                    and verification is not None
                    and verification.get("decision_sha256") == by_id[key].sha256
                )
        if m.status != "ready":
            gaps.append("NOT_READY")
    else:
        raw = read_file(root, "director_input.json")
        data = json.loads(raw)
        project = data["project_slug"]
        revision = profile = None
        gaps.append("NO_CP_MANIFEST")
    if not approved:
        gaps.append("SCRIPT_APPROVAL_UNVERIFIED")
    input_hash = sha(raw)
    # A trusted, operator-supplied local observation is separate from Draft's export.
    audio = None
    if verification and approved and not gaps:
        if (
            verification["input_sha256"] != input_hash
            or not verification.get("evidence_ref")
            or verification.get("listened") is not True
            or verification.get("subtitles_checked") is not True
        ):
            raise Error("UNVERIFIED_AUDIO", project)
        audio = verification["audio"]
        media_root = media_root or root
        for key in ("audio", "subtitle"):
            if (
                sha(read_file(media_root, audio[key + "_path"]))
                != audio[key + "_sha256"]
            ):
                raise Error("HASH_MISMATCH", key)
        actual = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=duration",
                "-of",
                "csv=p=0",
                str(media_root / audio["audio_path"]),
            ],
            timeout=15,
            text=True,
        )
        if (
            not actual.strip()
            or abs(round(float(actual) * 1000) - audio["audio_duration_ms"]) > 1
        ):
            raise Error("AUDIO_DURATION_MISMATCH", project)
    brief = load_director_input(
        brief_path, verified_audio=audio or {}, media_root=media_root
    )
    if sha(brief_path.read_bytes()) != sha(
        files[prefix + "director_input.json"] if revision else raw
    ):
        raise Error("HASH_MISMATCH", "director_input.json")
    if audio:
        cues = brief.audio_timeline.cues
        if (
            not cues
            or any(c.is_estimated for c in cues)
            or "".join(c.text for c in cues)
            != "".join(s["text"] for s in sentences.values())
            or any(a.end_frame > b.start_frame for a, b in zip(cues, cues[1:]))
        ):
            raise Error("SUBTITLE_MISMATCH", project)
    else:
        gaps.append("AUDIO_REVIEW_REQUIRED")
    return dict(
        project_id=project,
        profile_id=profile,
        revision=revision,
        input_sha256=input_hash,
        director_input_sha256=sha(brief_path.read_bytes()),
        brief=brief.model_dump(),
        audio_locked=bool(audio),
        upstream_gaps=upstream_gaps,
        gaps=list(dict.fromkeys(gaps)),
        evidence_gaps=brief.evidence_gaps,
        pronunciation_map=data.get("pronunciation_map", {}),
        claims=claims,
        sentences=sentences,
        beats=beats,
    )
