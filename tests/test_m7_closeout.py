"""Synthetic, offline M7 evidence only. No real job or production registry."""

import json
from pathlib import Path, PureWindowsPath, PurePosixPath
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from libs.media_kit import generate_srt
from maker.integration.evidence import check_edit, verify_archive
from maker.integration.intake import consume
from maker.integration.lineage import build
from maker.integration.mapping import seal_mapping, render_index
from maker.integration.protocol import Error, digest, encode, load_package, sha
from maker.integration.registry import ProjectRegistry
from maker.maker1.git_sync import compute_bundle_digest, push_bundle_to_git
from maker.maker2.review_frames import frame_plan
from maker.protocol.render_bundle import RenderManifest

ROOT = Path(__file__).parent / "fixtures/content_protocol/v1"
FIRST = ROOT / "fixture_signal_r1"
BRANCH = ROOT / "script_branch_1"
TIME = "2020-01-01T00:00:00Z"


def read(path):
    return json.loads(path.read_bytes())


def approved(tmp):
    script = tmp / "script"
    shutil.copytree(BRANCH, script)
    m = read(script / "project.json")
    h = sha((script / "script.json").read_bytes())
    decision = encode(
        dict(
            scope="script",
            subject_id="script",
            subject_sha256=h,
            observed_artifact_sha256=h,
            actor="user:fixture",
            decision="approved",
            time_utc=TIME,
            evidence_ref="test-only",
        )
    )
    (script / "approval.json").write_bytes(decision)
    m.update(status="ready", decisions=["approval"])
    m["artifacts"].append(
        dict(
            id="approval",
            kind="decision",
            path="approval.json",
            sha256=sha(decision),
            depends_on=["script"],
        )
    )
    (script / "project.json").write_bytes(encode(m))
    return script


def setup(tmp, version):
    script = approved(tmp)
    graph = build(consume(BRANCH), **read(ROOT / "shots.json"))
    graph["input_sha256"] = sha((script / "project.json").read_bytes())
    job = tmp / "bundle"
    job.mkdir()
    audio = b"fixture audio"
    (job / "master.m4a").write_bytes(audio)
    acts = []
    hashes = []
    for i, s in enumerate(graph["shots"]):
        sid = s["shot_id"]
        html = f"const originFrame={i * 30};\r\n".encode()
        path = f"{sid}.html"
        (job / path).write_bytes(html)
        hashes.append(sha(html))
        acts.append(
            dict(
                act_id=sid,
                html_path=path,
                transition_in="hard_cut",
                transition_sec=0,
                duration_frames=30,
            )
        )
    if version == 2:
        data = b"mock media"
        path = f"media/{sha(data)}.mp4"
        (job / "media").mkdir()
        (job / path).write_bytes(data)
        for a in acts:
            a.update(
                mode="hybrid_overlay",
                video_clips=[
                    dict(
                        media_path=path, duration_frames=30, source_in_ms=0, fit="crop"
                    )
                ],
            )
    man = RenderManifest(
        schema_version=version,
        project_name="fixture",
        job_slug="fixture",
        acts=acts,
        audio=dict(master_audio_path="master.m4a"),
        subtitles=[dict(start_sec=0, end_sec=1, text="fixture")],
    )
    (job / "render_manifest.json").write_bytes(encode(man.model_dump()))
    if version == 1:
        index = dict(
            project_id=graph["project_id"],
            account_id=graph["profile_id"],
            script_revision=2,
            script_project_sha256=graph["input_sha256"],
            job_slug="fixture",
            fps=30,
            total_frames=60,
            audio_sha256=sha(audio),
            dependencies=graph["nodes"],
            shots=graph["shots"],
        )
        for a, s, h in zip(man.acts, index["shots"], hashes, strict=True):
            s.update(
                act_id=a.act_id,
                media_path=a.html_path,
                source_in_ms=0,
                render_sha256=digest(
                    [graph["nodes"]["render:" + a.act_id]["sha256"], h]
                ),
            )
        index["content_digest"] = digest([index, man.model_dump(), hashes])
    else:
        edit = SimpleNamespace(
            acts=[
                SimpleNamespace(cuts=[SimpleNamespace(shot_id=a.act_id)])
                for a in man.acts
            ]
        )
        index = render_index(graph, man, edit, sha(audio))
        index["content_digest"] = digest(
            [
                {k: v for k, v in index.items() if k != "job_slug"},
                man.model_dump(
                    exclude={"job_slug", "project_name", "render_mode", "trace_id"}
                ),
                {
                    p.name: sha(p.read_bytes())
                    for p in job.iterdir()
                    if p.suffix in (".html", ".m4a")
                },
            ]
        )
    (job / "content_map.json").write_bytes(encode(index))
    res = tmp / "results"
    res.mkdir()
    base = dict(
        job_slug="fixture",
        bundle_sha256=compute_bundle_digest(job),
        render_mode="final",
        mp4_size_bytes=100,
        mp4_sha256=sha(b"test"),
    )
    state = dict(
        base,
        status="succeeded",
        qa_ok=True,
        fps=30,
        actual_frames=60,
        git_artifacts=dict(subtitles="test.srt"),
    )
    (res / "rendered_state.json").write_bytes(encode(state))
    qa = dict(
        base,
        ok=True,
        verify_video_output=dict(
            ok=True, probe=dict(actual_frames=60, fps=30.0005, has_audio=True)
        ),
        handoff_qa=dict(floor_and_format=dict(ok=True, nominal_r_frame_rate="30/1")),
    )
    (res / "qa_report.json").write_bytes(encode(qa))
    (res / "test.srt").write_text(generate_srt([c.model_dump() for c in man.subtitles]))
    for scope in ("preview", "final"):
        record = dict(
            scope=scope,
            actor="user:fixture",
            decision="approved",
            watched_with_audio=True,
            shot_ids=["H1", "H2"],
            time_utc=TIME,
            evidence_ref="test-only",
            content_digest=index["content_digest"],
            job_slug="fixture",
            bundle_sha256=base["bundle_sha256"]
            if scope == "final"
            else sha(b"preview"),
            observed_artifact_sha256=base["mp4_sha256"],
        )
        (tmp / scope).write_bytes(encode(record))
    return script, job, res, index, man


@pytest.mark.parametrize("version", [1, 2])
def test_seal_and_replay(version, tmp_path):
    script, job, res, index, man = setup(tmp_path, version)
    reg = ProjectRegistry(tmp_path / "ledger")
    paths = [FIRST, script]
    reg.import_history(paths, index["script_project_sha256"])
    args = (reg, index["project_id"], index["script_project_sha256"], job, res)
    draft = seal_mapping(*args)
    assert load_package(draft["package_dir"])[0].status == "draft"
    with pytest.raises(Error, match="REVIEW_REQUIRED"):
        verify_archive(draft["package_dir"], job)
    kwargs = dict(preview=tmp_path / "preview", final_review=tmp_path / "final")
    ready = seal_mapping(
        reg, index["project_id"], draft["project_json_sha256"], job, res, **kwargs
    )
    assert (
        verify_archive(ready["package_dir"], job)["timeline_digest"]
        == ready["timeline_digest"]
    )
    paths.extend([draft["package_dir"], ready["package_dir"]])
    other = ProjectRegistry(tmp_path / "replay")
    for repeat in (False, True):
        rows = other.import_history(paths, ready["project_json_sha256"])
        assert all(row["replayed"] == repeat for row in rows)
        assert [load_package(r["package_dir"])[1:] for r in rows] == [
            load_package(p)[1:] for p in paths
        ]
    if version == 1:
        (job / "H2.html").write_bytes(b"const originFrame=29;")
        with pytest.raises(Error, match="HTML_CUT"):
            check_edit(index, man, job)
    else:
        next((job / "media").iterdir()).write_bytes(b"wrong")
        with pytest.raises(ValueError, match="SHA-256"):
            check_edit(index, man, job)


@pytest.mark.parametrize(
    "file,patch",
    [
        ("qa_report.json", dict(bundle_sha256="1" * 64)),
        ("qa_report.json", dict(actual_frames=59)),
        ("qa_report.json", dict(fps=24)),
        ("qa_report.json", dict(script_revision=1)),
        ("rendered_state.json", dict(mp4_sha256="2" * 64)),
        ("final", dict(scope="preview")),
        ("final", dict(watched_with_audio=False)),
        ("final", dict(shot_ids=["H2", "H1"])),
        ("final", dict(observed_artifact_sha256="3" * 64)),
        ("test.srt", None),
    ],
)
def test_fail_closed(tmp_path, file, patch):
    script, job, res, index, _ = setup(tmp_path, 1)
    reg = ProjectRegistry(tmp_path / "ledger")
    reg.import_history([FIRST, script], index["script_project_sha256"])
    path = (tmp_path if file == "final" else res) / file
    path.write_bytes(encode({**read(path), **patch}) if patch else b"wrong")
    with pytest.raises(Error):
        seal_mapping(
            reg,
            index["project_id"],
            index["script_project_sha256"],
            job,
            res,
            preview=tmp_path / "preview",
            final_review=tmp_path / "final",
        )
    assert len(reg.rebuild(index["project_id"])) == 2


def test_history_guards(tmp_path):
    script = approved(tmp_path)
    reg = ProjectRegistry(tmp_path / "ledger")
    head = sha((script / "project.json").read_bytes())
    for chain, h in [([script], head), ([FIRST, script], "1" * 64)]:
        with pytest.raises(Error):
            reg.import_history(chain, h)
    assert not list(reg.root.iterdir())
    reg.import_history([FIRST, script], head)
    with pytest.raises(Error, match="HISTORY_CONFLICT"):
        reg.import_history([FIRST, BRANCH], sha((BRANCH / "project.json").read_bytes()))
    m = read(script / "project.json")
    a = m["artifacts"][0]
    (script / a["path"]).write_bytes(b"changed")
    a["sha256"] = sha(b"changed")
    (script / "project.json").write_bytes(encode(m))
    with pytest.raises(Error, match="UPSTREAM_CHANGED"):
        reg.preflight([FIRST, script], sha(encode(m)))


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.usefixtures("transport_only")
def test_first_commit(tmp_path, version):
    _, job, _, index, manifest = setup(tmp_path, version)
    repo = tmp_path / "bus"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args])

    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "fixture")
    git("config", "core.autocrlf", "true")
    (job / "a.js").write_bytes(b"lf\n")
    (job / "Z.js").write_bytes(b"crlf\r\n")
    (repo / "excluded.mp4").write_bytes(b"fixture")
    git("add", "excluded.mp4")
    pushed = push_bundle_to_git(job, repo, push_remote=False)
    path = Path(pushed["repo_job_dir"])
    assert git("show", "HEAD:jobs/fixture/.gitattributes") == b"* -text\n"
    assert b".mp4" not in git("ls-tree", "--name-only", "-r", "HEAD")
    files = [
        f.relative_to(path).as_posix()
        for f in path.rglob("*")
        if f.is_file() and f.name not in (".gitattributes", "job_trigger.json")
    ]
    assert sorted(files, key=PureWindowsPath) != sorted(files, key=PurePosixPath)
    for cls in (PureWindowsPath, PurePosixPath):
        ordered = sorted(map(cls, files), key=lambda f: f.as_posix())
        assert (
            sha(
                b"".join(
                    f.as_posix().encode()
                    + b"\0"
                    + (path / f.as_posix()).read_bytes()
                    + b"\0"
                    for f in ordered
                )
            )
            == pushed["bundle_sha256"]
        )
    shutil.rmtree(path)
    git("checkout", "HEAD", "--", "jobs")
    assert compute_bundle_digest(path) == pushed["bundle_sha256"]
    assert (path / "a.js").read_bytes() == b"lf\n" and (
        path / "Z.js"
    ).read_bytes() == b"crlf\r\n"
    plan = frame_plan(manifest, index["shots"], [1.5], 60)
    assert plan["frames"] == [0, 14, 29, 30, 31, 44, 59]
    assert plan["contact_sheet"]["uncovered_shot_ids"] == ["H1"]


@pytest.mark.usefixtures("transport_only")
def test_worker_return(tmp_path, monkeypatch):
    from maker.maker2 import git_sync, review_frames
    from maker.maker2.config import Maker2Settings

    script, job, results, index, man = setup(tmp_path, 1)
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for k, v in (("user.email", "test@example.invalid"), ("user.name", "fixture")):
        subprocess.run(["git", "-C", str(repo), "config", k, v], check=True)
    pushed = push_bundle_to_git(job, repo, push_remote=False)

    def fake_engine(self, bundle, out, **kwargs):
        mp4 = out / "fake.mp4"
        mp4.write_bytes(b"fake")
        qa = dict(
            job_slug=man.job_slug,
            render_mode="final",
            ok=True,
            contact_sheet_timestamps=[1.5],
            verify_video_output=dict(
                ok=True,
                probe=dict(
                    actual_frames=60, width=1920, height=1080, fps=30, has_audio=True
                ),
            ),
        )
        artifacts = dict(
            qa_report=out / "qa_report.json", subtitles=results / "test.srt"
        )
        for name in ("cover", "contact_sheet"):
            artifacts[name] = out / (name + ".png")
            artifacts[name].write_bytes(b"fixture")
        return SimpleNamespace(
            mp4_path=mp4,
            qa_summary=qa,
            artifacts=artifacts,
            encoder_used="test",
            cache_hits=0,
            total_acts=2,
            elapsed_sec=1,
        )

    def fake_ffmpeg(args, **kwargs):
        assert "select=" in args[args.index("-vf") + 1]
        for i in range(1, 8):
            Path(args[-1] % i).write_bytes(str(i).encode())

    monkeypatch.setattr(git_sync.HardwareRenderEngine, "execute_bundle", fake_engine)
    monkeypatch.setattr(review_frames, "subprocess", SimpleNamespace(run=fake_ffmpeg))
    (state,) = git_sync.process_git_jobs_once(
        repo, sync_remote=False, settings=Maker2Settings(data_dir=tmp_path / "data")
    )
    assert state["status"] == "succeeded", state
    res = repo / "results/fixture"
    qa = read(res / "qa_report.json")
    assert state["mp4_sha256"] == qa["mp4_sha256"] == sha(b"fake")
    assert len(qa["review_frames"]["samples"]) == 7
    assert b".mp4" not in subprocess.check_output(
        ["git", "-C", str(repo), "ls-tree", "-r", "HEAD"]
    )
    reg = ProjectRegistry(tmp_path / "registry")
    reg.import_history([FIRST, script], index["script_project_sha256"])
    args = (
        reg,
        index["project_id"],
        index["script_project_sha256"],
        Path(pushed["repo_job_dir"]),
        res,
    )
    assert seal_mapping(*args)["revision"] == 3
    next(res.glob("frame_*.jpg")).write_bytes(b"bad")
    with pytest.raises(Error, match="HASH_MISMATCH"):
        seal_mapping(*args)


def test_legacy_digest_and_duplicate_keys(tmp_path):
    from maker.integration.evidence import read_evidence

    (tmp_path / "a").mkdir()
    (tmp_path / "a/b").write_bytes(b"one\r\n")
    (tmp_path / "a.txt").write_bytes(b"two\n")
    assert compute_bundle_digest(tmp_path) == sha(b"a/b\0one\r\n\0a.txt\0two\n\0")
    (tmp_path / ".gitattributes").write_bytes(b"* -text\n")
    assert compute_bundle_digest(tmp_path) == sha(b"a.txt\0two\n\0a/b\0one\r\n\0")
    with pytest.raises(Error, match="CONFLICTING_FIELD"):
        read_evidence(b'{"probe":{"fps":30,"fps":24}}')


def test_historical_exception_not_live_submit(tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(FIRST, copy)
    m = read(copy / "project.json")
    m.update(revision=2, parent_sha256=sha((FIRST / "project.json").read_bytes()))
    a = m["artifacts"][0]
    path = copy / a["path"]
    original = path.read_bytes()
    path.write_bytes(original + b"\n")
    a["sha256"] = sha(path.read_bytes())
    (copy / "project.json").write_bytes(encode(m))
    reg = ProjectRegistry(tmp_path / "ledger")
    reg.submit(FIRST)
    with pytest.raises(Error, match="UPSTREAM_CHANGED"):
        reg.submit(copy)
    rows = reg.import_history([FIRST, copy], sha(encode(m)))
    assert [(Path(row["package_dir"]) / a["path"]).read_bytes() for row in rows] == [
        original,
        original + b"\n",
    ]


def test_wrong_scope_and_parent(tmp_path):
    script = approved(tmp_path)
    m = read(script / "project.json")
    decision = script / "approval.json"
    decision.write_bytes(encode(dict(read(decision), scope="final")))
    m["artifacts"][-1]["sha256"] = sha(decision.read_bytes())
    (script / "project.json").write_bytes(encode(m))
    with pytest.raises(Error, match="INVALID_DECISION"):
        ProjectRegistry.preflight([FIRST, script], sha(encode(m)))
    m["parent_sha256"] = "a" * 64
    (script / "project.json").write_bytes(encode(m))
    with pytest.raises(Error, match="INVALID_PARENT"):
        ProjectRegistry.preflight([FIRST, script], sha(encode(m)))
