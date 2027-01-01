"""Offline, frame-seekable speech envelope and original Canvas presenter."""
import array
import json
import math
from pathlib import Path
import subprocess
import sys


def speech_levels(voice: Path, fps: int) -> list[float]:
    if not 1 <= fps <= 120:
        raise ValueError("fps 必须在 1 到 120 之间")
    # Use a rate divisible by fps so frame boundaries never drift.
    samples = math.ceil(16000 / fps)
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(voice.resolve(strict=True)),
         "-map", "0:a:0", "-ac", "1", "-ar", str(samples * fps), "-f", "s16le", "-"],
        capture_output=True,
    )
    if raw.returncode or not raw.stdout:
        raise ValueError("无法解码干声 " + raw.stderr.decode(errors="replace")[:240])
    pcm = array.array("h", raw.stdout)
    if sys.byteorder != "little":
        pcm.byteswap()
    rms = [
        math.sqrt(sum(x*x for x in pcm[i:i+samples]) / samples)
        for i in range(0, len(pcm), samples)
    ]
    active = sorted(x for x in rms if x > 64)
    if not active:
        return [0.0] * len(rms)
    ref = active[int(.92 * len(active))]
    result = []
    for i, value in enumerate(rms):
        smooth = .22*rms[max(i-1, 0)] + .56*value + .22*rms[min(i+1, len(rms)-1)]
        result.append(round(min(1, max(0, (smooth/ref-.053)*1.17)), 2))
    return result


def init_presenter(bundle: Path, voice: Path, fps: int) -> Path:
    template = Path(__file__).parents[1] / "renderers/templates/presenter.js"
    levels = speech_levels(voice, fps)
    content = template.read_text(encoding="utf8") + (
        "\nwindow.makerVoiceAt = ((levels) => (seconds) => "
        f"levels[Math.floor(seconds * {fps} + 1e-7)] ?? 0)({json.dumps(levels)});\n"
    )
    bundle.mkdir(parents=True, exist_ok=True)
    path = bundle / "presenter.js"
    if path.exists() and path.read_text(encoding="utf8") == content:
        return path
    with path.open("x", encoding="utf8") as f:
        f.write(content)
    return path
