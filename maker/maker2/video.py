"""Windows video plate builder. All frame counts refer to the manifest timebase."""

import subprocess
from libs.media_kit import build_video_encode_args


def check_frames(path, expected, settings):
    cmd = [
        settings.ffprobe_bin,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-count_frames",
        "-show_entries",
        "stream=nb_read_frames",
        "-of",
        "csv=p=0",
        str(path),
    ]
    actual = subprocess.check_output(
        cmd, text=True, timeout=settings.subprocess_timeout_sec
    ).strip()
    if actual != str(expected):
        raise ValueError(f"{path.name}: expected {expected} frames, got {actual}")
    return int(actual)


def clip_graph(clips, width, height, fps):
    filters = []
    for i, c in enumerate(clips):
        fit = ("increase", "crop") if c.fit == "crop" else ("decrease", "pad")
        size = f"scale={width}:{height}:force_original_aspect_ratio={fit[0]}:force_divisible_by=2"
        box = (
            f"{fit[1]}={width}:{height}:(iw-ow)/2:(ih-oh)/2"
            if c.fit == "crop"
            else f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
        )
        filters.append(
            f"[{i}:v:0]setpts=PTS-STARTPTS-{c.source_in_ms}/1000/TB,"
            f"fps=fps={fps}:start_time=0:round=near,trim=end_frame={c.duration_frames},"
            f"setpts=N/({fps}*TB),scale=trunc(iw*if(gt(sar\\,0)\\,sar\\,1)/2)*2:ih,setsar=1,{size},{box},setsar=1,format=yuv420p[v{i}]"
        )
    return ";".join(
        filters
        + [
            "".join(f"[v{i}]" for i in range(len(clips)))
            + f"concat=n={len(clips)}:v=1:a=0,fps={fps}[out]"
        ]
    )


def video_base(root, act, out, width, height, fps, encoder, crf, preset, settings):
    cmd = [settings.ffmpeg_bin, "-nostdin", "-y", "-v", "error"]
    for c in act.video_clips:
        cmd.extend(["-i", str(root / c.media_path)])
    cmd.extend(
        [
            "-filter_complex",
            clip_graph(act.video_clips, width, height, fps),
            "-map",
            "[out]",
            "-an",
            "-fps_mode",
            "passthrough",
        ]
    )
    cmd.extend(
        build_video_encode_args(
            encoder=encoder,
            crf=crf,
            preset=preset,
            pix_fmt="yuv420p",
            color_bt709=True,
            ffmpeg_bin=settings.ffmpeg_bin,
        )
    )
    result = subprocess.run(
        [*cmd, str(out)], capture_output=True, timeout=settings.subprocess_timeout_sec
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[-2000:])
    check_frames(out, act.duration_frames, settings)
    return out
