"""Offline tests, including real processes. No provider, render, approval or publication."""

from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import shutil
import pytest

from maker.director.workflow import direct
from maker.integration.intake import consume
from maker.integration.jobs import Steps
from maker.integration.lineage import build, compare, retime
from maker.integration.mapping import seal_mapping, overlap
from maker.integration.protocol import Error, load_package, sha, encode, validate
from maker.integration.registry import ProjectRegistry
from maker.maker1.git_sync import compute_bundle_digest

ROOT = Path(__file__).parent / "fixtures/content_protocol/v1"
R1 = ROOT / "fixture_signal_r1"
D5 = ROOT / "d5_export"
P = "fixture_signal"


def read(path):
    return json.loads(path.read_bytes())


def race(root, candidate):
    try:
        return ProjectRegistry(root).submit(ROOT / candidate)["revision"]
    except Error as exc:
        assert exc.details["changed"]
        return exc.code


def claim(root, h):
    return Steps(ProjectRegistry(root), P).claim(
        h, "tts:S1", "text", {"voice": "A"}, "1", external=True
    )


def test_race_and_rebuild(tmp_path):
    reg = ProjectRegistry(tmp_path)
    reg.submit(R1)
    with ProcessPoolExecutor(2) as pool:
        futures = [
            pool.submit(race, tmp_path, c)
            for c in ("d5_export", "fixture_signal_r2_c2_updated")
        ]
        assert {f.result() for f in futures} == {2, "STALE_PARENT"}
    index = tmp_path / P / "index.sqlite"
    index.write_bytes(b"broken")
    assert len(reg.rebuild(P)) == 2
    index.unlink()
    assert reg.submit(R1)["replayed"] and index.exists()


def test_crash_after_rename(tmp_path, monkeypatch):
    reg = ProjectRegistry(tmp_path)

    def crash(*args):
        raise OSError("interrupted")

    with monkeypatch.context() as ctx:
        ctx.setattr(reg, "_index", crash)
        with pytest.raises(OSError):
            reg.submit(R1)
    assert reg.submit(R1)["replayed"]
    assert reg.submit(D5)["revision"] == 2
    assert reg.submit(D5)["replayed"]
    assert len(reg.rebuild(P)) == 2


def test_cost_and_recovery(tmp_path):
    reg = ProjectRegistry(tmp_path)
    h = reg.submit(R1)["project_json_sha256"]
    with ProcessPoolExecutor(2) as pool:
        attempts = [pool.submit(claim, tmp_path, h) for _ in range(2)]
        a, b = sorted([f.result() for f in attempts], key=lambda x: x["claimed"])
    assert not a["claimed"] and b["claimed"]
    steps = Steps(reg, P)
    key = b["request_key"]
    steps.finish(key, b["token"], "unknown")
    assert claim(tmp_path, h)["state"] == "unknown"
    with pytest.raises(Error, match="RECONCILE_FIRST"):
        steps.finish(key, b["token"], "retryable", cost_micros=0)
    steps.finish(
        key,
        b["token"],
        "retryable",
        cost_micros=20,
        evidence="provider refund statement",
    )
    c = claim(tmp_path, h)
    steps.finish(
        key,
        c["token"],
        "succeeded",
        output="voice.wav",
        cost_micros=100,
        evidence="receipt",
    )
    with pytest.raises(Error, match="STALE_ATTEMPT"):
        steps.finish(
            key,
            c["token"],
            "succeeded",
            output="voice.wav",
            cost_micros=100,
            evidence="receipt",
        )
    h2 = reg.submit(D5)["project_json_sha256"]
    assert claim(tmp_path, h2)["output"] == "voice.wav"
    assert steps.status()["settled_usd_micros"] == 120


@pytest.mark.parametrize(
    "name,code",
    [
        ("corrupted", "HASH_MISMATCH"),
        ("unknown_major", "UNKNOWN_VERSION"),
        ("placeholder_zero", "HASH_MISMATCH"),
        ("missing_decision", "MISSING_DECISION"),
    ],
)
def test_negative(name, code):
    with pytest.raises(Error, match=code):
        load_package(ROOT / ("fixture_signal_" + name))


def test_integrity(tmp_path):
    m, raw, files = load_package(R1)
    for bad in ("../a", "/tmp/a", "C:/a", "x\\y", "CON", "a/../b"):
        data = m.model_dump()
        data["artifacts"][0]["path"] = bad
        with pytest.raises(Error, match="UNSAFE_PATH"):
            validate(encode(data), files)
    data = m.model_dump()
    data["artifacts"][1]["path"] = "Research.json"
    with pytest.raises(Error, match="DUPLICATE"):
        validate(encode(data), files)
    for dep, code in (("missing", "DANGLING"), ("draft_payload_video_1", "CYCLE")):
        data = m.model_dump()
        data["artifacts"][0]["depends_on"] = [dep]
        with pytest.raises(Error, match=code):
            validate(encode(data), files)
    (tmp_path / "project.json").write_bytes(raw)
    with pytest.raises(Error, match="MISSING_ARTIFACT"):
        load_package(tmp_path)
    (tmp_path / "research.json").symlink_to(R1 / "research.json")
    with pytest.raises(Error, match="UNSAFE_PATH"):
        load_package(tmp_path)


def test_d5_and_standalone(tmp_path):
    src = consume(D5)
    assert src == consume(D5 / "director_input.json")
    assert src["sentences"]["S3"]["claim_refs"][0]["claim_id"] == "C2"
    assert src["beats"]["B3"]["payoff_for"] == ["B1"]
    assert not src["audio_locked"] and "NOT_READY" in src["gaps"]
    path = direct(D5, output=tmp_path)
    assert (
        "estimated" in path.parts
        and read(path)["brief"]["content"]["claims"] == src["claims"]
    )
    data = read(D5 / "director_input.json")
    data.update(audio_duration_ms=1000, timing_mode="audio_locked")
    brief = tmp_path / "director_input.json"
    brief.write_bytes(encode(data))
    assert consume(brief)["brief"]["audio_timeline"] is None


def test_text_conflict(tmp_path):
    shutil.copytree(D5, tmp_path / "pkg")
    p = tmp_path / "pkg"
    m = read(p / "project.json")
    (p / "script_full.md").write_bytes(b"wrong")
    next(a for a in m["artifacts"] if a["path"] == "script_full.md")["sha256"] = sha(
        b"wrong"
    )
    (p / "project.json").write_bytes(encode(m))
    with pytest.raises(Error, match="TEXT_CONFLICT"):
        consume(p)


def test_local_and_cross_dependencies():
    src = consume(ROOT / "script_branch_1")
    shots = read(ROOT / "shots.json")["shots"]
    old = build(src, shots)
    decisions = [
        dict(
            node=k,
            subject_sha256=old["nodes"][k]["sha256"],
            actor="user:test",
            evidence_ref="fixture",
            observed_artifact_sha256="a" * 64,
        )
        for k in ["sentence:S1", "shot:H1", "sentence:S2", "shot:H2"]
    ]
    new = build(consume(ROOT / "script_branch_2"), shots)
    diff = compare(old, new, decisions)
    assert diff["preserved"] == decisions[:2] and diff["pending"] == decisions[2:]
    assert "render:H2" in diff["invalidated"] and "render:H1" not in diff["invalidated"]
    assert not compare(old, old)["invalidated"]
    src["beats"]["B1"]["payoff_for"] = ["B2"]
    old = build(src, shots)
    src["claims"]["C2"] = "source replaced"
    assert "shot:H1" in compare(old, build(src, shots))["invalidated"]
    old = build(src, shots)
    src["beats"]["B2"]["visual_goal"] = "new"
    assert compare(old, build(src, shots))["invalidated"] == [
        "output:full",
        "render:H2",
        "shot:H2",
        "visual:B2",
    ]
    assert compare(build(src, shots), build(src, shots, mix="other"))[
        "invalidated"
    ] == ["master:audio", "output:full"]


def test_pronunciation_and_timing():
    src = consume(ROOT / "script_branch_1")
    shots = read(ROOT / "shots.json")["shots"]
    shots[1]["locked"] = True
    a = build(src, shots)
    src["pronunciation_map"] = {"第二次": "dì èr cì"}
    diff = compare(a, build(src, shots))
    assert "voice:S2" in diff["invalidated"] and "voice:S1" not in diff["invalidated"]
    assert diff["recheck_joins"] == [("voice:S1", "voice:S2")]

    def audio(n):
        return dict(
            total_frames=n + 30,
            cues=[
                dict(cue_id="s1", start_frame=0, end_frame=n),
                dict(cue_id="s2", start_frame=n, end_frame=n + 30),
            ],
        )

    src["brief"]["audio_timeline"] = audio(30)
    new = deepcopy(src)
    new["brief"]["audio_timeline"] = audio(45)
    target = retime(src, new, shots)
    diff = compare(build(src, shots), build(new, target))
    assert (
        diff["timeline"][1]["start_frame"] == 45
        and diff["timeline"][1]["end_frame"] == 75
    )
    assert diff["lock_conflicts"] == ["time:H2"] and shots[0]["duration_frames"] == 30


def test_m7_fixture(tmp_path):
    reg = ProjectRegistry(tmp_path / "registry")
    reg.submit(R1)
    branch = ROOT / "script_branch_1"
    h = reg.submit(branch)["project_json_sha256"]
    graph = build(consume(branch), **read(ROOT / "shots.json"))
    job = tmp_path / "job"
    job.mkdir()

    def save(name, **data):
        (job / name).write_bytes(encode(dict(job_slug="test", **data)))

    clips = []
    for row in graph["shots"]:
        row.update(
            act_id="a", media_path="media/" + ("a" * 64) + ".mp4", source_in_ms=0
        )
        clips.append(
            dict(media_path=row["media_path"], source_in_ms=0, duration_frames=30)
        )
    save(
        "content_map.json",
        project_id=P,
        account_id="knowledge_video",
        script_revision=2,
        script_project_sha256=h,
        fps=30,
        total_frames=60,
        shots=graph["shots"],
    )
    save(
        "render_manifest.json",
        render_mode="final",
        fps=30,
        acts=[dict(act_id="a", video_clips=clips)],
    )
    results = tmp_path / "results"
    results.mkdir()
    state = dict(
        job_slug="test",
        status="succeeded",
        bundle_sha256=compute_bundle_digest(job),
        qa_ok=True,
    )
    (results / "rendered_state.json").write_bytes(encode(state))
    qa = dict(job_slug="test", ok=True, render_mode="final", fps=30, actual_frames=60)
    (results / "qa_report.json").write_bytes(encode(qa))
    receipt = seal_mapping(reg, P, h, job, results)
    assert seal_mapping(reg, P, h, job, results)["replayed"]
    mapping = read(Path(receipt["package_dir"]) / receipt["mapping_path"])
    assert mapping["final_revision"] == 3 and "published_revision" not in mapping
    rows = overlap(mapping, 500, 1500)
    assert [r["interval_coverage_ratio"] for r in rows] == [0.5, 0.5]
    assert rows[1]["claim_refs"][0]["claim_id"] == "C2"
    (results / "qa_report.json").write_bytes(encode(dict(qa, render_mode="preview")))
    with pytest.raises(Error, match="FINAL_MISMATCH"):
        seal_mapping(reg, P, h, job, results)


def test_audio_needs_external_review_and_bound_decision(tmp_path):
    import wave

    folder = tmp_path / "source"
    shutil.copytree(ROOT / "script_branch_1", folder)
    m = read(folder / "project.json")
    script = read(folder / "script.json")
    h = sha((folder / "script.json").read_bytes())
    decision = dict(
        scope="script",
        subject_id="script",
        subject_sha256=h,
        actor="user:test",
        decision="approved",
        observed_artifact_sha256=h,
        time_utc="2026-01-01T00:00:00Z",
        evidence_ref="synthetic-fixture",
    )
    (folder / "decision.json").write_bytes(encode(decision))
    m["status"] = "ready"
    m["decisions"] = ["test"]
    m["artifacts"].append(
        dict(
            id="test",
            kind="decision",
            path="decision.json",
            sha256=sha(encode(decision)),
            depends_on=["script"],
        )
    )
    (folder / "project.json").write_bytes(encode(m))
    assert not consume(folder)["audio_locked"]
    with wave.open(str(tmp_path / "test.wav"), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "NONE"))
        w.writeframes(bytes(32000))
    subs = encode([dict(start_ms=0, end_ms=2000, text=script["full_text"])])
    (tmp_path / "subs.json").write_bytes(subs)
    verification = dict(
        input_sha256=sha(encode(m)),
        decision_sha256=sha(encode(decision)),
        listened=True,
        subtitles_checked=True,
        evidence_ref="synthetic-fixture",
        audio=dict(
            audio_duration_ms=2000,
            audio_path="test.wav",
            audio_sha256=sha((tmp_path / "test.wav").read_bytes()),
            subtitle_path="subs.json",
            subtitle_sha256=sha(subs),
        ),
    )
    v = tmp_path / "review.json"
    v.write_bytes(encode(verification))
    assert consume(folder, v)["audio_locked"]
    assert "verified" in direct(folder, output=tmp_path, verification=v).parts
    (tmp_path / "subs.json").write_bytes(b"changed")
    with pytest.raises(Error, match="HASH_MISMATCH"):
        consume(folder, v)
    bad = encode(dict(decision, actor="agent"))
    (folder / "decision.json").write_bytes(bad)
    m["artifacts"][-1]["sha256"] = sha(bad)
    (folder / "project.json").write_bytes(encode(m))
    with pytest.raises(Error, match="INVALID_DECISION"):
        consume(folder)


def test_minimax_checkpoint(tmp_path):
    from maker.integration.jobs import synthesize_once

    class Stub:
        api_key = "test"
        model = "speech-2.8-hd"
        calls = 0

        def synthesize(self, text, dest, **kwargs):
            self.calls += 1
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(b"test")
            return {"cache_hit": False}

    client = Stub()
    reg = ProjectRegistry(tmp_path)
    h = reg.submit(R1)["project_json_sha256"]
    steps = Steps(reg, P)

    def run():
        return synthesize_once(
            steps,
            h,
            client,
            segment_id="S1",
            text="fixture",
            pronunciation={},
            context="",
            voice_id="a",
            speed=1.0,
            authorization="fixture",
        )

    first = run()
    assert run()["state"] == "unknown"
    steps.finish(
        first["request_key"],
        first["token"],
        "succeeded",
        cost_micros=500,
        evidence="fixture receipt",
    )
    assert run()["output"] == first["output"] and client.calls == 1


def test_cp_storyboard(tmp_path):
    from maker.director.core import prepare, compile_plan
    from maker.director.review import review
    from maker.director.workflow import write

    base = ROOT.parents[1] / "director" / "old_letter"
    req = prepare(base / "brief.json")
    src = consume(D5)
    req["brief"]["content"] = {k: v for k, v in src.items() if k != "brief"}
    response = read(base / "creative.json")
    response["request_id"] = req["request_id"]
    response["content_links"] = {
        shot["shot_id"]: dict(beat_ids=[bid])
        for bid, seq in zip(src["beats"], response["sequences"], strict=True)
        for shot in seq["shots"]
    }
    pkg = compile_plan(req, response)
    assert pkg["lineage"]["shots"][1]["claim_refs"][0]["claim_id"] == "C2"
    write(tmp_path / "storyboard.json", pkg)
    assert "contract" not in review(tmp_path)["errors"]
    pkg["lineage"]["shots"][1]["claim_refs"] = []
    write(tmp_path / "storyboard.json", pkg)
    assert "contract" in review(tmp_path)["errors"]


def test_preview_record_bound_to_content():
    from maker.integration.mapping import require_preview

    index = dict(job_slug="test", content_digest="a" * 64, shots=[{"shot_id": "H1"}])
    record = dict(
        bundle_sha256="1" * 64,
        observed_artifact_sha256="2" * 64,
        scope="preview",
        decision="approved",
        actor="user:test",
        evidence_ref="fixture",
        time_utc="2026-01-01T00:00:00Z",
        watched_with_audio=True,
        content_digest=index["content_digest"],
        shot_ids=["H1"],
    )
    require_preview(index, record)
    for invalid in (
        {},
        {"watched_with_audio": False},
        {"content_digest": "3" * 64},
        {"shot_ids": []},
    ):
        with pytest.raises(Error):
            require_preview(index, dict(record, **invalid) if invalid else invalid)


def test_fixture_checksums():
    for line in (ROOT / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ")
        assert sha((ROOT / name).read_bytes()) == expected


def test_question_payoff_resolution():
    from maker.integration.intake import _beat_graph

    opening = {"question_id": "Q1", "opened_in_beat": "B1", "resolved_in_beat": "B5"}
    beats = [
        {"beat_id": "B1", "question_id": "Q1"},
        {"beat_id": "B5", "payoff_for": ["Q1"]},
    ]
    data = {"opening_questions": [opening], "beats": beats}
    assert _beat_graph(data)["B5"]["payoff_for"] == ["B1"]
    assert beats[-1]["payoff_for"] == ["Q1"]
    opening["opened_in_beat"] = "B5"
    with pytest.raises(Error, match="AMBIGUOUS_QUESTION"):
        _beat_graph(data)
    opening["opened_in_beat"] = "B1"
    beats[-1]["payoff_for"] = ["unknown"]
    with pytest.raises(Error, match="PAYOFF_MISMATCH"):
        _beat_graph(data)
    del opening["resolved_in_beat"]
    with pytest.raises(Error, match="DANGLING_REFERENCE"):
        _beat_graph(data)


def test_recon_active_evidence():
    from maker.integration.intake import _source_refs

    h = sha(b"source")
    claim = dict(claim_id="C", version=1, state="verified")
    src = dict(source_id="A", content_sha256=h, state="active", is_test_fixture=False)
    edge = dict(
        claim_id="C",
        claim_version=1,
        source_id="A",
        source_content_sha256=h,
        status="active",
        relation="supports",
        locator="p1",
        reviewed_at="2026-12-27T06:25:00Z",
        review_basis="direct inspection",
    )
    ref = dict(claim_id="C", version=1, source_content_sha256=h)
    research = dict(claims=[claim], sources=[src], links=[edge])

    def gaps():
        result = []
        _source_refs(research, {"S": {"claim_refs": [ref]}}, result)
        return result

    assert not gaps()
    for record, key, bad in [
        (claim, "state", "disputed"),
        (src, "state", "retracted"),
        (src, "is_test_fixture", True),
        (edge, "status", "invalid"),
        (edge, "reviewed_at", "missing"),
        (edge, "review_basis", ""),
        (edge, "claim_version", 2),
        (edge, "source_content_sha256", "a" * 64),
        (ref, "source_content_sha256", "b" * 64),
    ]:
        original = record[key]
        record[key] = bad
        assert gaps() == ["RECHECK_CLAIM:C"]
        record[key] = original
    research["links"].append(dict(edge, relation="contradicts"))
    assert gaps() == ["RECHECK_CLAIM:C"]
