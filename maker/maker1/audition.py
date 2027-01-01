"""Advisory comparisons of the same locked action chain. No approval or scoring."""

import secrets
import shutil
import subprocess
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from maker.director.core import digest
from maker.director.workflow import record_time, write
from maker.protocol.media import sha256, contained
from . import pilot
from .compose import compile_shots, read
from .motion_gate import fingerprint


def scene_digest(root):
    # Ignore unreferenced files left by earlier trials of a different chain.
    manifest = read(root / "render_manifest.json")
    selected = read(root.parent / "compiled.json")["selected"]
    refs = {
        "actions.json",
        "render_manifest.json",
        manifest["audio"]["master_audio_path"],
    }
    for act in manifest["acts"]:
        if act["act_id"] in selected:
            refs.add(act["html_path"])
            refs.update(act["extra_assets"])
    return digest({name: sha256(contained(root, name)) for name in refs})


def verify_pick(director, recipe, pick, variant):
    # Rebuild only the trial, so later work on unrelated shots is allowed.
    item = read(pick)
    if variant != item["variant"]:
        raise ValueError("所选候选与 --variant 不符")
    with TemporaryDirectory() as tmp:
        root = compile_shots(
            director, recipe, variant, item["shot"], trial_dir=Path(tmp)
        )
        if scene_digest(root) != item["scene_digest"]:
            raise ValueError("候选内容已变化，请重新 audition")


def compare(director, recipe, shot, variants, critique):
    start = monotonic()
    data = read(recipe)
    names = (
        ["main", *data.get("variants", {})]
        if variants == "all"
        else [v.strip() for v in variants.split(",")]
    )
    if not 2 <= len(names) <= 6 or len({name.casefold() for name in names}) != len(
        names
    ):
        raise ValueError("请指定 2–6 个不同候选，逗号分隔")
    seeds = []
    for name in names:
        root = compile_shots(director, recipe, name, shot)
        out = root / "_layer1_stills" / "pilot"
        token = fingerprint(root)
        selected = read(root.parent / "compiled.json")["selected"]
        seeds.append((name, root, out, token, selected))
    if len({r.resolve() for _, r, *_ in seeds}) != len(names):
        raise ValueError("候选目录冲突")
    if len({sha256(root / "actions.json") for _, root, *_ in seeds}) != 1:
        raise ValueError("试镜期间动作计划变化")
    session = digest(sorted((s[3], s[4]) for s in seeds))
    dest = recipe.resolve().parent / "auditions" / session
    dest.mkdir(parents=True, exist_ok=True)
    # Keep aliases stable across technical capture and the optional critique.
    order = dest / "aliases.json"
    if not order.exists():
        secrets.SystemRandom().shuffle(names)
        write(order, names)
    names = read(order)
    result, columns, signatures = {}, [], set()
    for name, root, out, token, selected in sorted(
        seeds, key=lambda s: names.index(s[0])
    ):
        label = chr(65 + len(result))
        previous = out / "pilot.json"
        old = read(previous) if previous.is_file() else {}
        reuse = (
            old.get("input") == token
            and sorted(old.get("acts", [])) == selected
            and "advisory" in old
        )
        try:
            trial = pilot.run(root, shot, critique and not reuse)
        except (subprocess.SubprocessError, StopIteration) as exc:
            raise ValueError(f"{name} 试审不可用") from exc
        if trial["input"] != token or fingerprint(root) != token:
            raise ValueError("试镜期间工单发生变化")
        rows = read(out / "layer1_audit.json")["action_review"]["rows"]
        cells, hashes = [], []
        for i, row in enumerate(rows):
            times = row.get("global_frames") or row["frames"]
            cell = [f"<p>{escape(row['act_id'])} · {escape(str(times))}</p>"]
            for key in ("strip", "masked", "burst", "comparison_strip"):
                if key in row:
                    image = dest / f"{label}_{i}_{key}.jpg"
                    shutil.copyfile(out / row[key], image)
                    hashes.append(sha256(image))
                    cell.append(f'<img loading="lazy" src="{image.name}">')
            cells.append("".join(cell))
        signature = digest(hashes)
        item = dict(
            variant=name,
            input=token,
            shot=shot,
            acts=selected,
            scene_digest=scene_digest(root),
            identical_samples=signature in signatures,
            capture_s=trial["capture_s"],
            advisory=(old if reuse else trial).get("advisory"),
        )
        signatures.add(signature)
        write(dest / f"{label}.json", item)
        result[label] = item
        columns.append(cells)
    page = [
        """<!doctype html><meta charset="utf-8"><title>候选试镜</title>
<style>body{background:#121519;color:#eef;font:16px system-ui;margin:2rem}
main{display:grid;gap:16px}h2{position:sticky;top:0;background:#21262d;padding:12px;margin:0}
img{width:100%;display:block;margin:6px 0}p{color:#aec9d9}</style>
<h1>候选试镜</h1><p>静帧、去字、局部接触与切点。先比较动作后果与接镜，再查看编号对应的记录。试镜不能签发。</p>""",
        f'<main style="grid-template-columns:repeat({len(names)},minmax(320px,1fr))">',
    ]
    page.extend(f"<h2>候选 {label}</h2>" for label in result)
    for group in zip(*columns, strict=True):
        page.extend(f"<section>{cell}</section>" for cell in group)
    write(dest / "index.html", "".join(page) + "</main>")
    elapsed = round(monotonic() - start, 2)
    record_time(
        director,
        "audition",
        shot=shot,
        variants=names,
        elapsed=elapsed,
        critique=critique,
    )
    return dict(board=str(dest / "index.html"), elapsed_s=elapsed, candidates=result)
