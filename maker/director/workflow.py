"""File exchange with a human-operated Agent. Publish the storyboard last."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .motion import motion_sheet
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


def record_time(root, step, **details):
    """Wall time across CLI sessions, including idle time. Never used for acceptance."""
    import time
    path = root / "production_time.jsonl"
    now = time.time()
    try:
        with path.open(encoding="utf8") as f:
            start = float(json.loads(f.readline())["unix"])
    except (OSError, ValueError, TypeError, KeyError):
        start = now
    elapsed = round(now - start, 2)
    entry = dict(unix=now, elapsed_s=elapsed, step=step, **details)
    with path.open("a", encoding="utf8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return elapsed


def direct(
    brief,
    response=None,
    output=Path("output"),
    style=None,
    feedback="",
    verification=None,
    *, require_motion=False,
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
        from shutil import copyfile
        (root / "benchmarks").mkdir(exist_ok=True)
        for card in request["benchmarks"].values():
            if "strip" in card:
                copyfile(Path(__file__).parent / card["strip"], root / card["strip"])
        path = root / "request.json"
        write(path, request)
        record_time(root, "request")
        return path
    package = compile_plan(request, json.loads(response.read_text(encoding="utf8")))
    sheet = motion_sheet(package)
    if require_motion and sheet["timing"] == "audio_locked":
        from .motion import check_sheet
        check_sheet(sheet)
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
    write(root / "motion_plan.json", sheet)
    from .motion import pilot_target
    target = pilot_target(sheet["samples"])
    write(root / "pilot_plan.json", dict(
        source=sheet["source"], target=target, fps=sheet["fps"],
        command='maker1 pilot "$B" --shot auto --critique' if target else None,
        next_step="先核对来源、动作和结果，连续段成立后再铺全片。试镜不签发验收凭据。"
                  if target else "先补齐动作安排再选风险段。"))
    if sheet["timing"] == "audio_locked":
        timeline = package["plan"]["audio_timeline"]
        jobs = {}
        shot_specs = {}
        for sequence in package["plan"]["sequences"]:
            for h in sequence["shots"]:
                k = h["shot_id"]
                shot_specs[k] = dict(script=k+".js", contact=[.5,.5,.42])
                jobs[k] = dict(sequence=sequence["sequence_id"], script=k+".js",
                    start=h["start_frame"], end=h["end_frame"], subject=h["subject"],
                    handoff=package["response"]["staging"][k]["transition"],
                    actions=[row for row in sheet["samples"] if row["shot_id"] == k])
        write(root/"shot_work.json", dict(source=sheet["source"], jobs=jobs))
        if target:
            key = target["shot_id"]
            source = (target.get("continuity") or {}).get("from_shot")
            ordered = list(jobs)
            i = ordered.index(key)
            first = min(i-1, ordered.index(source)) if source in jobs else i-1
            chain = ordered[max(0,first):i+2]
            write(root/"audition_plan.json", dict(
                source=sheet["source"], fps=sheet["fps"], target=key,
                chain={k: jobs[k] for k in chain},
                shared="沿用音轨、时段、原件和参照物。各自只编辑分配的镜头脚本。",
                tasks=[
                    dict(role="动作", script=key+".js", brief="固定机位先演清接触、作用与结果"),
                    dict(role="另一构思", script=key+"_alt.js", brief="保留证据与接镜，换一个可见的动作机制"),
                    dict(role="摄影", brief="对照两个机位，检查遮挡、运动轴、字幕和接镜位置"),
                    dict(role="整合", brief="核对共享资产和锁音时段，按试镜图选用，完整复验")],
                variants={"alt":{key:{"script":key+"_alt.js"}}},
                command=f'maker1 audition "$D" "$N/film.json" --shot {key} --variants main,alt'))
        write(root/"film.example.json",dict(slug=slug,title=package["brief"]["title"],
            width=1080,height=1920,common="ink.js",audio=timeline["audio_path"],
            subtitles=[dict(start_sec=c["start_ms"]/1000,end_sec=c["end_ms"]/1000,
                            text=c["text"]) for c in timeline["cues"]],
            shots=shot_specs,images={},variants={}))
    write(current, package)
    record_time(root, "storyboard", revision=sheet["revision"])
    return current
