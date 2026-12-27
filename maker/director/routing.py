"""Validate selected source routes and resolve reusable generation jobs."""

from decimal import Decimal
from graphlib import TopologicalSorter
from pathlib import PureWindowsPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from maker.contracts.director import InventoryAsset


class GenerationTask(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["text", "image", "first_last", "multi_reference"]
    references: list[str] = Field(default_factory=list)
    prompt: str = Field(min_length=1)
    avoid: str = Field(min_length=1)
    acceptance: str = Field(min_length=1)
    duration_seconds: Decimal = Field(gt=0, allow_inf_nan=False)
    cost_usd: Decimal = Field(ge=0, allow_inf_nan=False, decimal_places=4)

    @model_validator(mode="after")
    def reference_count(self):
        n = len(self.references)
        expected = {"text": 0, "image": 1, "first_last": 2}
        if n != expected.get(self.mode, max(2, n)) or len(set(self.references)) != n:
            raise ValueError(f"Invalid references for {self.mode}")
        return self


def safe_path(value):
    p = PureWindowsPath(value)
    if p.anchor or not p.parts or ".." in p.parts or "\\" in value or ":" in value:
        raise ValueError(f"Unsafe relative path {value}")
    return value


def resolve(plan, brief, tasks):
    inventory = TypeAdapter(list[InventoryAsset]).validate_python(
        brief["available_assets"]
    )
    assets = {a.asset_id: a for a in inventory}
    if len(assets) != len(inventory):
        raise ValueError("Duplicate inventory ID")
    for asset in inventory:
        safe_path(asset.rel_path)
    groups = {}
    for shot in plan.iter_shots():
        key = shot.shot_id
        if shot.asset_id is not None:
            a = assets.get(shot.asset_id)
            if (
                not a
                or a.kind in ("audio", "font")
                or a.authenticity_label != shot.authenticity_label
                or not a.license_scope.strip()
            ):
                raise ValueError(f"{key}: invalid visual asset, label or license")
        elif shot.visual_source in ("existing_asset", "primary_evidence"):
            raise ValueError(f"{key}: missing asset")
        if (
            shot.visual_source == "primary_evidence"
            and shot.authenticity_label != "real_evidence"
        ):
            raise ValueError(f"{key}: not primary evidence")
        if shot.visual_source == "diffusion_video":
            if (
                shot.asset_id is not None
                or not shot.task_id
                or shot.task_id not in tasks
            ):
                raise ValueError(f"{key}: expected generation task only")
            if shot.authenticity_label not in (
                "simulation",
                "generated_atmosphere",
                "analogy",
            ):
                raise ValueError(f"{key}: generated footage cannot be evidence")
            groups.setdefault(shot.task_id, []).append(shot)
        elif shot.task_id is not None or shot.visual_source == "tbd":
            raise ValueError(f"{key}: ambiguous source")
    if groups.keys() != tasks.keys():
        raise ValueError("Unselected generation task")
    if len({key.casefold() for key in groups}) != len(groups):
        raise ValueError("Task IDs collide on case-insensitive filesystems")
    graph = TopologicalSorter()
    for key, shots in groups.items():
        task = tasks[key]
        if len({s.authenticity_label for s in shots}) != 1:
            raise ValueError(f"{key}: conflicting authenticity labels")
        if task.duration_seconds * plan.fps < max(s.duration_frames for s in shots):
            raise ValueError(f"{key}: shorter than longest use")
        deps = []
        for ref in task.references:
            if ref.startswith("task:"):
                dep = ref[5:]
                if dep not in groups:
                    raise ValueError(f"{key}: unknown dependency {dep}")
                deps.append(dep)
            elif (
                ref not in assets
                or assets[ref].kind not in ("image", "diagram", "document_scan")
                or not assets[ref].license_scope.strip()
            ):
                raise ValueError(f"{key}: invalid reference {ref}")
        graph.add(key, *deps)
    return assets, {k: groups[k] for k in graph.static_order()}
