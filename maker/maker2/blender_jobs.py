"""Maker2-only scene vault. Preview and production run in separate processes."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
from time import sleep

from PIL import Image

from maker.director.core import digest
from maker.director.workflow import write
from maker.protocol.media import sha256
from .video import check_frames

DRIVER = Path(__file__).with_name("blender_driver.py")
GPU = Lock()


class WaitingBlender(Exception):
    def __init__(self, pending):
        self.pending = pending
        super().__init__(
            "waiting_blender: " + ", ".join(item["id"] for item in pending)
        )


def vault(cfg):
    return cfg.data_dir.resolve() / "blender"


def folder_for(cfg, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("Invalid scene ID")
    return vault(cfg) / key


def register(cfg, path):
    if path.suffix.lower() != ".blend" or not path.is_file():
        raise ValueError("Select a packed .blend file")
    key = sha256(path)
    dest = vault(cfg) / "sources" / (key + ".blend")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        with TemporaryDirectory(dir=dest.parent) as temp:
            copy = Path(temp) / "packed.blend"
            shutil.copyfile(path, copy)
            if sha256(copy) != key:
                raise ValueError("Source changed while importing")
            copy.replace(dest)
    if sha256(dest) != key:
        raise ValueError("Source hash mismatch")
    return key


def run(cfg, action, folder, output, width, height, samples, source=None):
    binary = cfg.blender_path or os.getenv("BLENDER_PATH") or shutil.which("blender")
    if not binary or not Path(binary).is_file():
        raise ValueError("Set MAKER2_BLENDER_PATH to the local blender.exe")
    args = [str(binary), "--background", "--factory-startup", "--disable-autoexec"]
    if source:
        args.append(str(source.resolve()))
    args.extend(
        [
            "--python-exit-code",
            "21",
            "--python",
            str(DRIVER.resolve()),
            "--",
            action,
            str(folder.resolve()),
            str(output.resolve()),
            str(width),
            str(height),
            str(samples),
        ]
    )
    # Blender helpers can inherit the current directory. Keep it out of the
    # draft that is about to be renamed on Windows. Input/output paths are absolute.
    cwd = vault(cfg) if action == "prepare" else folder
    result = subprocess.run(
        args, cwd=cwd, capture_output=True, timeout=cfg.blender_timeout_sec
    )
    if result.returncode:
        raise RuntimeError(
            "Blender failed: "
            + (result.stdout + result.stderr).decode(errors="replace")[-1500:]
        )


def verify(cfg, key, confirmed=False):
    folder = folder_for(cfg, key)
    contract = json.loads((folder / "scene.json").read_bytes())
    if digest(contract) != key or contract["driver"] != sha256(DRIVER):
        raise ValueError("Scene recipe or driver changed")
    record = json.loads((folder / "candidate.json").read_bytes())
    if (
        record["id"] != key
        or record["blend"] != sha256(folder / "scene.blend")
        or record["sheet"] != sha256(folder / "preview.jpg")
    ):
        raise ValueError("Blender preview or scene hash mismatch")
    if confirmed and json.loads((folder / "frozen.json").read_bytes()) != record:
        raise ValueError("Frozen scene mismatch")
    return record


def freeze(cfg, key, blend):
    record = verify(cfg, key)
    if record["blend"] != blend:
        raise ValueError("Wrong preview version")
    write(folder_for(cfg, key) / "frozen.json", record)
    return record


def _publish_candidate(draft: Path, dest: Path) -> None:
    """Retry transient Windows sharing/lock violations, keeping publication atomic."""
    for delay in (0.1, 0.2, 0.4, 0.8, 1.6, 3.2):
        try:
            draft.rename(dest)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (32, 33) or dest.exists():
                raise
            sleep(delay)
    draft.rename(dest)


def candidate(cfg, contract):
    key = digest(contract)
    dest = folder_for(cfg, key)
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        source = None
        if ref := contract["spec"]["source_sha256"]:
            source = vault(cfg) / "sources" / (ref + ".blend")
            if not source.is_file() or sha256(source) != ref:
                raise ValueError(f"Register packed source on Windows: {ref}")
        with TemporaryDirectory(dir=dest.parent) as temp:
            folder = Path(temp) / "draft"
            folder.mkdir()
            write(folder / "scene.json", contract)
            w, h = contract["width"], contract["height"]
            scale = min(1, 512 / max(w, h))
            w, h = max(4, round(w * scale)), max(4, round(h * scale))
            run(cfg, "prepare", folder, folder, w, h, 4, source)
            strip = Image.new("RGB", (3 * w, h), "#292d33")
            visible = False
            for i in range(3):
                with Image.open(folder / f"probe{i}.png") as im:
                    if im.size != (w, h) or im.mode != "RGBA":
                        raise ValueError("Unexpected preview size or alpha")
                    visible |= bool(im.getchannel("A").getbbox())
                    strip.paste(im, (i * w, 0), im.getchannel("A"))
            if not visible:
                raise ValueError("All three preview frames are transparent")
            strip.save(folder / "preview.jpg", quality=93)
            write(
                folder / "candidate.json",
                dict(
                    id=key,
                    blend=sha256(folder / "scene.blend"),
                    sheet=sha256(folder / "preview.jpg"),
                ),
            )
            _publish_candidate(folder, dest)
    return key


def prepare(cfg, manifest, output):
    pending, records = [], {}
    for act in manifest.acts:
        if not act.blender_scene:
            continue
        contract = dict(
            spec=act.blender_scene.model_dump(mode="json"),
            frames=act.duration_frames,
            fps=manifest.fps,
            width=manifest.width,
            height=manifest.height,
            driver=sha256(DRIVER),
        )
        with GPU:
            key = candidate(cfg, contract)
            folder = folder_for(cfg, key)
            frozen = (folder / "frozen.json").exists()
            item = verify(cfg, key, frozen)
            records[act.act_id] = item
            if not frozen:
                target = output / ("blender_" + key + ".jpg")
                shutil.copyfile(folder / "preview.jpg", target)
                pending.append(dict(**item, act=act.act_id, preview=target.name))
    if pending:
        write(output / "blender_pending.json", pending)
        raise WaitingBlender(pending)
    return records


def render_layer(cfg, record, work, width, height, fps, count, mode, output):
    key = record["id"]
    folder = folder_for(cfg, key)
    with GPU, TemporaryDirectory(dir=work) as temp:
        if verify(cfg, key, True) != record:
            raise ValueError("Scene changed after preflight")
        spec = json.loads((folder / "scene.json").read_bytes())
        if (spec["frames"], spec["fps"]) != (count, fps):
            raise ValueError("Blender timebase mismatch")
        samples = spec["spec"]["samples"]
        dest = Path(temp)
        run(
            cfg,
            "render",
            folder,
            dest,
            width,
            height,
            min(8, samples) if mode == "preview" else samples,
            folder / "scene.blend",
        )
        if len(list(dest.glob("frame_*.png"))) != count:
            raise ValueError("Blender frame count mismatch")
        subprocess.run(
            [
                cfg.ffmpeg_bin,
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-framerate",
                str(fps),
                "-start_number",
                "1",
                "-i",
                str(dest / "frame_%06d.png"),
                "-c:v",
                "qtrle",
                "-pix_fmt",
                "argb",
                str(output),
            ],
            check=True,
            timeout=cfg.subprocess_timeout_sec,
        )
        check_frames(output, count, cfg)
