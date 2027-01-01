"""Carry director-selected global samples into the HTML action review."""
import json
from pathlib import Path

from maker.contracts.director import DirectorPlan
from .core import Staging, digest


def motion_sheet(package):
    plan = DirectorPlan.model_validate(package["plan"])
    rows = []
    unplanned = []
    for shot in plan.iter_shots():
        st = Staging.model_validate(package["response"]["staging"][shot.shot_id])
        st.check_motion(shot)
        beats = {b.beat_id: b for b in shot.beats}
        if not st.motion:
            unplanned.append(shot.shot_id)
        for cue in st.motion:
            beat = beats[cue.beat_id]
            rows.append(dict(
                shot_id=shot.shot_id, **cue.model_dump(mode="json"),
                **({"cut_frame": shot.start_frame} if cue.continuity else {}),
                focus=beat.focus_target, action=beat.action,
                consequence=beat.state_change, handoff=st.transition,
            ))
    return dict(project=plan.project_slug, revision=plan.revision, source=digest(package),
                timing=plan.timing_mode, fps=plan.fps, frames=plan.total_frames,
                unplanned=unplanned, samples=sorted(rows, key=lambda row: row["frames"][0]))


def local_actions(sheet, manifest):
    if sheet["timing"] != "audio_locked":
        raise ValueError("估时稿只能看动作计划，请先锁定配音")
    if not sheet["samples"]:
        raise ValueError("未指定动作帧，不能代填")
    if any(a.transition_in != "hard_cut" and a.transition_sec for a in manifest.acts[1:]):
        raise ValueError("重叠转场需单独核对幕内帧")
    ends = []
    start = 0
    for act in manifest.acts:
        ends.append((act.act_id, start, start + act.duration_frames))
        start += act.duration_frames
    if start != sheet["frames"] or manifest.fps != sheet["fps"]:
        raise ValueError("工单时长或原始帧率与导演版不一致")
    rows = []
    for row in sheet["samples"]:
        a, _, c = row["frames"]
        for act_id, start, end in ends:
            if start <= a and c < end:
                cut = row.get("cut_frame")
                if cut is not None and cut < start:
                    raise ValueError(f"{row['shot_id']} 跨镜取样须与切入点在同幕")
                rows.append({**row, **({"cut_frame": cut - start} if cut is not None else {}), "act_id": act_id,
                             "frames": [f - start for f in row["frames"]],
                             "global_frames": row["frames"]})
                break
        else:
            raise ValueError(f"{row['shot_id']} 动作跨幕，请分别标出两侧动作")
    return dict(source=sheet["source"], project=sheet["project"], revision=sheet["revision"],
                beats=rows)


def stage_actions(root: Path, bundle: Path):
    from maker.maker1.bundler import load_manifest
    sheet = motion_sheet(json.loads((root / "storyboard.json").read_text(encoding="utf8")))
    data = local_actions(sheet, load_manifest(bundle))
    if sheet["unplanned"]:
        data["unplanned"] = sheet["unplanned"]
    path = bundle / "actions.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf8")) == data:
            return path
        raise ValueError("已有不同版本的 actions.json，请在新工单中生成或先归档旧动作")
    with path.open("x", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    return path


def check_sheet(sheet):
    from .benchmark import problems
    issues = [f"{key} 没有动作或阅读安排" for key in sheet["unplanned"]]
    for row in sheet["samples"]:
        issues.extend(f"{row['shot_id']} {msg}" for msg in problems(row))
    from .continuity import link_errors
    issues.extend(link_errors(sheet["samples"]))
    if issues:
        raise ValueError("导演方案退回，修改 staging.motion 后重新导入\n" + "\n".join(issues))


def pilot_target(samples):
    """Prioritize a linked transformation over an isolated long hold."""
    def priority(row):
        return (bool(row.get("continuity")),
                row.get("benchmark") in {"trace", "investigate", "replay", "route"},
                row["frames"][-1] - row["frames"][0])
    return max(samples, key=priority, default=None)
