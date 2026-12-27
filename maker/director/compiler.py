"""Compile explicitly selected shots into one or more video-backed acts."""

from pathlib import Path
from typing import Literal
import shutil

from pydantic import BaseModel, Field

from maker.assets.footage import scan
from maker.director.export import read, local_file
from maker.director.workflow import write
from maker.protocol.media import sha256
from maker.protocol.render_bundle import (
    ActRenderSpec,
    RenderManifest,
    ThreeQualitySpec,
    VideoClipSpec,
    SubtitleCueSpec,
)
from maker.maker1.bundler import is_three_act, validate_bundle_files
from maker.renderers.three_runtime import (
    BUNDLE_VENDOR_REL,
    ensure_three_vendor_in_bundle,
)


class Cut(BaseModel, extra="forbid"):
    shot_id: str = Field(min_length=1)
    task_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    asset_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    source_in_ms: int = Field(ge=0, strict=True)
    duration_frames: int = Field(gt=0, strict=True)
    fit: Literal["crop", "pad"]
    approved: bool = False


class EditAct(BaseModel, extra="forbid"):
    act_id: str
    html_path: str
    renderer: Literal["auto", "html2d", "three"] = "auto"
    webgl: bool | None = None
    three_quality: ThreeQualitySpec | None = None
    extra_assets: list[str] = Field(default_factory=list)
    props: dict = Field(default_factory=dict)
    cuts: list[Cut] = Field(min_length=1)


class Edit(BaseModel, extra="forbid"):
    job_slug: str
    fps: int = Field(gt=0, le=120)
    master_audio_path: str
    subtitles: list[SubtitleCueSpec] = Field(default_factory=list)
    acts: list[EditAct] = Field(min_length=1)


def compile_edit(root: Path, *, mode="preview", inventory_root=None):
    edit = Edit.model_validate(read(root / "edit.json"))
    inventory = scan(root)
    plan = None
    jobs = {}
    if (root / "storyboard.json").exists():
        from .review import review

        checks = review(root, assets=inventory_root)
        if checks["errors"]:
            raise ValueError(f"Review blocked: {checks['errors']}")
        plan = read(root / "storyboard.json")["plan"]
        jobs = checks["budget"]["jobs"]
        if edit.fps != plan["fps"]:
            raise ValueError("Timeline FPS mismatch")
    actual = []
    assets = {}
    acts = []
    for act in edit.acts:
        clips = []
        for cut in act.cuts:
            key = cut.shot_id
            if mode == "final" and not cut.approved:
                raise ValueError(f"{key}: not approved")
            selected = cut.asset_sha256
            job = jobs.get(cut.task_id)
            if job:
                if job["status"] != "selected":
                    raise ValueError(f"{key}: select or recheck {cut.task_id}")
                locked = job["selection"]["sha256"]
                if selected and selected != locked:
                    raise ValueError(f"{key}: selection conflict")
                selected = locked
            take = inventory["takes"].get(selected)
            files = (
                [f for f in take["paths"] if f.split("/")[1] == cut.task_id]
                if take
                else []
            )
            if not files:
                raise ValueError(
                    f"{key}: missing explicit selection for {cut.task_id}, see takes.json"
                )
            available = round(
                (take["duration_ms"] - cut.source_in_ms) * edit.fps / 1000
            )
            if available < cut.duration_frames:
                raise ValueError(
                    f"{key}: short by {cut.duration_frames - max(0, available)} frames"
                )
            rel = f"media/{selected}{take['extension']}"
            assets[rel] = files[0]
            clips.append(
                VideoClipSpec(
                    media_path=rel,
                    source_in_ms=cut.source_in_ms,
                    duration_frames=cut.duration_frames,
                    fit=cut.fit,
                )
            )
            actual.append((key, cut.task_id, cut.duration_frames))
        acts.append(
            ActRenderSpec(
                act_id=act.act_id,
                mode="hybrid_overlay",
                renderer=act.renderer,
                webgl=act.webgl,
                three_quality=act.three_quality,
                video_clips=clips,
                html_path=act.html_path,
                extra_assets=act.extra_assets,
                duration_frames=sum(c.duration_frames for c in clips),
                props=act.props,
                transition_in="hard_cut",
                transition_sec=0,
            )
        )
    if len({s[0] for s in actual}) != len(actual):
        raise ValueError("Duplicate shot ID")
    if plan:
        expected = [
            (
                s["shot_id"],
                s["task_id"] or s["asset_id"],
                s["end_frame"] - s["start_frame"],
            )
            for seq in plan["sequences"]
            for s in seq["shots"]
        ]
        if actual != expected:
            raise ValueError("Edit differs from storyboard")
    manifest = RenderManifest(
        schema_version=2,
        project_name=edit.job_slug,
        job_slug=edit.job_slug,
        fps=edit.fps,
        acts=acts,
        render_mode=mode,
        audio=dict(master_audio_path=edit.master_audio_path),
        color_grade=dict(enabled=False),
        subtitles=edit.subtitles
        if not plan
        else [
            dict(
                start_sec=c["start_ms"] / 1000,
                end_sec=c["end_ms"] / 1000,
                text=c["text"],
            )
            for c in (plan["audio_timeline"]["cues"] if plan else [])
        ],
    )
    dest = local_file(root, "bundles/" + manifest.job_slug)
    files = {a.html_path: a.html_path for a in acts}
    for a in acts:
        for rel in a.extra_assets:
            if rel != BUNDLE_VENDOR_REL:
                files[rel] = rel
    files[edit.master_audio_path] = edit.master_audio_path
    for rel, src in {**files, **assets}.items():
        target = local_file(dest, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        if (
            rel not in assets
            or not target.is_file()
            or sha256(target) != Path(rel).stem
        ):
            shutil.copy2(local_file(root, src), target)
    if any(is_three_act(a, dest / a.html_path) for a in acts):
        ensure_three_vendor_in_bundle(dest)
    missing = validate_bundle_files(dest, manifest)
    if missing:
        raise FileNotFoundError(str(missing))
    mapping = dest / "content_map.json"
    graph = read(root / "storyboard.json").get("lineage") if plan else None
    if graph:
        from maker.integration.mapping import render_index, require_preview
        from maker.integration.protocol import digest

        index = render_index(
            graph, manifest, edit, sha256(dest / edit.master_audio_path)
        )
        index["content_digest"] = digest(
            [
                {k: v for k, v in index.items() if k != "job_slug"},
                manifest.model_dump(
                    exclude={"job_slug", "project_name", "render_mode", "trace_id"}
                ),
                {rel: sha256(dest / rel) for rel in files},
            ]
        )
        if mode == "final":
            require_preview(index, read(local_file(root, "review_record.json")))
        write(mapping, index)
    elif mapping.exists():
        mapping.unlink()
    write(dest / "render_manifest.json", manifest.model_dump())
    return dest
