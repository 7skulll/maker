"""Advisory measurements on decoded frames. A change peak is not a contact verdict."""

from collections import deque
from contextlib import contextmanager
from fractions import Fraction
import json
import math
import subprocess
from threading import Timer

from PIL import Image, ImageChops, ImageDraw

from maker.maker1.action_review import parse_beats
from maker.protocol.media import contained, sha256
from maker.protocol.trajectory import Track


@contextmanager
def decode(video, size, cfg):
    w, h = size
    cmd = [
        cfg.ffmpeg_bin,
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-i",
        str(video),
        "-map",
        "0:v:0",
        "-vf",
        f"scale={w}:{h}:flags=area",
        "-pix_fmt",
        "gray",
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as process:
        timer = Timer(cfg.subprocess_timeout_sec, process.kill)
        timer.start()
        try:
            yield process.stdout
            if process.stdout.read(1):
                raise ValueError("extra decoded frames")
            if process.wait():
                raise ValueError("decoder failed or timed out")
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()


def region(size, contact):
    w, h = size
    if contact is None:
        return 0, 0, w, h
    x, y, scale = contact
    if not (0 <= x <= 1 and 0 <= y <= 1 and 0.08 <= scale <= 1):
        raise ValueError("invalid contact crop")
    side = max(1, round(min(size) * scale))
    left = max(0, min(w - side, round(w * x - side / 2)))
    top = max(0, min(h - side, round(h * y - side / 2)))
    return left, top, left + side, top + side


def observations(track, ratio, count, offset):
    by_frame = {}
    for f, x, y in track.points:
        n = min(count - 1, round(f * ratio))
        row = dict(source_frame=f, frame=offset + n, expected=[x, y])
        by_frame.setdefault(n, []).append(row)
    return by_frame


def locate(image, track, row):
    # An isolated bright/dark silhouette, not general visual object tracking.
    mask = image.point(
        [
            255
            if (
                v >= track.threshold
                if track.polarity == "light"
                else v <= track.threshold
            )
            else 0
            for v in range(256)
        ]
    )
    bounds = mask.getbbox()
    if not bounds:
        row["status"] = "missing"
        return
    x, y, right, bottom = bounds
    if (right - x) * (bottom - y) > image.width * image.height * 0.5:
        row["status"] = "ambiguous"
        return
    pos = [(x + right) / 2 / image.width, (y + bottom) / 2 / image.height]
    error = math.dist(pos, row["expected"])
    row.update(
        observed=pos,
        error=round(error, 5),
        status="deviation" if error > track.tolerance else "within",
    )


def measure(
    stream,
    size,
    box,
    count,
    cuts,
    track=None,
    checkpoints=None,
    boundaries=(),
    limit=48,
):
    # Never count the first frame after a hard cut as movement.
    prior, values, buffer = None, [], deque(maxlen=3)
    best, peak, samples = 0, -1, []
    bursts = {}
    for i in range(count):
        raw = stream.read(size[0] * size[1])
        if len(raw) != size[0] * size[1]:
            raise ValueError("incomplete decoded timeline")
        image = Image.frombytes("L", size, raw)
        if checkpoints and i in checkpoints:
            for row in checkpoints[i]:
                if len(checkpoints[i]) > 1:
                    row["status"] = "aliased"
                else:
                    locate(image, track, row)
        tile = image.crop(box)
        if i in cuts:
            prior = None
            buffer.clear()
        delta = 0
        if prior is not None:
            hist = ImageChops.difference(prior, tile).histogram()
            delta = sum(hist[16:]) / (tile.width * tile.height)
        values.append(delta)
        buffer.append((i, tile))
        if i in boundaries:
            if samples and len(bursts) < limit:
                bursts[peak] = samples
            best, peak, samples = 0, -1, []
        if delta > best:
            best, peak, samples = delta, i, list(buffer)
        elif samples and i not in cuts and samples[-1][0] == i - 1 and i <= peak + 2:
            samples.append((i, tile))
        prior = tile
    if samples and len(bursts) < limit:
        bursts[peak] = samples
    return values, bursts


def summary(values, offset, start, stop, planned, fps):
    peak = max(range(start, stop), key=values.__getitem__)
    ratio = values[peak]
    if ratio < 0.003:
        return dict(status="low_change", peak=None, change=round(ratio, 5))
    diff = offset + peak - planned
    return dict(
        status="offset" if abs(diff) > max(2, fps * 0.2) else "near",
        peak=offset + peak,
        delta_frames=diff,
        delta_ms=round(diff * 1000 / fps),
        change=round(ratio, 5),
    )


def scan(root, manifest, video, fps, sheet, cfg):
    if not (root / "actions.json").is_file():
        return dict(status="skipped", reason="missing actions.json")
    if any(
        a.transition_in != "hard_cut" and a.transition_sec for a in manifest.acts[1:]
    ):
        return dict(status="skipped", reason="overlapping transitions")
    raw = contained(root, "actions.json")
    beats = parse_beats(
        raw.read_bytes(), {a.act_id: a.duration_frames for a in manifest.acts}
    )
    probe = subprocess.check_output(
        [
            cfg.ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=avg_frame_rate,width,height",
            "-of",
            "json",
            str(video),
        ],
        timeout=cfg.subprocess_timeout_sec,
    )
    info = json.loads(probe)["streams"][0]
    if Fraction(info["avg_frame_rate"]) != fps:
        raise ValueError("video fps does not match render profile")
    w, h = info["width"], info["height"]
    size = tuple(max(8, round(n * 320 / max(w, h))) for n in (w, h))
    ratio = fps / float(manifest.fps)
    offset, events, strips, tracks = 0, [], [], {}
    with decode(video, size, cfg) as stream:
        for act in manifest.acts:
            count = max(1, round(act.duration_frames * ratio))
            box = region(size, act.props.get("contact"))
            cuts = set()
            cursor = 0
            for clip in act.video_clips or []:
                cuts.add(cursor)
                cursor += clip.duration_frames
            track = checkpoints = None
            if "trajectory" in act.props:
                track = Track.for_act(act.props["trajectory"], act.duration_frames)
                checkpoints = observations(track, ratio, count, offset)
                tracks[act.act_id] = [r for rows in checkpoints.values() for r in rows]
            rows = sorted(
                (b for b in beats if b.act_id == act.act_id), key=lambda b: b.frames[1]
            )
            centers = [min(count - 1, round(b.frames[1] * ratio)) for b in rows]
            boundaries = {(a + b) // 2 + 1 for a, b in zip(centers, centers[1:])}
            values, bursts = measure(
                stream,
                size,
                box,
                count,
                cuts,
                track,
                checkpoints,
                boundaries,
                48 - len(strips),
            )
            for i, (beat, center) in enumerate(zip(rows, centers)):
                left = min(center, (centers[i - 1] + center) // 2 + 1) if i else 0
                right = (
                    (center + centers[i + 1]) // 2 + 1 if i + 1 < len(rows) else count
                )
                row = dict(
                    act=act.act_id,
                    shot=beat.shot_id,
                    planned=offset + center,
                    window=[offset + left, offset + right],
                    region=box,
                    **summary(values, offset, left, right, offset + center, fps),
                )
                events.append(row)
                samples = (
                    bursts.get(row["peak"] - offset)
                    if row["peak"] is not None
                    else None
                )
                if samples and len(strips) < 48:
                    row["sheet_row"] = len(strips)
                    row["sample_frames"] = [offset + n for n, _ in samples]
                    strips.append((len(events), row, samples))
            offset += count
    report = dict(
        status="measured",
        fps=fps,
        frames=offset,
        size=size,
        events=events,
        tracks=tracks,
        manifest_sha256=sha256(root / "render_manifest.json"),
        actions_sha256=sha256(raw),
        video_sha256=sha256(video),
        scope="decoded luminance changes only; not contact, physics or approval",
    )
    if strips:
        image = Image.new("L", (800, 156 * len(strips)), 22)
        draw = ImageDraw.Draw(image)
        for index, row, samples in strips:
            y = row["sheet_row"] * 156
            draw.text(
                (6, y + 2),
                f"#{index}  planned {row['planned']}   peak {row['peak']}   delta {row['delta_ms']}ms",
                fill=255,
            )
            for j, (n, tile) in enumerate(samples):
                tile.thumbnail((158, 116))
                image.paste(tile, (160 * j, y + 20))
                draw.text(
                    (160 * j + 4, y + 137), str(row["sample_frames"][j]), fill=255
                )
        image.save(sheet, quality=90)
        report.update(sheet=sheet.name, sheet_sha256=sha256(sheet))
    return report
