"""Local manual production handoff. No generation service is contacted."""

import json
from decimal import Decimal
from pathlib import Path

from maker.assets.service import sha256_file
from maker.contracts.director import DirectorPlan
from .core import Response, digest
from .routing import resolve, safe_path
from .workflow import write


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def local_file(root, rel):
    path = (root / safe_path(rel)).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Outside director folder: {rel}")
    return path


def card(job, art):
    t = job["spec"]
    lines = [
        f"# {job['id']} · {t['mode']}",
        f"{job['timing']} · {t['duration_seconds']} 秒 · 预计 USD {t['cost_usd']}",
        art,
        "## 生成提示",
        t["prompt"],
        "## 禁止项",
        t["avoid"],
        "## 参考顺序",
    ]
    for index, ref in enumerate(job["references"], 1):
        lines.append(
            f"{index}. {ref['rel_path']} · {ref['license_scope']} · {ref['authenticity_label']}"
        )
    if not job["references"]:
        lines.append("无需参考图")
    for use in job["uses"]:
        lines.extend(
            [
                f"## {use['shot_id']} [{use['start_frame']}, {use['end_frame']}) · {use['authenticity_label']}",
                use["narration"],
                use["camera"],
                use["action"],
                use["reason"],
            ]
        )
    lines.extend(
        [
            "## 验收",
            t["acceptance"],
            "按顺序使用参考，上游视频需先人工选帧。核对授权后再生成，保留原始文件。",
            f"交付至 incoming/{job['id']}/",
        ]
    )
    return "\n\n".join(lines)


def export_tasks(
    root: Path, select=None, take=None, *, preview=False, selection_only=False
):
    package = read(root / "storyboard.json")
    b = package["brief"]
    plan = DirectorPlan.model_validate(package["plan"])
    if digest(b) != plan.input_hash or plan.budget.model_dump() != b["budget"]:
        raise ValueError("Stale brief or budget")
    response = Response.model_validate(
        {
            **package["response"],
            **{
                k: package["plan"][k] for k in ("sequences", "sound_events", "overlays")
            },
        }
    )
    tasks = response.generation
    assets, groups = resolve(plan, b, tasks)
    if (select is None) != (take is None) or (
        select is not None and select not in groups
    ):
        raise ValueError("Supply --select TASK and --take incoming/TASK/file together")
    folder = local_file(root, "generation")
    if not preview:
        folder.mkdir(exist_ok=True)
    state = folder / "selections.json"
    choices = read(state) if state.exists() else {}
    cues = {
        c["cue_id"]: c["text"]
        for c in (b["audio_timeline"] or {}).get("cues", b.get("estimated_cues", []))
    }
    routes = {}
    for seq in plan.sequences:
        decision = response.concepts[seq.sequence_id]
        for s in seq.shots:
            routes[s.shot_id] = dict(
                shot_id=s.shot_id,
                start_frame=s.start_frame,
                end_frame=s.end_frame,
                source=s.visual_source,
                authenticity_label=s.authenticity_label,
                task_id=s.task_id,
                asset=assets[s.asset_id].model_dump() if s.asset_id else None,
                narration="".join(cues[k] for k in s.cue_ids) or s.narration_delta,
                camera=" · ".join(
                    [
                        s.subject,
                        s.shot_scale,
                        s.camera_angle,
                        s.light_direction,
                        response.staging[s.shot_id].depth,
                    ]
                ),
                action="；".join(
                    f"{beat.action} → {beat.state_change}" for beat in s.beats
                ),
                reason=decision.rationale,
                fallback=decision.fallback,
            )
    jobs = {}
    remaining = Decimal("0")
    for key, shots in groups.items():
        task = tasks[key]
        refs = []
        waiting = []
        for ref in task.references:
            if ref.startswith("task:"):
                upstream = jobs[ref[5:]]
                if upstream["status"] != "selected":
                    waiting.append(ref[5:])
                else:
                    refs.append(
                        dict(
                            **upstream["selection"],
                            license_scope="上游选片，需复核授权",
                            authenticity_label=upstream["uses"][0][
                                "authenticity_label"
                            ],
                        )
                    )
            else:
                refs.append(assets[ref].model_dump())
        uses = [routes[s.shot_id] for s in shots]
        spec = task.model_dump(mode="json")
        signature = digest(
            [
                task.model_dump(mode="json", exclude={"cost_usd"}),
                refs,
                uses,
                response.art_direction,
                plan.style_version,
                plan.fps,
            ]
        )
        history = choices.setdefault(key, {})
        if key == select:
            if waiting or Path(safe_path(take)).parts[:2] != ("incoming", key):
                raise ValueError(f"{key}: unresolved dependencies or incorrect inbox")
            path = local_file(root, take)
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"{key}: missing or empty take")
            history[signature] = dict(rel_path=take, sha256=sha256_file(path))
        choice = history.get(signature)
        status = "waiting" if waiting else "ready"
        if not waiting and choice:
            path = local_file(root, choice["rel_path"])
            status = (
                "selected"
                if path.is_file() and sha256_file(path) == choice["sha256"]
                else "recheck"
            )
        elif not waiting and history:
            status = "recheck"
        if status != "selected":
            remaining += task.cost_usd
        jobs[key] = dict(
            id=key,
            spec=spec,
            uses=uses,
            references=refs,
            waiting_for=waiting,
            status=status,
            selection=choice,
            timing=plan.timing_mode,
        )
    budget = plan.budget
    reserved = Decimal(str(budget.estimated_spend_usd))
    limit = Decimal(str(budget.generation_budget_usd))
    total = sum((task.cost_usd for task in tasks.values()), Decimal("0"))
    blocked = any(j["status"] != "selected" for j in jobs.values()) and (
        not budget.allow_diffusion or not limit or total + reserved > limit
    )
    if blocked:
        for job in jobs.values():
            if job["status"] == "ready":
                job["status"] = "blocked"
    report = dict(
        project=plan.project_slug,
        revision=plan.revision,
        fps=plan.fps,
        timing=plan.timing_mode,
        limit_usd=str(limit),
        reserved_usd=str(reserved),
        selected_usd=str(total - remaining),
        total_usd=str(total + reserved),
        pending_usd=str(remaining),
        blocked=blocked,
        evidence_gaps=b["evidence_gaps"],
        routes=routes,
        jobs=jobs,
    )
    if preview:
        return report
    if selection_only:
        if not select:
            raise ValueError("Selection required")
        write(state, choices)
        return report
    cards = local_file(root, "generation/cards")
    cards.mkdir(exist_ok=True)
    index = folder / "manifest.json"
    prior = read(index).get("card_hashes", {}) if index.exists() else {}
    active = {}
    for key, job in jobs.items():
        if job["status"] == "ready":
            path = cards / f"{key}.md"
            if path.exists() and prior.get(path.name) != sha256_file(path):
                raise ValueError(f"Save manually edited card elsewhere first: {path}")
    for key, job in jobs.items():
        if job["status"] == "ready":
            inbox = local_file(root, f"incoming/{key}")
            inbox.mkdir(parents=True, exist_ok=True)
            path = cards / f"{key}.md"
            write(path, card(job, response.art_direction))
            active[path.name] = sha256_file(path)
    for path in cards.glob("*.md"):
        if (
            path.name not in active
            and path.name in prior
            and sha256_file(path) == prior[path.name]
        ):
            path.unlink()
    report["card_hashes"] = active
    lines = [
        f"# {plan.project_slug} · 修订 {plan.revision} · {plan.timing_mode} · {plan.fps} fps",
        f"生成预算 USD {limit}，其他预留 {reserved}，已选 {total - remaining}，待生成 {remaining}。",
    ]
    if blocked:
        lines.append("暂停新任务。请检查扩散许可、预算和下列替代方案。")
    lines.extend(f"证据缺口 · {gap}" for gap in b["evidence_gaps"])
    for route in routes.values():
        lines.extend(
            [
                f"## {route['shot_id']} [{route['start_frame']}, {route['end_frame']}) · {route['source']} · {route['authenticity_label']}",
                route["camera"],
                route["action"],
                route["reason"],
            ]
        )
        if route["asset"]:
            a = route["asset"]
            lines.append(
                f"库存 {a['asset_id']} · {a['rel_path']} · {a['license_scope']}（文件与授权待核）"
            )
        if route["task_id"]:
            job = jobs[route["task_id"]]
            lines.append(
                f"共用任务 {job['id']} · {job['status']} · 整单 USD {job['spec']['cost_usd']}"
            )
            if job["waiting_for"]:
                lines.append("等待选片 " + ", ".join(job["waiting_for"]))
        lines.append("替代方案 · " + route["fallback"])
    write(folder / "production.md", "\n\n".join(lines))
    if select:
        write(state, choices)
    write(index, report)
    return report
