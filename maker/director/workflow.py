"""File exchange with a human-operated Agent. Publish the storyboard last."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .io import load_director_input
from .core import prepare, compile_plan


def write(path, data):
    content = (
        data
        if isinstance(data, str)
        else json.dumps(data, ensure_ascii=False, indent=2)
    )
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as f:
        f.write(content + "\n")
    Path(f.name).replace(path)


def direct(
    brief,
    response=None,
    output=Path("output"),
    style=None,
    feedback="",
    verification=None,
):
    source = None
    if brief.is_dir() or brief.name in ("director_input.json", "project.json"):
        from maker.integration.intake import consume

        source = consume(brief, verification)
        slug = source["brief"]["project_slug"]
        output = output / ("verified" if source["audio_locked"] else "estimated")
    else:
        slug = load_director_input(brief).project_slug
    root = output / slug / "director"
    history = root / "revisions"
    history.mkdir(parents=True, exist_ok=True)
    current = root / "storyboard.json"
    previous = (
        json.loads(current.read_text(encoding="utf8")) if current.exists() else None
    )
    ledger = root / "review_history.json"
    if ledger.exists():
        pending = {}
        for event in json.loads(ledger.read_text(encoding="utf8")):
            if event["action"] == "return":
                pending[event["target"]] = event["reason"]
            elif event["action"] == "verify":
                pending.pop(event["target"], None)
        if pending:
            feedback += "\n退回待修订 " + json.dumps(pending, ensure_ascii=False)
    request = prepare(brief, style, previous, feedback, source=source)
    if response is None:
        path = root / "request.json"
        write(path, request)
        return path
    package = compile_plan(request, json.loads(response.read_text(encoding="utf8")))
    plan = package["plan"]
    r = package["response"]
    if previous:
        write(history / f"{previous['plan']['revision']:04}.json", previous)
    write(
        root / "narrative.json",
        [
            {
                **{k: v for k, v in s.items() if k != "shots"},
                "decision": r["concepts"][s["sequence_id"]],
            }
            for s in plan["sequences"]
        ],
    )
    write(
        root / "art_direction.md",
        request["handbook"]
        + "\n\n## 本期选择\n"
        + r["art_direction"]
        + "\n"
        + "\n".join(f"- {k} {v}" for k, v in r["deviations"].items()),
    )
    write(current, package)
    return current
