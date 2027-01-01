"""Maker1 CLI production gate. A visual review is separate from user approval."""
import hashlib
import json
from pathlib import Path

from maker.director.benchmark import CARDS, problems
from maker.director.core import digest
from maker.director.workflow import write

VERSION = 3


def fingerprint(root):
    def sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    if root.is_file():
        return sha(root)
    entries = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if rel.as_posix() == "HANDOFF.md" or rel.parts[0] == "_layer1_stills":
            continue
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        if p.is_file():
            entries[rel.as_posix()] = sha(p)
    return digest(entries)


def receipt(root):
    if root.is_dir():
        return root / ".motion-review.json"
    return root.with_name(root.name + ".motion-review.json")


def require_review(root, mode=None):
    path = receipt(root)
    if not path.is_file():
        raise ValueError("无动作复验记录。先执行 maker1 audit 并完成 --review，压缩包须用 maker1 pack 生成。")
    record = json.loads(path.read_text(encoding="utf8"))
    if (record.get("version") != VERSION or record.get("input") != fingerprint(root)
            or not record.get("independent", {}).get("ok") or not record.get("review") or (mode and record.get("mode") != mode)):
        raise ValueError("工单、模式或动作规则已变更，请重新 audit 并复验")
    return record


def evaluate(manifest, audit, token, review=None):
    sampled = audit["action_review"]
    errors = []
    if not audit["ok"]:
        errors.append("技术检查未通过")
    if sampled["status"] != "sampled":
        errors.append(sampled.get("warning", "缺少动作三帧"))
    if sampled.get("unplanned"):
        errors.append("导演镜头缺少动作 " + ", ".join(sampled["unplanned"]))
    rows = sampled.get("rows", [])
    from maker.director.continuity import link_errors
    errors.extend(link_errors(rows))
    missing = {a.act_id for a in manifest.acts} - {r["act_id"] for r in rows}
    if missing:
        errors.append("缺少动作抽查 " + ", ".join(sorted(missing)))
    answers = (review or {}).get("shots", {})
    if review is not None and (review.get("input") != token or review.get("version") != VERSION):
        errors.append("复验记录与当前工单不一致")
    form = dict(input=token, version=VERSION, shots={})
    observations = set()
    for i, r in enumerate(rows):
        key = f"{i:03d}-{r.get('shot_id', r['act_id'])}"
        risks = r["risks"]
        ref = r.get("benchmark")
        for issue in problems(r):
            errors.append(f"{key} {issue}")
        if (r["repeated_frame"] or max(r["changes"]) == 0) and not r.get("hold_reason"):
            errors.append(f"{key} 关键帧重复或去字后无变化，重做动作或标明静置/叠层依据 hold_reason")
        fields = ["observed", "handoff_observed", "comparison"]
        if r.get("continuity"):
            fields.extend(["anchor_observed", "change_observed"])
            if not r.get("comparison_strip"):
                errors.append(f"{key} 缺跨镜对照图")
        if risks:
            fields.append("risk_resolution")
        form["shots"][key] = dict(
            continuity=r.get("continuity"), comparison_strip=r.get("comparison_strip"),
            cut_pair=r.get("cut_pair"), original=r["strip"], masked=r["masked"], frames=r["frames"],
            plan=[r["before"], r["action"], r["consequence"], r.get("mechanism"), r.get("handoff")],
            camera=r.get("camera"), reference=CARDS.get(ref), risks=risks,
            **{field: "" for field in fields}, inspection="pending")
        if review is None:
            continue
        answer = answers.get(key, {})
        if answer.get("inspection", answer.get("verdict")) not in ("recorded", "matched"):
            errors.append(f"{key} 动作未兑现或待核对，修改后重审")
        for field in fields:
            value = answer.get(field)
            if (not isinstance(value, str) or len(value.strip()) < 6
                    or value.strip() in observations or value.strip() in form["shots"][key]["plan"]
                    or value.strip() in (r.get("continuity") or {}).values()):
                errors.append(f"{key} {field} 需独立写明实际所见，不能抄计划或重复填表")
            else:
                observations.add(value.strip())
    if review is None:
        errors.append("查看原图和去字三帧，填写 motion_gate.form 指向的文件后用 --review 路径复验")
    return form, errors


def finish(root, manifest, audit, out, token, review_path):
    review = json.loads(review_path.read_text(encoding="utf8")) if review_path else None
    form, errors = evaluate(manifest, audit, token, review)
    from .independent import check
    from .iteration import track
    from time import monotonic
    start = monotonic()
    rows = audit["action_review"].get("rows", [])
    if review is None and rows:
        drafts = track(out, rows, token)
        for k, values in drafts.items():
            form["shots"][k].update(values)
        audit["timings"]["drafts"] = list(drafts)
    elif review and not errors:
        track(out, rows, token, review)
    errors.extend(check(manifest, audit, out, enabled=review is not None and not errors))
    audit["timings"]["independent_s"] = round(monotonic()-start,3)
    board(out, rows)
    if rows:
        write(out/"observed_metrics.json", [dict(
            shot=r.get("shot_id"), act=r["act_id"], frames=r.get("global_frames",r["frames"]),
            pixel_change=r["changes"], near_static=r["holds"], risks=r["risks"],
            cut_pair=r.get("cut_pair"), comparison_strip=r.get("comparison_strip"),
            sampled=r["act_id"] in audit["timings"]["checked"]) for r in rows])
    if token != fingerprint(root):
        errors.append("抽查期间工单发生变化")
    path = out / "motion_review.json"
    if not path.exists():
        write(path, form)
    elif any(json.loads(path.read_text(encoding="utf8")).get(k) != form[k] for k in ("input", "version")):
        path = out / f"motion_review_v{VERSION}_{token[:12]}.json"
        if not path.exists():
            write(path, form)
    audit["technical_ok"] = audit["ok"]
    audit["ok"] = not errors
    audit["motion_gate"] = dict(independent=str(out / "independent.html"), form=str(path), board=str(out / "motion_review.html"), errors=errors)
    write(out / "layer1_audit.json", audit)
    from .independent import report_page
    report_page(out, audit)
    if not errors:
        write(receipt(root), dict(version=VERSION, input=token, mode=manifest.render_mode, review=review,
                                  independent=audit["independent_review"]))


def board(out, rows):
    """Place the selected reference, the authored beat and both probes together."""
    import base64
    from html import escape
    from maker.director import benchmark

    cards = benchmark.library()
    parts = ['''<!doctype html><html lang="zh"><meta charset="utf-8">
    <title>动作复验</title><style>
    body{margin:auto;max-width:1080px;padding:3vw;background:#101722;color:#f4f5fb;font:17px/1.6 system-ui}
    article{margin:36px 0;border-top:1px solid #465260}img{width:100%;display:block}
    strong{color:#ffc56f}small{color:#95cefb}</style><h1>逐镜复验</h1>
    <p>先看去字图，指出触发和可见后果。再核对原图、下一镜与参考动作。去字仅覆盖常规文字层，合成和速度另审。</p>''']
    for i, r in enumerate(rows):
        key = r.get("benchmark")
        card = cards.get(key, {})
        parts.append(f'<article><h2>{i:03d} · {escape(r.get("shot_id",r["act_id"]))} · {escape(r["act_id"])} {r["frames"]}</h2>')
        parts.append("<strong>" + escape(" · ".join(r["risks"])) + "</strong>")
        if r.get("comparison_strip"):
            link = r["continuity"]
            pair = " → ".join(f"{a} / {f}" for a, f in r["cut_pair"])
            parts.append(f'<p>来源镜 {escape(link["from_shot"])} 结果　｜　切前与切入 {escape(pair)}　｜　本镜结果</p>')
            parts.append(f'<img src="{escape(r["comparison_strip"])}">')
            for k, label in [("anchor", "参照"), ("baseline", "原状态"), ("trigger", "触发"),
                             ("result", "新状态"), ("camera_path", "运镜"), ("media", "素材分工")]:
                parts.append(f'<small>{label}</small> {escape(link[k])}　')
        if "burst" in r:
            parts.append(f'<p>接触点连续帧 {r["burst_frames"]}</p><img src="{escape(r["burst"])}">')
        for label, name in [("去字", "masked"), ("原图", "strip")]:
            parts.append(f'<small>{label}</small><img loading="lazy" src="{escape(r[name])}">')
        for label, name in [("计划", "action"), ("机制", "mechanism"), ("机位", "camera"),
                            ("预期后果", "consequence"), ("接镜", "handoff")]:
            parts.append(f'<p><small>{label}</small>　{escape(r.get(name) or "缺失")}</p>')
        parts.append("<p>" + escape(" · ".join(CARDS.get(key, ("请补对照基准",)))) + "</p>")
        if "strip" in card:
            picture = Path(benchmark.__file__).parent / card["strip"]
            data = base64.b64encode(picture.read_bytes()).decode("ascii")
            parts.append(f'<img src="data:image/jpeg;base64,{data}">')
        parts.append("</article>")
    write(out / "motion_review.html", "\n".join(parts))


def verify_release(root, mode=None):
    """A producer-writable receipt is only a prerequisite, never authority to dispatch."""
    import zipfile
    from tempfile import TemporaryDirectory

    from .bundler import audit_bundle, load_manifest
    from .independent import check, floors

    root = Path(root).resolve()
    record = require_review(root, mode)
    with TemporaryDirectory(prefix="maker-release-") as tmp:
        bundle = root
        if root.is_file():
            bundle = Path(tmp).resolve() / "unpacked"
            with zipfile.ZipFile(root) as archive:
                for name in archive.namelist():
                    if not (bundle / name).resolve().is_relative_to(bundle):
                        raise ValueError("非法压缩包路径")
                archive.extractall(bundle)
        if fingerprint(bundle) != record["review"].get("input"):
            raise ValueError("交接内容与复验表不一致")
        manifest = load_manifest(bundle)
        if manifest.render_mode != record["mode"]:
            raise ValueError("请按实际交接模式复验")
        out = Path(tmp) / "audit"
        audit = audit_bundle(bundle, stills_out_dir=out)
        _, errors = evaluate(manifest, audit, fingerprint(bundle), record["review"])
        if not errors:
            errors.extend(floors(manifest, audit["action_review"]["rows"])["errors"])
        if not errors:
            errors.extend(check(manifest, audit, out, enabled=True))
        if errors or fingerprint(root) != record["input"]:
            raise ValueError("交接前独立复核退回 " + " ".join(errors))
    return record
