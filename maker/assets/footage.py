"""Read-only ffprobe inventory for the director inbox."""

import json
import subprocess
from pathlib import Path
from maker.assets.service import sha256_file
from maker.protocol.media import contained
from maker.director.workflow import write


def probe(path):
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise ValueError("ffprobe rejected media")
    meta = json.loads(result.stdout)
    video = next((s for s in meta["streams"] if s["codec_type"] == "video"), None)
    if not video or video.get("disposition", {}).get("attached_pic"):
        raise ValueError("No usable video stream")
    fmt = meta["format"]
    ext = path.suffix.lower()
    if ext in (".mov", ".mp4") and "mp4" in fmt["format_name"]:
        ext = (
            ".mov"
            if fmt.get("tags", {}).get("major_brand", "").strip() == "qt"
            else ".mp4"
        )
    elif ext not in (".mkv", ".webm") or "matroska" not in fmt["format_name"]:
        raise ValueError("Unsupported container")
    seconds = float(video.get("duration") or fmt.get("duration") or 0)
    if seconds <= 0:
        raise ValueError("Missing video duration")
    return dict(
        sha256=sha256_file(path),
        extension=ext,
        width=video["width"],
        height=video["height"],
        duration_ms=round(seconds * 1000),
        start_time=video.get("start_time", "0"),
        avg_fps=video["avg_frame_rate"],
        nominal_fps=video["r_frame_rate"],
        rotation=next(
            (d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d),
            video.get("tags", {}).get("rotate", 0),
        ),
        has_audio=any(s["codec_type"] == "audio" for s in meta["streams"]),
    )


def scan(root: Path):
    incoming = contained(root, "incoming")
    records = {}
    errors = {}
    for file in sorted(incoming.glob("*/*")):
        if not file.is_file() or file.name.startswith("."):
            continue
        rel = file.relative_to(root.resolve()).as_posix()
        try:
            info = probe(contained(root, rel))
            entry = records.setdefault(info["sha256"], dict(**info, paths=[]))
            entry["paths"].append(rel)
        except (ValueError, subprocess.TimeoutExpired) as exc:
            errors[rel] = str(exc)
    result = dict(takes=records, errors=errors)
    write(root / "takes.json", result)
    return result
