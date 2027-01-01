"""Select a complete high-risk chain for advisory review without issuing a receipt."""
import json
from pathlib import Path

from maker.director.workflow import write


def select(beats, choice):
    if not beats:
        raise ValueError("没有可试镜的动作")
    if choice == "auto":
        from maker.director.motion import pilot_target
        target = pilot_target(beats)
    else:
        target = next((r for r in beats if choice in (r.get("shot_id"),r["act_id"])), None)
        if target is None:
            raise ValueError("找不到试镜的镜头或幕")
    index = beats.index(target)
    start = max(0, index-1)
    source = (target.get("continuity") or {}).get("from_shot")
    if source:
        parent = next((i for i,b in enumerate(beats[:index]) if b.get("shot_id")==source), None)
        if parent is None:
            raise ValueError("试镜缺少更早的来源镜头 " + source)
        start = min(start, parent)
    return {b["act_id"] for b in beats[start:index+2]}


def run(root: Path, choice, critique):
    from .bundler import audit_bundle, load_manifest
    from .independent import review
    from .motion_gate import board, fingerprint
    from .action_review import parse_beats
    from time import monotonic

    start = monotonic()
    root = root.resolve()
    m = load_manifest(root)
    durations = {a.act_id:a.duration_frames for a in m.acts}
    beats = [b.model_dump(exclude_none=True) for b in parse_beats((root/"actions.json").read_bytes(),durations)]
    order = list(durations)
    beats.sort(key=lambda b: (order.index(b["act_id"]), b["frames"][0]))
    selected = select(beats, choice)
    out = root/"_layer1_stills"/"pilot"
    token = fingerprint(root)
    if critique and (out/"pilot.json").is_file():
        old = json.loads((out/"pilot.json").read_text(encoding="utf8"))
        if old.get("input") == token and set(old.get("acts", [])) == selected and "advisory" in old:
            raise ValueError(f"本版同一段已试审，请查看 {out/'pilot.json'}")
    report = audit_bundle(root, stills_out_dir=out, only=selected)
    rows = report["action_review"].get("rows",[])
    board(out, rows)
    result = dict(scope="试镜，不得交付", input=token, acts=list(report["acts"]),
                  board=str(out/"motion_review.html"), technical_ok=report["ok"],
                  risks=[r["risks"] for r in rows], capture_s=round(monotonic()-start,2))
    if not rows or not report["ok"]:
        raise ValueError(report["action_review"].get("warning", "试镜技术检查未通过"))
    if critique:
        result["advisory"] = review(out,rows,m.fps)
    result["elapsed_s"] = round(monotonic()-start,2)
    write(out/("pilot.json" if critique else "capture.json"),result)
    return result
