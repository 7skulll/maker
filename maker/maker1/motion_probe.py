"""Sparse diagnostics, never a full render. Mask text in a separate browser page."""
from io import BytesIO
from itertools import groupby

from maker.protocol.media import contained

MASK = """
for (const key of ['fillText','strokeText']) {
    CanvasRenderingContext2D.prototype[key] = function() {};
}
window.captions = false;
"""
CSS = """
* { -webkit-text-fill-color:transparent!important; text-shadow:none!important }
text, tspan { visibility:hidden!important }
"""


def difference(a, b):
    from PIL import ImageChops
    diff = ImageChops.difference(a, b)
    channels = diff.split()
    h = ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2]).histogram()
    return round(sum(h[16:]) / sum(h), 6)


def layout(im):
    # Coarse location of strong edges, independent of palette and type.
    from PIL import ImageFilter
    # Smooth print grain, then measure structural edges relative to the noise floor.
    edges = im.convert("L").filter(ImageFilter.GaussianBlur(0.85)).filter(ImageFilter.FIND_EDGES)
    w, h = edges.size
    edges = edges.crop((2, 2, w-2, h-2))
    edges = edges.point(lambda v: 255 if v > 26 else 0)
    return tuple(i for i, value in enumerate(edges.resize((4, 4)).tobytes()) if value >= 10)


def screenshot(page):
    """Lossless compositor capture without Playwright's per-frame animation wait."""
    from base64 import b64decode
    session = page.context.new_cdp_session(page)
    def snap():
        page.evaluate("() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))")
        return b64decode(session.send("Page.captureScreenshot", {"format":"png","optimizeForSpeed":True})["data"])
    return snap


def probe(page, root, act, fps, props, rows, out, snap):
    from libs.motion_kit.html_render import _seek_frame
    from PIL import Image

    page.goto(contained(root, act.html_path).as_uri())
    page.add_style_tag(content=CSS)
    page.evaluate("document.fonts.ready.then(()=>true)")
    size = (240, round(240 * page.viewport_size["height"] / page.viewport_size["width"]))
    def sample(frame):
        _seek_frame(page, frame, fps, props)
        return Image.open(BytesIO(snap())).convert("RGB").resize(size)

    for row in rows:
        images = [sample(f) for f in row["frames"]]
        strip = Image.new("RGB", (size[0]*3, size[1]))
        for i, im in enumerate(images):
            strip.paste(im, (size[0]*i, 0))
        row["masked"] = "masked_" + row["strip"]
        strip.save(out / row["masked"], quality=92)
        row["layout"] = layout(images[-1])
        row["changes"] = [difference(a,b) for a,b in zip(images, images[1:])]
    # At most 120 probes per act. Report sampled intervals, not continuous freezes.
    step = max(fps, (act.duration_frames + 119) // 120)
    # This strip is sampled by the verifier, independently of authored action frames.
    previous = None
    start = 0
    grid = sorted({*range(0, act.duration_frames, step), act.duration_frames - 1})
    checkpoints = sorted({grid[round(i*(len(grid)-1)/11)] for i in range(12)})
    timeline = Image.new("RGB", (4*size[0], ((len(checkpoints)+3)//4)*size[1]))
    for f in grid:
        im = sample(f)
        if f in checkpoints:
            n = checkpoints.index(f)
            timeline.paste(im, (n%4 * size[0], n//4 * size[1]))
        if previous is None or difference(im, previous) >= 0.001:
            start = f
        if f-start >= 3*fps:
            row = min(rows, key=lambda r: abs(r["frames"][1] - (start+f)/2))
            row["holds"][str(start)] = f
        previous = im
    name = "timeline_" + rows[0]["strip"]
    timeline.save(out / name, quality=90)
    rows[0]["timeline"] = name


def scan(page, root, manifest, acts, props, rows, out):
    page.add_init_script(MASK)
    snap = screenshot(page)
    for key, group in groupby(rows, key=lambda r: r["act_id"]):
        if key in props:
            targets = list(group)
            for row in targets:
                row.update(risks=[], holds={})
            probe(page, root, acts[key], manifest.fps, props[key], targets, out, snap)
    metrics(rows)


def metrics(rows):
    for row in rows:
        row["risks"] = []
        row.pop("layout_uncertain", None)
        if max(row["changes"]) < .003:
            row["risks"].append("去字后三帧相邻变化均不足 0.3%")
        if row["repeated_frame"]:
            row["risks"].append("动作抽帧重复")
    for row in rows:
        for start, end in row["holds"].items():
            row["risks"].append(f"幕内 {start}–{end} 帧去字抽样近似静止 ≥3 秒")
    flag = "连续三组以上去字构图相似，检查是否重复套版"
    for a, b, c in zip(rows, rows[1:], rows[2:]):
        masks = [set(r["layout"]) for r in (a, b, c)]
        if all(len(mask) >= 15 for mask in masks):
            for row in (a, b, c):
                row["layout_uncertain"] = True
            continue
        if len(set.union(*masks) - set.intersection(*masks)) <= 1:
            for row in (a, b, c):
                if flag not in row["risks"]:
                    row["risks"].append(flag)


def burst(page, snap, out, row, act, fps, props):
    """Consecutive frames at a fixed normalized region. Kept alongside full shots."""
    from libs.motion_kit.html_render import _seek_frame
    from PIL import Image

    x, y, size = props["contact"]
    if not (0 <= x <= 1 and 0 <= y <= 1 and .08 <= size <= 1):
        raise ValueError("contact expects normalized x,y and width")
    w, h = page.viewport_size["width"], page.viewport_size["height"]
    side = round(min(w,h)*size)
    left = max(0,min(w-side,round(w*x-side/2)))
    top = max(0,min(h-side,round(h*y-side/2)))
    middle = row["frames"][1]
    frames = list(range(max(0,middle-2),min(act.duration_frames,middle+3)))
    detail = Image.new("RGB",(224*len(frames),224))
    for i, f in enumerate(frames):
        _seek_frame(page,f,fps,props)
        with Image.open(BytesIO(snap())) as im:
            detail.paste(im.crop((left,top,left+side,top+side)).resize((224,224)),(224*i,0))
    row.update(burst="burst_"+row["strip"],burst_frames=frames)
    detail.save(out/row["burst"],quality=93)
