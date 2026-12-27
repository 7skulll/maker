"""Regenerate Maker-owned schemas and two isolated local lineage examples."""

from pathlib import Path
import json
from maker.integration.protocol import Decision, Manifest, load_package, sha, digest
from maker.integration.intake import consume
from maker.integration.lineage import build

ROOT = Path(__file__).resolve().parents[1] / "tests/fixtures/content_protocol/v1"


def dump(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def generate():
    for name, model in (("project", Manifest), ("decision", Decision)):
        (ROOT / (name + ".schema.json")).write_bytes(dump(model.model_json_schema()))
    for num, name in enumerate(
        ("fixture_signal_r1", "fixture_signal_r2_c2_updated"), 1
    ):
        parent, raw, files = load_package(ROOT / name)
        research = [a for a in parent.artifacts if a.kind == "research"][-1]
        claims = json.loads(files[research.path])["claims"]
        sentences = [
            dict(
                sentence_id=f"S{i}",
                text=c["statement"],
                kind="fact",
                claim_refs=[dict(claim_id=c["claim_id"], version=c["version"])],
            )
            for i, c in enumerate(claims, 1)
        ]
        text = "".join(s["text"] for s in sentences)
        beats = [dict(beat_id=f"B{i}", sentence_ids=[f"S{i}"]) for i in (1, 2)]
        folder = ROOT / f"script_branch_{num}"
        folder.mkdir(exist_ok=True)
        artifacts = parent.model_dump()["artifacts"]
        for kind, path, data, deps in [
            (
                "script",
                "script.json",
                dict(sentences=sentences, full_text=text, tts_text=text),
                [research.id],
            ),
            ("beats", "beats.json", dict(beats=beats), ["script"]),
            (
                "script_markdown",
                "script_full.md",
                f"<!-- SPOKEN_BODY_START -->\n{text}\n<!-- SPOKEN_BODY_END -->\n".encode(),
                ["script"],
            ),
            (
                "director_input",
                "director_input.json",
                dict(
                    project_slug=parent.project_id,
                    title="测试读数",
                    brief="虚构测试",
                    script=text,
                    estimated_duration_ms=2000,
                ),
                ["script", "beats"],
            ),
        ]:
            files[path] = data if isinstance(data, bytes) else dump(data)
            artifacts.append(
                dict(
                    id=kind,
                    kind=kind,
                    path=path,
                    depends_on=deps,
                    sha256=sha(files[path]),
                )
            )
        for path, body in files.items():
            (folder / path).write_bytes(body)
        (folder / "project.json").write_bytes(
            dump(
                dict(
                    parent.model_dump(),
                    revision=num + 1,
                    parent_sha256=sha(raw),
                    stage="script",
                    status="draft",
                    artifacts=artifacts,
                )
            )
        )
        load_package(folder)
    (ROOT / "shots.json").write_bytes(
        dump(
            dict(
                shots=[
                    dict(shot_id=f"H{i}", beat_ids=[f"B{i}"], duration_frames=30)
                    for i in (1, 2)
                ]
            )
        )
    )
    graph = build(
        consume(ROOT / "script_branch_1"),
        **json.loads((ROOT / "shots.json").read_bytes()),
    )
    example = dict(
        fixture_only=True,
        project_id=graph["project_id"],
        account_id=graph["profile_id"],
        script_revision=graph["revision"],
        script_project_sha256=graph["input_sha256"],
        final_revision=3,
        fps=graph["fps"],
        total_frames=graph["total_frames"],
        shots=graph["shots"],
    )
    example["timeline_digest"] = digest(example)
    (ROOT / "timeline_fixture.json").write_bytes(dump(example))
    (ROOT / "SHA256SUMS").write_text(
        "".join(
            f"{sha(p.read_bytes())}  {p.relative_to(ROOT)}\n"
            for p in sorted(ROOT.rglob("*"))
            if p.is_file() and p.name not in ("SHA256SUMS", "README.md", ".DS_Store")
        )
    )


if __name__ == "__main__":
    generate()
