"""Input adapter (brief + subtitles) and partial retime / lock reconciliation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from maker.contracts.director import (
    AudioTimelineRef,
    Beat,
    BudgetSpec,
    DirectorBriefInput,
    DirectorPlan,
    InventoryAsset,
    OverlayEvent,
    RetimeConflict,
    RetimeResult,
    Sequence,
    Shot,
    SoundEvent,
    VoiceoverCue,
    ms_to_frames,
)

_SRT_TIME_RE = re.compile(
    r"^\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*$"
)


def _hms_ms_to_ms(h: str, m: str, s: str, ms: str) -> int:
    return ((int(h) * 3600) + (int(m) * 60) + int(s)) * 1000 + int(ms)


def parse_srt_cues(srt_text: str, fps: int, *, is_estimated: bool = False) -> list[VoiceoverCue]:
    """Parse standard SRT text into frame-aligned VoiceoverCue objects."""
    blocks = re.split(r"\r?\n\s*\r?\n", srt_text.strip())
    cues: list[VoiceoverCue] = []
    idx = 0
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        # Optional numeric index line
        time_line_idx = 0
        if lines[0].isdigit() and len(lines) >= 2:
            time_line_idx = 1
        match = _SRT_TIME_RE.match(lines[time_line_idx])
        if not match:
            raise ValueError(f"Invalid SRT timing line: '{lines[time_line_idx]}'")
        start_ms = _hms_ms_to_ms(*match.groups()[:4])
        end_ms = _hms_ms_to_ms(*match.groups()[4:])
        text = " ".join(lines[time_line_idx + 1 :]).strip()
        if not text:
            raise ValueError(f"Empty SRT subtitle text at timing '{lines[time_line_idx]}'")
        idx += 1
        start_frame = ms_to_frames(start_ms, fps)
        end_frame = max(start_frame + 1, ms_to_frames(end_ms, fps))
        cues.append(
            VoiceoverCue(
                cue_id=f"cue_{idx:03d}",
                start_ms=start_ms,
                end_ms=end_ms,
                start_frame=start_frame,
                end_frame=end_frame,
                text=text,
                is_estimated=is_estimated,
            )
        )
    return cues


def estimate_script_duration_ms(script: str, chars_per_sec: float = 4.5) -> int:
    """Estimate spoken duration in ms when no audio timeline is available."""
    cleaned = re.sub(r"\s+", "", script)
    if not cleaned:
        return 3000
    est_ms = int(round((len(cleaned) / chars_per_sec) * 1000))
    return max(3000, est_ms)


def _load_cues_file(subtitle_file: Path, fps: int, *, is_estimated: bool) -> list[VoiceoverCue]:
    suffix = subtitle_file.suffix.lower()
    raw = subtitle_file.read_text(encoding="utf-8")
    if suffix == ".srt":
        return parse_srt_cues(raw, fps, is_estimated=is_estimated)
    if suffix == ".json":
        payload = json.loads(raw)
        if not isinstance(payload, list):
            raise ValueError(f"JSON subtitle file '{subtitle_file}' must contain a list of cues")
        cues: list[VoiceoverCue] = []
        for idx, item in enumerate(payload, start=1):
            start_ms = int(item["start_ms"])
            end_ms = int(item["end_ms"])
            start_frame = int(item.get("start_frame", ms_to_frames(start_ms, fps)))
            end_frame = int(item.get("end_frame", max(start_frame + 1, ms_to_frames(end_ms, fps))))
            cues.append(
                VoiceoverCue(
                    cue_id=str(item.get("cue_id", f"cue_{idx:03d}")),
                    start_ms=start_ms,
                    end_ms=end_ms,
                    start_frame=start_frame,
                    end_frame=end_frame,
                    text=str(item["text"]),
                    is_estimated=bool(item.get("is_estimated", is_estimated)),
                )
            )
        return cues
    raise ValueError(f"Unsupported subtitle format '{suffix}' for '{subtitle_file}'")


def load_director_input(brief_path: Path | str, *, verified_audio: dict | None = None, media_root: Path | None = None) -> DirectorBriefInput:
    """Load and validate a DirectorBriefInput from a brief JSON file and optional subtitles."""
    path = Path(brief_path)
    if not path.is_file():
        raise FileNotFoundError(f"Director brief file not found: {path}")

    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if verified_audio is not None:
        for field in ("audio_path", "audio_duration_ms", "audio_sha256", "subtitle_path"):
            data.pop(field, None)
            if field in verified_audio:
                data[field] = verified_audio[field]
    fps = int(data.get("fps", 30))

    subtitle_rel = data.get("subtitle_path")
    audio_path = data.get("audio_path")
    audio_duration_ms = data.get("audio_duration_ms")
    audio_sha256 = data.get("audio_sha256")

    is_audio_locked = audio_duration_ms is not None
    cues: list[VoiceoverCue] = []
    if subtitle_rel:
        sub_path = (media_root or path.parent) / subtitle_rel
        if not sub_path.is_file():
            raise FileNotFoundError(f"Subtitle file not found: {sub_path}")
        cues = _load_cues_file(sub_path, fps, is_estimated=not is_audio_locked)

    audio_timeline: AudioTimelineRef | None = None
    estimated_duration_ms: int | None = data.get("estimated_duration_ms")

    if is_audio_locked:
        duration_ms = int(audio_duration_ms)
        total_frames = ms_to_frames(duration_ms, fps)
        audio_timeline = AudioTimelineRef(
            audio_path=audio_path,
            audio_sha256=audio_sha256,
            duration_ms=duration_ms,
            total_frames=total_frames,
            cues=cues,
        )
    else:
        if estimated_duration_ms is None:
            if cues:
                estimated_duration_ms = max(c.end_ms for c in cues)
            else:
                estimated_duration_ms = estimate_script_duration_ms(str(data.get("script", "")))

    budget_raw = data.get("budget") or {}
    budget = BudgetSpec(
        generation_budget_usd=float(budget_raw.get("generation_budget_usd", 0.0)),
        allow_diffusion=bool(budget_raw.get("allow_diffusion", False)),
        estimated_spend_usd=float(budget_raw.get("estimated_spend_usd", 0.0)),
    )

    assets = [InventoryAsset(**item) for item in data.get("available_assets", [])]

    return DirectorBriefInput(
        project_slug=str(data["project_slug"]),
        title=str(data["title"]),
        brief=str(data["brief"]),
        audience=str(data.get("audience", "")),
        script=str(data["script"]),
        style_version=str(data.get("style_version", "cinematic_science/v1")),
        fps=fps,
        budget=budget,
        audio_timeline=audio_timeline,
        estimated_duration_ms=estimated_duration_ms,
        available_assets=assets,
        evidence_gaps=[str(g) for g in data.get("evidence_gaps", [])],
    )


def _shift_beats(beats: list[Beat], old_start: int, new_start: int, new_end: int) -> list[Beat]:
    """Shift and clamp beats to stay valid inside [new_start, new_end)."""
    if not beats:
        return []
    shifted: list[Beat] = []
    offset = new_start - old_start
    prev_end = new_start
    for beat in sorted(beats, key=lambda b: (b.start_frame, b.end_frame)):
        b_start = max(prev_end, beat.start_frame + offset)
        b_end = min(new_end, beat.end_frame + offset)
        if b_start >= new_end:
            break
        if b_end <= b_start:
            b_end = min(new_end, b_start + 1)
        if b_end <= b_start:
            break
        shifted.append(
            beat.model_copy(update={"start_frame": b_start, "end_frame": b_end})
        )
        prev_end = b_end
    return shifted


def retime_director_plan(
    plan: DirectorPlan,
    new_audio: AudioTimelineRef,
    *,
    new_input_hash: str | None = None,
) -> RetimeResult:
    """Partially retime a plan after voiceover/subtitle updates.

    - Recalculates affected shot durations when referenced cues change.
    - Reuses unchanged shots (preserving asset_id / task_id).
    - Preserves manually locked shots' duration and assets, emitting RetimeConflict
      records when the new audio conflicts with a manual lock.
    """
    old_cues = {c.cue_id: c for c in (plan.audio_timeline.cues if plan.audio_timeline else [])}
    new_cues = {c.cue_id: c for c in new_audio.cues}

    reused_shot_ids: list[str] = []
    updated_shot_ids: list[str] = []
    preserved_locked_shot_ids: list[str] = []
    conflicts: list[RetimeConflict] = []

    ordered_seqs = sorted(plan.sequences, key=lambda s: s.start_frame)
    # First pass: determine target duration for every shot.
    shot_targets: list[tuple[str, Shot, int, bool, bool]] = []
    # tuple: (seq_id, old_shot, target_duration, cue_changed, is_locked)

    for seq in ordered_seqs:
        for shot in sorted(seq.shots, key=lambda sh: sh.start_frame):
            old_dur = shot.duration_frames
            cue_changed = False
            proposed_dur = old_dur

            if shot.cue_ids:
                old_overlap_total = 0
                new_overlap_total = 0
                for cid in shot.cue_ids:
                    oc = old_cues.get(cid)
                    nc = new_cues.get(cid)
                    if oc is None or nc is None:
                        cue_changed = True
                        continue
                    if (oc.end_frame - oc.start_frame) != (nc.end_frame - nc.start_frame) or oc.text != nc.text:
                        cue_changed = True
                    # Portion of old cue overlapped by this shot
                    ov_start = max(shot.start_frame, oc.start_frame)
                    ov_end = min(shot.end_frame, oc.end_frame)
                    ov_len = max(0, ov_end - ov_start)
                    old_cue_len = max(1, oc.end_frame - oc.start_frame)
                    ratio = ov_len / old_cue_len
                    old_overlap_total += ov_len
                    new_overlap_total += int(round((nc.end_frame - nc.start_frame) * ratio))

                if cue_changed and old_overlap_total > 0 and new_overlap_total > 0:
                    delta = new_overlap_total - old_overlap_total
                    proposed_dur = max(1, old_dur + delta)

            if shot.locked:
                preserved_locked_shot_ids.append(shot.shot_id)
                target_dur = old_dur
                if cue_changed:
                    conflicts.append(
                        RetimeConflict(
                            shot_id=shot.shot_id,
                            reason="Referenced cues changed duration or text while shot is manually locked",
                            lock_reason=shot.lock_reason,
                            old_start_frame=shot.start_frame,
                            old_end_frame=shot.end_frame,
                            proposed_start_frame=shot.start_frame,
                            proposed_end_frame=shot.start_frame + proposed_dur,
                        )
                    )
            else:
                target_dur = proposed_dur
                if cue_changed:
                    updated_shot_ids.append(shot.shot_id)
                else:
                    reused_shot_ids.append(shot.shot_id)

            shot_targets.append((seq.sequence_id, shot, target_dur, cue_changed, shot.locked))

    # Reconcile total duration against new_audio.total_frames on the last unlocked shot.
    planned_total = sum(item[2] for item in shot_targets)
    diff = new_audio.total_frames - planned_total
    if diff != 0:
        adjusted = False
        for i in range(len(shot_targets) - 1, -1, -1):
            seq_id, shot, dur, cue_changed, is_locked = shot_targets[i]
            if not is_locked and dur + diff >= 1:
                shot_targets[i] = (seq_id, shot, dur + diff, True, False)
                if shot.shot_id in reused_shot_ids:
                    reused_shot_ids.remove(shot.shot_id)
                if shot.shot_id not in updated_shot_ids:
                    updated_shot_ids.append(shot.shot_id)
                adjusted = True
                break
        if not adjusted:
            # All shots are locked or cannot absorb diff; adjust last shot and record conflict.
            seq_id, shot, dur, cue_changed, is_locked = shot_targets[-1]
            new_dur = max(1, dur + diff)
            shot_targets[-1] = (seq_id, shot, new_dur, True, is_locked)
            conflicts.append(
                RetimeConflict(
                    shot_id=shot.shot_id,
                    reason="Cannot reconcile new audio total_frames without resizing a locked shot",
                    lock_reason=shot.lock_reason,
                    old_start_frame=shot.start_frame,
                    old_end_frame=shot.end_frame,
                    proposed_start_frame=shot.start_frame,
                    proposed_end_frame=shot.start_frame + new_dur,
                )
            )

    # Second pass: assign contiguous [start_frame, end_frame) and rebuild sequences.
    cursor = 0
    seq_shots_map: dict[str, list[Shot]] = {seq.sequence_id: [] for seq in ordered_seqs}

    for seq_id, old_shot, dur, _cue_changed, _is_locked in shot_targets:
        new_start = cursor
        new_end = cursor + dur
        cursor = new_end

        # Keep only cue_ids that exist in new_audio and intersect [new_start, new_end)
        valid_cue_ids = [
            cid
            for cid in old_shot.cue_ids
            if cid in new_cues
            and new_cues[cid].start_frame < new_end
            and new_cues[cid].end_frame > new_start
        ]
        new_beats = _shift_beats(old_shot.beats, old_shot.start_frame, new_start, new_end)
        updated_shot = old_shot.model_copy(
            update={
                "start_frame": new_start,
                "end_frame": new_end,
                "cue_ids": valid_cue_ids,
                "beats": new_beats,
            }
        )
        seq_shots_map[seq_id].append(updated_shot)

    new_sequences: list[Sequence] = []
    for seq in ordered_seqs:
        shots = seq_shots_map[seq.sequence_id]
        new_sequences.append(
            seq.model_copy(
                update={
                    "start_frame": shots[0].start_frame,
                    "end_frame": shots[-1].end_frame,
                    "shots": shots,
                }
            )
        )

    # Clamp overlays & sound events to new_audio.total_frames
    new_overlays: list[OverlayEvent] = []
    for ov in plan.overlays:
        if ov.start_frame < new_audio.total_frames:
            new_overlays.append(
                ov.model_copy(update={"end_frame": min(ov.end_frame, new_audio.total_frames)})
            )

    new_sounds: list[SoundEvent] = []
    for snd in plan.sound_events:
        if snd.start_frame < new_audio.total_frames:
            new_sounds.append(
                snd.model_copy(update={"end_frame": min(snd.end_frame, new_audio.total_frames)})
            )

    new_plan = plan.model_copy(
        update={
            "revision": plan.revision + 1,
            "input_hash": new_input_hash or plan.input_hash,
            "timing_mode": "audio_locked",
            "total_frames": new_audio.total_frames,
            "audio_timeline": new_audio,
            "sequences": new_sequences,
            "overlays": new_overlays,
            "sound_events": new_sounds,
        }
    )
    # Re-validate the rebuilt plan through Pydantic
    validated_plan = DirectorPlan.model_validate(new_plan.model_dump())

    return RetimeResult(
        plan=validated_plan,
        reused_shot_ids=reused_shot_ids,
        updated_shot_ids=updated_shot_ids,
        preserved_locked_shot_ids=preserved_locked_shot_ids,
        conflicts=conflicts,
    )
