"""Provider-independent director request and validated creative response."""

import hashlib
import json
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, model_serializer

from maker.contracts.director import (
    DirectorPlan,
    Sequence,
    SoundEvent,
    OverlayEvent,
    ReviewFinding,
    ms_to_frames,
)
from .benchmark import library
from .continuity import Continuity
from .routing import GenerationTask, resolve
from .io import load_director_input, _load_cues_file

ROOT = Path(__file__).parent
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Option(Record):
    approach: Text
    comprehension: Text
    authenticity: Text
    availability: Text
    cost: Text


class Decision(Record):
    chosen: Option
    rejected: Option
    rationale: Text
    fallback: Text


class MotionCue(Record):
    beat_id: Text
    frames: tuple[StrictInt, StrictInt, StrictInt]
    before: Text
    camera: Text
    sound: Text
    presenter: Text | None = None
    continuity: Continuity | None = None
    benchmark: Text | None = None
    mechanism: Text | None = None
    hold_reason: Text | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        for key in ("benchmark", "mechanism", "hold_reason", "continuity"):
            if data[key] is None:
                del data[key]
        return data


class Staging(Record):
    depth: Text
    gaze: Text
    axis: Text
    transition: Text
    hold_frames: int = Field(ge=0)
    motion: list[MotionCue] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        # Keep previously locked staging and its revision fingerprint intact.
        data = handler(self)
        if not self.motion:
            data.pop("motion", None)
        return data

    def check_motion(self, shot):
        beats = {b.beat_id: b for b in shot.beats}
        for cue in self.motion:
            beat = beats.get(cue.beat_id)
            a, b, c = cue.frames
            if (not beat or not beat.focus_target.strip() or not beat.state_change.strip()
                    or not shot.start_frame <= a < b < c < shot.end_frame
                    or not beat.start_frame <= b < beat.end_frame):
                raise ValueError(f"{shot.shot_id}: 动作三帧须在本镜内递增，中帧须在对应 Beat 内，焦点和结果不能为空")



class ContentLink(Record):
    beat_ids: list[Text] = Field(min_length=1)
    sentence_ids: list[Text] = Field(default_factory=list)
    depends_on: list[Text] = Field(default_factory=list)


class Response(Record):
    content_links: dict[str, ContentLink] = Field(default_factory=dict)
    gap_overlays: dict[str, Text] = Field(default_factory=dict)
    generation: dict[
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        GenerationTask,
    ] = Field(default_factory=dict)
    request_id: Text
    art_direction: Text
    deviations: dict[str, Text]
    concepts: dict[str, Decision]
    sequences: list[Sequence]
    staging: dict[str, Staging]
    sound_events: list[SoundEvent] = Field(min_length=1)
    overlays: list[OverlayEvent] = Field(default_factory=list)


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def prepare(path: Path, style=None, previous=None, feedback="", *, source=None):
    from maker.contracts.director import DirectorBriefInput

    brief = (
        DirectorBriefInput.model_validate(source["brief"])
        if source
        else load_director_input(path)
    )
    if style:
        brief.style_version = style
    books = {
        p.stem.rsplit("_", 1)[0] + "/" + p.stem.rsplit("_", 1)[1]: p
        for p in (ROOT / "visual_bibles").glob("*.md")
    }
    if brief.style_version not in books:
        raise ValueError(f"Unknown style {brief.style_version}")
    audio = brief.audio_timeline
    frames = (
        audio.total_frames
        if audio
        else ms_to_frames(brief.estimated_duration_ms, brief.fps)
    )
    data = brief.model_dump()
    sub = (
        None
        if source
        else json.loads(path.read_text(encoding="utf8")).get("subtitle_path")
    )
    if not audio and sub:
        data["estimated_cues"] = [
            c.model_dump()
            for c in _load_cues_file(path.parent / sub, brief.fps, is_estimated=True)
        ]
    handbook = books[brief.style_version].read_text(encoding="utf8")
    if brief.style_version != "cinematic_science/v1":
        handbook = (
            books["cinematic_science/v1"].read_text(encoding="utf8") + "\n\n" + handbook
        )
    request = dict(
        brief=data,
        total_frames=frames,
        feedback=feedback,
        instructions=(ROOT / "instructions.md").read_text(encoding="utf8"),
        handbook=handbook,
        benchmarks=library(),
        schema=Response.model_json_schema(),
        previous=previous,
    )
    if source:
        data["content"] = {k: v for k, v in source.items() if k != "brief"}
        request["instructions"] += (
            "\nCP 逐镜填写 content_links，引用上游 beat_ids、sentence_ids 和跨镜 depends_on，禁止猜测缺失引用。"
        )
    request["request_id"] = digest(request)
    return request


def compile_plan(request, raw):
    r = Response.model_validate(raw)
    if r.request_id != request["request_id"]:
        raise ValueError("Stale request_id")
    b = request["brief"]
    audio = b["audio_timeline"]
    prev = request["previous"]
    old = DirectorPlan.model_validate(prev["plan"]) if prev else None
    cues = audio["cues"] if audio else b.get("estimated_cues", [])
    if len({c["cue_id"] for c in cues}) != len(cues) or any(
        c["end_frame"] > request["total_frames"] for c in cues
    ):
        raise ValueError("Invalid subtitle timeline")
    locked = bool(audio and not any(c["is_estimated"] for c in cues))
    plan = DirectorPlan(
        plan_id=b["project_slug"] + "-director",
        project_slug=b["project_slug"],
        input_hash=digest(b),
        style_version=b["style_version"],
        fps=b["fps"],
        budget=b["budget"],
        total_frames=request["total_frames"],
        audio_timeline=audio,
        timing_mode="audio_locked" if locked else "estimated",
        revision=old.revision + 1 if old else 1,
        sequences=r.sequences,
        sound_events=r.sound_events,
        overlays=r.overlays,
    )
    shots = {s.shot_id: s for s in plan.iter_shots()}
    seqs = {s.sequence_id: s for s in plan.sequences}
    if (
        seqs.keys() != r.concepts.keys()
        or shots.keys() != r.staging.keys()
        or not r.deviations.keys() <= shots.keys()
    ):
        raise ValueError("Concept/staging/deviation IDs do not match timeline")
    if old:
        if (
            prev["brief"]["script"] != b["script"]
            or old.audio_timeline != plan.audio_timeline
            or old.fps != plan.fps
            or old.total_frames != plan.total_frames
            or prev["brief"].get("estimated_cues") != b.get("estimated_cues")
        ) and not (prev.get("lineage") and b.get("content", {}).get("sentences")):
            raise ValueError("Voiceover changed; retime separately")
        for seq in old.sequences:
            if seq.locked and seqs.get(seq.sequence_id) != seq:
                raise ValueError(f"Locked sequence {seq.sequence_id}")
            for shot in seq.shots:
                key = shot.shot_id
                if (seq.locked or shot.locked) and (
                    shots.get(key) != shot
                    or (
                        shot.task_id
                        and prev["response"].get("generation", {}).get(shot.task_id)
                        != r.model_dump(mode="json")["generation"].get(shot.task_id)
                    )
                    or prev["response"]["staging"][key] != r.staging[key].model_dump()
                ):
                    raise ValueError(f"Locked shot {key}")

        def visuals(draft):
            return [
                s.model_dump(
                    include={
                        "subject",
                        "camera_angle",
                        "shot_scale",
                        "light_direction",
                        "asset_id",
                        "visual_source",
                        "beats",
                        "start_frame",
                        "end_frame",
                    }
                )
                for s in draft.iter_shots()
            ]

        if (
            old.style_version != plan.style_version
            and visuals(old) == visuals(plan)
            and prev["response"]["staging"] == r.model_dump()["staging"]
        ):
            raise ValueError("Style change requires visual revision")
    for key, s in seqs.items():
        d = r.concepts[key]
        if d.chosen.approach == d.rejected.approach or not all(
            x.strip()
            for x in (s.known_info, s.new_discovery, s.claim_to_prove, s.emotion_curve)
        ):
            raise ValueError(f"{key}: incomplete narrative or duplicate approaches")
    plan.review_findings.append(
        ReviewFinding(
            finding_id="pending-media",
            severity="pending_human",
            owner_module="review",
            start_frame=0,
            end_frame=plan.total_frames,
            message="未观察静帧、动态画面与实际音轨",
            reverify_condition="核对素材、字幕、声音同步与衔接",
        )
    )
    starts = set()
    rhythm = []
    links = []
    last = None
    assets = {a["asset_id"]: a for a in b["available_assets"]}
    for key, s in shots.items():
        st = r.staging[key]
        st.check_motion(s)
        expected = [
            c["cue_id"]
            for c in cues
            if c["end_frame"] > s.start_frame and c["start_frame"] < s.end_frame
        ]
        if (
            expected != s.cue_ids
            or st.hold_frames > s.duration_frames
            or any(beat.end_frame > s.end_frame - st.hold_frames for beat in s.beats)
        ):
            raise ValueError(f"{key}: check cue_ids and hold_frames")
        if s.visual_source in ("primary_evidence", "existing_asset") and not s.asset_id:
            raise ValueError(f"{key}: missing inventory reference")
        if s.asset_id is not None and (
            s.asset_id not in assets
            or assets[s.asset_id]["authenticity_label"] != s.authenticity_label
        ):
            raise ValueError(f"{key}: asset or authenticity mismatch")
        if (
            s.review_status != "pending"
            or s.review_findings
            or s.visual_source == "tbd"
            or s.authenticity_label == "unclassified"
            or not s.beats
            or not all(
                x and x.strip()
                for x in (
                    s.subject,
                    s.shot_scale,
                    s.camera_angle,
                    s.light_direction,
                    s.continuity_group,
                    s.cut_motivation,
                    s.narration_delta,
                    s.visual_delta,
                )
            )
        ):
            raise ValueError(f"{key}: incomplete or pre-reviewed shot")
        for beat in s.beats:
            if (
                not beat.focus_target.strip()
                or not beat.state_change.strip()
                or not beat.action.strip()
            ):
                raise ValueError(f"{beat.beat_id}: missing action, focus or state")
            starts.add(beat.start_frame)
        rhythm.append(
            dict(
                shot_id=key,
                start=s.start_frame,
                end=s.end_frame,
                hold_from=s.end_frame - st.hold_frames,
                beats_per_second=round(len(s.beats) * plan.fps / s.duration_frames, 2),
            )
        )
        if last:
            changes = [
                k
                for k in ("subject", "light_direction")
                if getattr(last, k) != getattr(s, k)
            ]
            changes.extend(
                k
                for k in ("axis", "gaze")
                if getattr(r.staging[last.shot_id], k) != getattr(st, k)
            )
            repeat = (last.shot_scale, last.camera_angle) == (
                s.shot_scale,
                s.camera_angle,
            )
            links.append(
                dict(
                    left=last.shot_id,
                    right=key,
                    changes=changes,
                    repeat=repeat,
                    reason=st.transition,
                )
            )
            if repeat or (changes and last.continuity_group == s.continuity_group):
                plan.review_findings.insert(
                    0,
                    ReviewFinding(
                        finding_id=f"cut-{s.start_frame}",
                        severity="warning",
                        owner_module="continuity",
                        start_frame=s.start_frame,
                        end_frame=s.end_frame,
                        message=f"{key} 衔接变化 {changes}，重复构图风险 {repeat}",
                        reverify_condition="核对相邻帧与衔接理由，必要时调整机位",
                    ),
                )
        last = s
    plan.review_findings.sort(
        key=lambda item: (item.severity == "pending_human", item.start_frame)
    )
    for sound in plan.sound_events:
        if sound.kind == "sfx_sync" and sound.start_frame not in starts:
            raise ValueError(f"{sound.sound_id}: sync must start on beat")
    resolve(plan, b, r.generation)
    extra = {}
    if b.get("content", {}).get("sentences"):
        from maker.integration.lineage import for_plan, compare

        graph = for_plan(
            {**b["content"], "brief": b},
            plan,
            r.model_dump()["content_links"],
            r.staging,
        )
        extra["lineage"] = graph
        if prev and prev.get("lineage"):
            extra["impact"] = compare(prev["lineage"], graph)
            if extra["impact"]["lock_conflicts"]:
                raise ValueError(f"Locked content: {extra['impact']['lock_conflicts']}")
    return dict(
        **extra,
        brief=b,
        plan=plan.model_dump(),
        response=r.model_dump(
            mode="json", exclude={"sequences", "sound_events", "overlays"}
        ),
        rhythm=rhythm,
        links=links,
        feedback=request["feedback"],
        handbook=request["handbook"],
    )
