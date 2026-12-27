"""Maker-side CP exchange. All commands are local, with no paid dispatch."""

import json
from pathlib import Path
import typer
from .intake import consume
from .jobs import Steps
from .lineage import build, compare, retime
from .mapping import seal_mapping
from .registry import ProjectRegistry

app = typer.Typer(help="CP/1.0 local project coordinator")


def emit(data):
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@app.command()
def publish(root: Path, package: Path):
    """Submit an immutable candidate with its original project.json."""
    emit(ProjectRegistry(root).submit(package))


@app.command()
def rebuild(root: Path, project: str):
    emit(ProjectRegistry(root).rebuild(project))


@app.command()
def inspect(package: Path, verification: Path | None = None):
    emit(consume(package, verification))


@app.command()
def impact(
    package: Path,
    shots: Path,
    previous: Path | None = None,
    decisions: Path | None = None,
    verification: Path | None = None,
):
    source = consume(package, verification)
    plan = json.loads(shots.read_bytes())
    if previous and source["audio_locked"]:
        earlier = json.loads(previous.read_bytes())
        if (
            earlier.get("audio_timeline")
            and earlier["audio_timeline"] != source["brief"]["audio_timeline"]
        ):
            old = {
                "brief": {
                    "audio_timeline": earlier["audio_timeline"],
                    "fps": earlier["graph"]["fps"],
                }
            }
            plan["shots"] = retime(old, source, plan["shots"])
    graph = build(source, **plan)
    result = dict(graph=graph, audio_timeline=source["brief"]["audio_timeline"])
    if previous:
        result["impact"] = compare(
            json.loads(previous.read_bytes())["graph"],
            graph,
            json.loads(decisions.read_bytes()) if decisions else [],
        )
    emit(result)


@app.command()
def mapping(
    root: Path,
    project: str,
    parent: str,
    job: Path,
    results: Path,
    media: Path | None = None,
    preview: Path | None = None,
    final_review: Path | None = None,
    board: Path | None = None,
):
    emit(
        seal_mapping(
            ProjectRegistry(root),
            project,
            parent,
            job,
            results,
            media=media,
            preview=preview,
            final_review=final_review,
            board=board,
        )
    )


@app.command()
def status(root: Path, project: str):
    emit(Steps(ProjectRegistry(root), project).status())


@app.command()
def resume(root: Path, project: str, request: Path):
    """Claim one new or reconciled step. Never calls providers."""
    emit(
        Steps(ProjectRegistry(root), project).claim(**json.loads(request.read_bytes()))
    )


@app.command()
def settle(root: Path, project: str, result: Path):
    emit(
        Steps(ProjectRegistry(root), project).finish(**json.loads(result.read_bytes()))
    )


@app.command("bind-release")
def bind_release_cmd(
    package: Path,
    registration: Path,
    publication: Path,
    mapping_receipt: Path,
    feedback: Path | None = None,
):
    """Check the explicit Reviewer registration and optionally its feedback CP package."""
    from .x4 import bind_release, consumer_input
    from .protocol import Error

    try:
        inputs = (
            package,
            json.loads(registration.read_bytes()),
            json.loads(publication.read_bytes()),
            json.loads(mapping_receipt.read_bytes()),
        )
        emit(consumer_input(*inputs, feedback) if feedback else bind_release(*inputs))
    except Error as exc:
        emit(exc.details)
        raise typer.Exit(1) from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("plan-feedback")
def plan_feedback_cmd(package: Path, index: Path):
    """Check the last candidate against prior Reviewer events and current GET."""
    from .x4 import plan_feedback
    from .protocol import Error

    try:
        events = json.loads(index.read_bytes())
        if not isinstance(events, list):
            raise Error("INVALID_HISTORY", "index")
        events = [_event(index, entry) for entry in events]
        emit(plan_feedback(package, events))
    except Error as exc:
        emit(exc.details)
        raise typer.Exit(1) from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise typer.BadParameter(str(exc)) from exc


def _event(index, entry):
    from .protocol import Error

    if not isinstance(entry, dict):
        raise Error("INVALID_HISTORY", "event")
    result = {}
    for key in (
        "registration",
        "publication",
        "mapping_receipt",
        "current_publication",
        "feedback",
    ):
        if key in entry:
            path = index.parent / entry[key]
            result[key] = path if key == "feedback" else json.loads(path.read_bytes())
    return result


def _report(operation):
    from .protocol import Error
    import sqlite3

    try:
        emit(operation())
    except Error as exc:
        emit(exc.details)
        raise typer.Exit(1) from exc
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("prepare-feedback")
def prepare_feedback(root: Path, package: Path, event: Path, retry: bool = False):
    """Reserve one approved delivery or withdrawal. Retry only a lost handoff."""
    from .delivery import prepare

    _report(
        lambda: prepare(
            root, package, _event(event, json.loads(event.read_bytes())), retry
        )
    )


@app.command("ack-feedback")
def ack_feedback(root: Path, project: str, receipt: Path):
    """Verify and record the consumer's original response."""
    from .delivery import acknowledge

    _report(lambda: acknowledge(root, project, json.loads(receipt.read_bytes())))


@app.command("feedback-status")
def feedback_status(root: Path, project: str):
    """List pending and recorded deliveries. No network access."""
    from .delivery import status

    _report(lambda: status(root, project))


@app.command("verify-history")
def verify_history(
    packages: list[Path],
    head: str = typer.Option(...),
    timeline_digest: str | None = None,
    job: Path | None = None,
    media: Path | None = None,
    board: Path | None = None,
    replay: bool = False,
):
    """Read original snapshots in order. Optional replay uses a disposable registry."""
    from tempfile import TemporaryDirectory
    from .evidence import verify_archive, require

    rows = ProjectRegistry.preflight(packages, head)
    result = dict(history=rows)
    if timeline_digest or job:
        result["final"] = verify_archive(packages[-1], job, media, board)
        if timeline_digest:
            require(
                result["final"]["timeline_digest"] == timeline_digest,
                "timeline_digest",
                "HASH_MISMATCH",
            )
    if replay:
        with TemporaryDirectory() as tmp:
            registry = ProjectRegistry(tmp)
            registry.import_history(packages, head)
            repeated = registry.import_history(packages, head)
            require(all(r["replayed"] for r in repeated), "replay")
            from .protocol import load_package

            for src, row in zip(packages, repeated, strict=True):
                require(
                    load_package(src)[1:] == load_package(row["package_dir"])[1:],
                    "archive bytes",
                )
            result["replayed"] = len(repeated)
    emit(result)
