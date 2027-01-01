"""Offline storyboard inspection, revision-bound decisions and export gating."""

import json
import base64
from decimal import Decimal
from pathlib import Path
from datetime import datetime, timezone

from libs.media_kit import (
    check_shot_variation,
    score_slideshow_risk,
    validate_timeline_cuts,
)

from maker.contracts.director import DirectorPlan, ReviewFinding
from .core import compile_plan, digest
from .export import export_tasks, read, local_file
from .workflow import write


def cut_checks(shots, assets, fps):
    # Relative shot durations, not decoder in/out points.
    cuts = [
        dict(
            source=s.asset_id or s.task_id or s.shot_id,
            in_sec=0,
            out_sec=s.duration_frames / fps,
            media_type="image"
            if assets.get(s.asset_id, {}).get("kind") in ("document_scan", "image")
            or s.visual_source == "typography"
            else "video",
            shot_type=s.shot_scale,
        )
        for s in shots
    ]
    return (
        validate_timeline_cuts(cuts),
        check_shot_variation(cuts),
        score_slideshow_risk(cuts),
    )


def inspect(root, pkg):
    p = DirectorPlan.model_validate(pkg["plan"])
    b = pkg["brief"]
    shots = p.iter_shots()
    findings = []

    def flag(key, level, module, msg, fix, span=None):
        findings.append(
            ReviewFinding(
                finding_id=key,
                severity=level,
                owner_module=module,
                message=msg,
                reverify_condition=fix,
                start_frame=span.start_frame if span else 0,
                end_frame=span.end_frame if span else p.total_frames,
            ).model_dump()
        )

    if (
        p.timing_mode != "audio_locked"
        or not p.audio_timeline
        or any(c.is_estimated for c in p.audio_timeline.cues)
    ):
        flag(
            "timing",
            "error",
            "sound",
            "估时稿，正式导出需要锁定音轨",
            "绑定经校验的配音时间轴并重排受影响镜头",
        )
    assets = {a["asset_id"]: a for a in b["available_assets"]}
    by_id = {o.overlay_id: o for o in p.overlays}
    mappings = pkg["response"].get("gap_overlays", {})
    for i, gap in enumerate(b["evidence_gaps"], 1):
        ref = mappings.get(str(i))
        overlay = by_id.get(ref)
        ok = overlay and any(
            word in overlay.content
            for word in (
                "未知",
                "缺失",
                "不详",
                "未证实",
                "无法确认",
                "待考",
                "无从考证",
                "不明",
                "unknown",
            )
        )
        flag(
            f"gap-{i}",
            "pending_human" if ok else "error",
            "narrative",
            gap,
            "对照原件复核标注与证据范围"
            if ok
            else "在对应镜头标明未知并更新 gap_overlays",
            overlay or next((s for s in shots if s.shot_id == ref), None),
        )
    for s in shots:
        a = assets.get(s.asset_id)
        if (
            s.visual_source
            in ("primary_evidence", "existing_asset", "licensed_footage")
            and not a
        ):
            flag(
                f"source-{s.start_frame}",
                "error",
                "routing",
                f"{s.shot_id} 缺来源",
                "补库存与授权，或改用明确标注的替代方案",
                s,
            )
        if (
            s.visual_source == "primary_evidence"
            and a
            and a["license_scope"] == "fictional_test_fixture"
        ):
            flag(
                f"fiction-{s.start_frame}",
                "pending_human",
                "routing",
                "虚构测试扫描件，不得作为史实",
                "核对虚构标记与出处",
                s,
            )
    for seq in p.sequences:
        if not any(pkg["response"]["staging"].get(s.shot_id, {}).get("motion") for s in seq.shots):
            flag(f"sample-{seq.start_frame}", "warning", "shots",
                 f"{seq.sequence_id} 缺少可回看的关键动作",
                 "在 staging.motion 标出动作前、触发、结果三帧。静止证据镜可记录保留原因", seq)
        beats = [beat for shot in seq.shots for beat in shot.beats]
        if (len(seq.shots) >= 3 and beats
                and len({beat.state_change.strip() for beat in beats}) == 1
                and all(beat.action.strip() == beat.focus_target.strip() for beat in beats)):
            flag(
                f"motion-{seq.start_frame}", "warning", "shots",
                f"{seq.sequence_id} 的 {len(seq.shots)} 镜共用同一结果，动作与焦点逐条雷同",
                "选一个能跨镜追踪的物体，分镜写清触发、运动、受阻或落定后的可见变化，静音复验",
                seq,
            )
    if (all(s.visual_source == "diagram" and not s.asset_id for s in shots)
            and any(a["kind"] == "image" for a in assets.values())):
        flag(
            "unmapped-images", "warning", "routing",
            "库存有图片，全片仅登记为无素材图解",
            "核对实际用图的镜号和素材 ID，说明图中动作如何接入下一镜。纯图解可说明未用图理由",
        )
    if all(s.visual_source == "typography" for s in shots):
        flag(
            "titles",
            "warning",
            "concepts",
            "整段只有文字",
            "用连续动作或原件细节解释关键关系",
        )
    cuts, variation, slides = cut_checks(shots, assets, p.fps)
    if not cuts["ok"]:
        flag("cuts", "error", "shots", str(cuts["errors"]), "复核镜头时长和切点")
    if not variation["ok"]:
        flag(
            "scale",
            "warning",
            "continuity",
            "连续同景别，核对观察重点是否变化",
            "改变观察距离或说明保留长镜的理由",
        )
    if slides["warnings"]:
        flag(
            "slides",
            "warning",
            "shots",
            "静态来源占比较高，尚未观察动效",
            "检查图解状态变化或原件细读的必要性",
        )
    try:
        # Recompute rather than trusting derived fields edited after direct.
        raw = {
            **pkg["response"],
            **{k: pkg["plan"][k] for k in ("sequences", "overlays", "sound_events")},
        }
        fresh = compile_plan(
            dict(
                brief=b,
                request_id=raw["request_id"],
                previous=None,
                total_frames=p.total_frames,
                feedback="",
                handbook=pkg["handbook"],
            ),
            raw,
        )
        if fresh.get("lineage") != pkg.get("lineage"):
            raise ValueError("Stale CP lineage")
        for key in (
            "project_slug",
            "fps",
            "style_version",
            "audio_timeline",
            "timing_mode",
        ):
            if fresh["plan"][key] != pkg["plan"][key]:
                raise ValueError(f"brief mismatch: {key}")
        findings.extend(fresh["plan"]["review_findings"])
        budget = export_tasks(root, preview=True)
        if budget["blocked"] or Decimal(budget["total_usd"]) > Decimal(
            budget["limit_usd"]
        ):
            for s in shots:
                if s.task_id:
                    flag(
                        f"budget-{s.start_frame}",
                        "error",
                        "routing",
                        f"{s.task_id} 生成受限，合计 USD {budget['total_usd']} / {budget['limit_usd']}",
                        budget["routes"][s.shot_id]["fallback"],
                        s,
                    )
    except (ValueError, KeyError) as exc:
        flag(
            "contract",
            "error",
            "routing",
            str(exc),
            "修正导演响应后重新运行 direct",
            next((s for s in shots if str(exc).startswith(s.shot_id + ":")), None),
        )
        budget = None
    return findings, budget


def review(root: Path, decisions=None, assets=None):
    pkg = read(root / "storyboard.json")
    last_report = root / "review.json"
    if (
        assets is None
        and last_report.exists()
        and read(last_report).get("checked_assets")
    ):
        raise ValueError(
            "Repeat --assets with the original inventory directory to recheck files"
        )
    previews = {}
    missing = []
    if assets:
        for asset in pkg["brief"]["available_assets"]:
            if asset["kind"] not in ("image", "document_scan"):
                continue
            path = local_file(assets, asset["rel_path"])
            if (
                path.is_file()
                and path.stat().st_size < 2_000_000
                and path.suffix.lower() in (".png", ".jpg", ".jpeg")
            ):
                mime = "png" if path.suffix.lower() == ".png" else "jpeg"
                previews[asset["asset_id"]] = (
                    f"data:image/{mime};base64,"
                    + base64.b64encode(path.read_bytes()).decode()
                )
            elif not path.is_file():
                missing.append(asset["asset_id"])

    ledger = root / "review_history.json"
    history = read(ledger) if ledger.exists() else []
    try:
        findings, budget = inspect(root, pkg)
    except (ValueError, KeyError, TypeError) as exc:
        findings = [
            dict(
                finding_id="schema",
                severity="error",
                owner_module="shots",
                message=str(exc),
                start_frame=0,
                end_frame=pkg.get("plan", {}).get("total_frames", 1),
                reverify_condition="修正时间轴或结构后重新提交",
            )
        ]
        budget = None
    p = pkg["plan"]
    shots = {s["shot_id"]: s for seq in p.get("sequences", []) for s in seq["shots"]}
    for key, s in shots.items():
        if s.get("asset_id") in missing:
            findings.append(
                dict(
                    finding_id="missing-" + key,
                    severity="error",
                    owner_module="routing",
                    message=key + " 缺少原文件",
                    start_frame=s["start_frame"],
                    end_frame=s["end_frame"],
                    reverify_condition="补齐文件并复核出处",
                )
            )
    if not assets and any(
        s.get("visual_source") == "primary_evidence" for s in shots.values()
    ):
        findings.append(
            dict(
                finding_id="originals",
                severity="pending_human",
                owner_module="routing",
                message="仅检查库存清单，未核对原件文件",
                start_frame=0,
                end_frame=p["total_frames"],
                reverify_condition="使用 --assets 指定原件根目录并检查原件",
            )
        )
    stamp = digest([pkg, previews, missing, findings, budget])
    warnings = {f["finding_id"] for f in findings if f["severity"] == "warning"}
    # A batch still needs a fresh page. Once imported, CP warnings follow only
    # the covered renders and evidence. Legacy/global warnings retain their stamp.
    scopes = {}
    graph = pkg.get("lineage")
    if graph:
        for f in findings:
            if f["finding_id"] not in warnings:
                continue
            refs = []
            for key, shot in shots.items():
                if (
                    shot["start_frame"] < f["end_frame"]
                    and f["start_frame"] < shot["end_frame"]
                ):
                    asset = shot.get("asset_id")
                    refs.append(
                        [
                            key,
                            graph["nodes"]["render:" + key]["sha256"],
                            previews.get(asset),
                            asset in missing,
                        ]
                    )
            if refs:
                scopes[f["finding_id"]] = digest([graph["project_id"], f, refs])
    pending = {}
    kept = {}
    for event in history:
        target = event["target"]
        if event["action"] == "return":
            pending[target] = event
        elif event["action"] == "verify":
            pending.pop(target, None)
        elif event["stamp"] == stamp or (
            target in scopes and event.get("scope_digest") == scopes[target]
        ):
            kept[target] = event["reason"]
    if decisions:
        batch = read(decisions)
        if batch["stamp"] != stamp or batch["history_id"] != digest(history):
            raise ValueError("Stale review; refresh review.html")
        for item in batch["actions"]:
            action, target, reason = (
                item["action"],
                item["target"],
                item["reason"].strip(),
            )
            if not reason:
                raise ValueError("Review reason required")
            event = dict(
                action=action,
                target=target,
                reason=reason,
                stamp=stamp,
                revision=p["revision"],
                at=datetime.now(timezone.utc).isoformat(),
            )
            if action == "keep" and target in warnings:
                if target in scopes:
                    event["scope_digest"] = scopes[target]
                kept[target] = reason
            elif action == "return" and target in shots:
                event["shot"] = shots[target]
                event["staging"] = pkg["response"]["staging"].get(target)
                pending[target] = event
            elif (
                action == "verify"
                and target in pending
                and pending[target]["stamp"] != stamp
                and p["revision"] > pending[target]["revision"]
            ):
                if any(
                    f["severity"] == "error" and f["finding_id"] != "timing"
                    for f in findings
                ):
                    raise ValueError("Resolve technical errors before verification")
                if pending[target]["shot"] == shots.get(target) and pending[target].get(
                    "staging"
                ) == pkg["response"]["staging"].get(target):
                    raise ValueError(
                        "Returned shot unchanged; revise before verification"
                    )
                pending.pop(target)
            else:
                raise ValueError(f"Invalid action or unrevised shot: {action} {target}")
            history.append(event)
        write(ledger, history)
    for key, event in pending.items():
        shot = shots.get(key, event["shot"])
        findings.append(
            dict(
                finding_id="return-" + key,
                start_frame=shot["start_frame"],
                end_frame=shot["end_frame"],
                owner_module="shots",
                severity="error",
                message=key + " 已退回 · " + event["reason"],
                reverify_condition="修订后逐镜复验并记录理由",
            )
        )
    for f in findings:
        if f["severity"] == "warning":
            f["kept"] = kept.get(f["finding_id"])
    errors = [f["finding_id"] for f in findings if f["severity"] == "error"]
    report = dict(
        stamp=stamp,
        checked_assets=assets is not None,
        revision=p["revision"],
        history_id=digest(history),
        findings=findings,
        errors=errors,
        pending=list(pending),
        budget=budget,
    )
    write(root / "review.json", report)
    template = Path(__file__).with_name("review.html").read_text(encoding="utf8")
    payload = json.dumps(
        dict(pkg=pkg, report=report, history=history, previews=previews),
        ensure_ascii=False,
    ).replace("<", "\\u003c")
    write(root / "review.html", template.replace("__DATA__", payload))
    return report
