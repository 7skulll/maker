"""Sparse evidence for reviewing authored action beats, independent of technical QA."""
import json
from io import BytesIO

from pydantic import BaseModel, Field, StrictInt, StringConstraints
from typing import Annotated

from maker.director.continuity import Continuity
from maker.protocol.media import contained
from maker.renderers.three_runtime import merge_three_props

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Action(BaseModel):
    act_id: Text
    frames: tuple[StrictInt, StrictInt, StrictInt]
    before: Text
    action: Text
    consequence: Text
    shot_id: Text | None = None
    beat_id: Text | None = None
    focus: Text | None = None
    camera: Text | None = None
    sound: Text | None = None
    continuity: Continuity | None = None
    cut_frame: StrictInt | None = None
    benchmark: Text | None = None
    mechanism: Text | None = None
    hold_reason: Text | None = None
    presenter: Text | None = None
    handoff: Text | None = None
    global_frames: tuple[StrictInt, StrictInt, StrictInt] | None = None


class Review(BaseModel):
    beats: list[Action] = Field(min_length=1)


def parse_beats(raw, durations):
    beats = Review.model_validate_json(raw).beats
    for beat in beats:
        a, b, c = beat.frames
        if not 0 <= a < b < c < durations.get(beat.act_id, 0):
            raise ValueError(f"Invalid local action frames for {beat.act_id}: {beat.frames}")
    return beats


def action_review(root, manifest, out, three_ids, cached=None, only=None):
    path = root / "actions.json"
    if not path.is_file():
        return {"status": "missing", "warning": "缺少 actions.json，未抽查动作前后。技术通过不代表叙事通过。"}
    try:
        acts = {a.act_id: a for a in manifest.acts}
        raw = contained(root, path.name).read_bytes()
        beats = parse_beats(raw, {k: a.duration_frames for k, a in acts.items()})
        order = {key: i for i, key in enumerate(acts)}
        beats.sort(key=lambda b: (order[b.act_id], b.frames[0]))
        for b in beats:
            if b.continuity and (b.cut_frame is None or not 0 <= b.cut_frame <= b.frames[0]
                                 or (not b.cut_frame and not order[b.act_id])):
                raise ValueError(f"{b.shot_id} 需有效幕内切入帧 cut_frame")
        if only is not None:
            beats = [b for b in beats if b.act_id in only]
        result = capture(root, manifest, out, acts, beats, three_ids, cached or {})
        result["unplanned"] = json.loads(raw).get("unplanned", [])
        questions = [
            b.act_id for b in beats
            if b.action.endswith(("吗", "呢", "?", "？"))
            or b.action.startswith(("谁", "为什么", "如何", "能否", "是否"))
            or any(word in b.action for word in ("谁去", "什么", "几步", "算在哪"))
        ]
        if questions:
            result["warning"] = (
                f"{', '.join(questions)} 的动作描述疑似提问。请逐条对照三帧，"
                "写明主体做了什么、接触或转向发生在哪一帧、最后改变了什么。"
            )
        return result
    except Exception as exc:
        return {"status": "incomplete", "warning": str(exc)}


def capture(root, manifest, out, acts, beats, three_ids, cached):
    from libs.motion_kit.html_render import _install_sandbox_route, _seek_frame
    from PIL import Image
    from playwright.sync_api import sync_playwright

    rows = []
    width = 416
    height = round(width * manifest.height / manifest.width)
    from .motion_probe import metrics, screenshot
    saved = {r["strip"]: r for entry in cached.values() for r in entry["rows"]}
    if beats and all(b.act_id in cached for b in beats):
        rows = [saved[f"action_{i:03d}.jpg"] for i in range(len(beats))]
        metrics(rows)
        return {"status":"sampled", "scope":"HTML only, silent, no approval", "rows":rows}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": manifest.width, "height": manifest.height})
        _install_sandbox_route(page, allowed_local_roots=[root])
        snap = screenshot(page)
        all_props = {}
        previous = None
        for index, beat in enumerate(beats):
            act = acts[beat.act_id]
            if beat.act_id in cached:
                rows.append(saved[f"action_{index:03d}.jpg"])
                continue
            if previous != beat.act_id:
                page.goto(contained(root, act.html_path).as_uri())
                page.evaluate("document.fonts.ready.then(()=>true)")
                previous = beat.act_id
            props = act.props
            if beat.act_id in three_ids:
                overrides = act.three_quality.model_dump(exclude_none=True) if act.three_quality else None
                props = merge_three_props(props, tier="audit", overrides=overrides)
            all_props[beat.act_id] = props
            strip = Image.new("RGB", (width * 3, height))
            samples = []
            for i, frame in enumerate(beat.frames):
                _seek_frame(page, frame, manifest.fps, props)
                im = Image.open(BytesIO(snap())).convert("RGB").resize((width, height))
                strip.paste(im, (i * width, 0))
                samples.append(im.tobytes())
            name = f"action_{index:03d}.jpg"
            strip.save(out / name, quality=91)
            rows.append(dict(**beat.model_dump(exclude_none=True), strip=name, repeated_frame=len(set(samples)) < 3))
            if "contact" in act.props:
                from .motion_probe import burst
                burst(page, snap, out, rows[-1], act, manifest.fps, props)
        # The source may be several shots back. Also show the actual adjacent cut.
        keys = list(acts)
        last = {}
        for index, row in enumerate(rows):
            link = row.get("continuity")
            if link and link["from_shot"] in last and row["act_id"] not in cached:
                src = last[link["from_shot"]]
                key, cut = row["act_id"], row["cut_frame"]
                prev = key if cut else keys[keys.index(key)-1]
                pair = [(prev, cut-1 if cut else acts[prev].duration_frames-1), (key, cut)]
                strip = Image.new("RGB", (width*4, height))
                for col, item in [(0, src), (3, row)]:
                    with Image.open(out / item["strip"]) as sample:
                        strip.paste(sample.crop((2*width, 0, 3*width, height)), (col*width, 0))
                for col, (act_id, frame) in enumerate(pair, 1):
                    if previous != act_id:
                        page.goto(contained(root, acts[act_id].html_path).as_uri())
                        page.evaluate("document.fonts.ready.then(()=>true)")
                        previous = act_id
                    props = all_props.get(act_id, acts[act_id].props)
                    if act_id not in all_props and act_id in three_ids:
                        quality = acts[act_id].three_quality
                        props = merge_three_props(props, tier="audit", overrides=quality.model_dump(exclude_none=True) if quality else None)
                    _seek_frame(page, frame, manifest.fps, props)
                    im = Image.open(BytesIO(snap())).convert("RGB").resize((width, height))
                    strip.paste(im, (col*width, 0))
                row["comparison_strip"] = f"continuity_{index:03d}.jpg"
                row["cut_pair"] = pair
                strip.save(out / row["comparison_strip"], quality=91)
            if row.get("shot_id"):
                last[row["shot_id"]] = row
        from .motion_probe import scan
        masked = browser.new_page(viewport=page.viewport_size)
        _install_sandbox_route(masked, allowed_local_roots=[root])
        scan(masked, root, manifest, acts, all_props, rows, out)
        browser.close()
    return {"status": "sampled", "scope": "HTML only, silent, no approval", "rows": rows}
