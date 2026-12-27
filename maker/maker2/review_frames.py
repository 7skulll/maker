"""Exact frame-number samples, separate from the time-based contact sheet."""

from math import ceil
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from maker.protocol.media import sha256


def frame_plan(manifest, shots, timestamps, total):
    intervals = []
    cursor = 0
    for act in manifest.acts:
        if cursor and act.transition_in != "hard_cut" and act.transition_sec:
            cursor -= round(act.transition_sec * manifest.fps)
        for i, clip in enumerate(act.video_clips or [None], 1):
            end = cursor + (clip or act).duration_frames
            sid = f"{act.act_id}_{i}" if clip else act.act_id
            if shots is not None:
                row = shots[len(intervals)]
                if (row["act_id"], row["start_frame"], row["end_frame"]) != (
                    act.act_id,
                    cursor,
                    end,
                ):
                    raise ValueError("Review interval mismatch")
                sid = row["shot_id"]
            intervals.append(
                dict(
                    shot_id=sid,
                    start_frame=cursor,
                    end_frame=end,
                    sample_frame=(cursor + end - 1) // 2,
                )
            )
            cursor = end
    if (
        cursor != total
        or (shots is not None and len(intervals) != len(shots))
        or len({r["shot_id"] for r in intervals}) != len(intervals)
    ):
        raise ValueError("Review timeline mismatch")
    grid = [ceil(round(t * manifest.fps, 6)) for t in timestamps]
    omitted = [
        r["shot_id"]
        for r in intervals
        if not any(r["start_frame"] <= n < r["end_frame"] for n in grid)
    ]
    cuts = [r["start_frame"] for r in intervals[1:]]
    edges = {0, total - 1}
    frames = (
        edges
        | {r["sample_frame"] for r in intervals}
        | {n for cut in cuts for n in (cut - 1, cut, cut + 1) if 0 <= n < total}
    )
    return dict(
        shots=intervals,
        first_frame=0,
        last_frame=total - 1,
        cut_frames=cuts,
        frames=sorted(frames),
        contact_sheet=dict(
            timestamps=timestamps, nominal_frames=grid, uncovered_shot_ids=omitted
        ),
    )


def extract_samples(video, plan, dest, settings):
    frames = plan["frames"]
    select = "+".join(f"eq(n\\,{n})" for n in frames)
    with TemporaryDirectory(dir=dest) as tmp:
        pattern = Path(tmp) / "%07d.jpg"
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-v",
                "error",
                "-i",
                str(video),
                "-vf",
                f"select={select},scale=640:-2",
                "-fps_mode",
                "vfr",
                "-q:v",
                "3",
                str(pattern),
            ],
            check=True,
            timeout=settings.subprocess_timeout_sec,
        )
        images = sorted(Path(tmp).glob("*.jpg"))
        if len(images) != len(frames):
            raise ValueError("Incomplete review samples")
        samples = []
        for n, image in zip(frames, images, strict=True):
            target = dest / f"frame_{n:07d}.jpg"
            image.replace(target)
            samples.append(dict(frame=n, path=target.name, sha256=sha256(target)))
        return samples
