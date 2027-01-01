"""Reuse only measured scene evidence. Never persist a decision in the cache."""
import hashlib
import json
import platform
from pathlib import Path

from maker.director.core import digest
from maker.director.workflow import write


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def keys(root, manifest, ratios):
    """All non-entry assets are shared, including JS, media, fonts and styles."""
    import importlib.metadata
    from libs.motion_kit import html_render
    sources = [Path(__file__).with_name(n + ".py") for n in
               ("iteration", "action_review", "motion_probe", "bundler", "independent")]
    sources.append(Path(html_render.__file__))
    shared = [platform.platform(), [sha(p) for p in sources], ratios,
              [importlib.metadata.version(n) for n in ("playwright", "pillow")]]
    entries = {a.html_path for a in manifest.acts}
    files = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if rel.parts[0] == "_layer1_stills" or any(s.startswith(".") for s in rel.parts):
            continue
        if rel.as_posix() in {"actions.json", "render_manifest.json", "HANDOFF.md"} or not f.is_file():
            continue
        files[rel.as_posix()] = sha(f)
    # Embedded subdocuments or dynamic loaders can depend on a different entry.
    import re
    dynamic = re.compile(rb"\.html?\b|<iframe|\bfetch\s*\(|XMLHttpRequest|import\s*\(", re.I)
    if any(dynamic.search((root/k).read_bytes()) for k in files if k.lower().endswith((".js",".html",".mjs"))):
        entries = set()
    shared.append({k:v for k,v in files.items() if k not in entries})
    shared.append(manifest.model_dump(mode="json", exclude={"acts"}))
    # Time offsets and sample filenames depend on the entire sequence.
    shared.append([(a.act_id, a.duration_frames, a.transition_sec) for a in manifest.acts])
    common = digest(shared)
    raw = json.loads((root/"actions.json").read_text(encoding="utf8"))
    counts = {}
    for beat in raw["beats"]:
        counts[beat["act_id"]] = counts.get(beat["act_id"], 0) + 1
    common = digest([common, counts])
    return {a.act_id: digest([common, i, a.model_dump(mode="json"), files.get(a.html_path),
                              [(n,b) for n,b in enumerate(raw["beats"]) if b["act_id"] == a.act_id]])
            for i,a in enumerate(manifest.acts)}


def affected(ids, changed, beats):
    dirty = set(changed)
    for i,k in enumerate(ids):
        if k in changed:
            dirty.update(ids[max(0,i-1):i+2])
    owners = {r.get("shot_id"):r["act_id"] for r in beats}
    for r in beats:
        parent = (r.get("continuity") or {}).get("from_shot")
        if parent and owners.get(parent) in changed:
            dirty.add(r["act_id"])
    return dirty


def intact(out, files):
    return bool(files) and all(Path(name).name == name and (out/name).is_file()
                               and sha(out/name) == value for name,value in files.items())


def load(root, manifest, ratios, out):
    path = out/"scene_cache.json"
    current = keys(root, manifest, ratios)
    try:
        old = json.loads(path.read_text(encoding="utf8"))
        if old["digest"] != digest(old["entries"]):
            return current, {}
        entries = old["entries"]
        changed = {k for k,v in current.items() if k not in entries or entries[k]["key"] != v
                   or not intact(out, entries[k]["files"])}
        beats = json.loads((root/"actions.json").read_text(encoding="utf8"))["beats"]
        dirty = affected(list(current), changed, beats)
        return current, {k:entries[k] for k in current if k not in dirty}
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return current, {}


def save(out, current, report):
    entries = {}
    for key, act in report["acts"].items():
        rows = [r for r in report["action_review"]["rows"] if r["act_id"] == key]
        names = [Path(act["still_path"]).name]
        names.extend(r[field] for r in rows for field in
                     ("strip","masked","timeline","comparison_strip","burst") if field in r)
        entries[key] = dict(key=current[key], act=act, rows=rows,
                            files={name:sha(out/name) for name in names})
    write(out/"scene_cache.json", dict(entries=entries, digest=digest(entries)))


def track(out, rows, token, review=None):
    """Retain observations as drafts only. Never copy an inspection/score."""
    path = out/"observations.json"
    try:
        previous = json.loads(path.read_text(encoding="utf8"))
    except (ValueError, OSError):
        previous = {}
    records = {}
    for i, row in enumerate(rows):
        k = f"{i:03d}-{row.get('shot_id',row['act_id'])}"
        images = {s:sha(out/row[s]) for s in ("strip","masked","comparison_strip","timeline") if s in row}
        identity = digest([row,images])
        if review is not None:
            records[k] = dict(identity=identity, fields={
                name:val for name,val in review["shots"][k].items()
                if name in {"observed","handoff_observed","comparison","risk_resolution",
                            "anchor_observed","change_observed"}})
        else:
            old = previous.get(k, {})
            if old.get("identity") == identity:
                records[k] = old["fields"]
    if review is not None:
        write(path, records)
    return records
