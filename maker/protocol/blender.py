"""Portable scene descriptions only. Never accept code, commands or asset paths."""

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

Number = Annotated[float, Field(ge=-10000, le=10000, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, le=10000, allow_inf_nan=False)]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Vector = tuple[Number, Number, Number]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pose(Strict):
    frame: StrictInt = Field(ge=0)
    position: Vector
    rotation: Vector = (0, 0, 0)


class Body(Strict):
    shape: Literal["cube", "sphere", "cylinder", "torus"]
    size: tuple[Positive, Positive, Positive]
    color: tuple[Unit, Unit, Unit]
    metallic: Unit = 0.25
    roughness: Unit = 0.35
    poses: list[Pose] = Field(min_length=1, max_length=256)


class BlenderScene(Strict):
    objects: list[Body] = Field(default_factory=list, max_length=64)
    source_sha256: Hash | None = None
    camera: Vector = (5, -8, 5)
    target: Vector = (0, 0, 0)
    lens: float = Field(default=50, ge=10, le=200)
    light: Vector = (3, -4, 7)
    samples: StrictInt = Field(default=48, ge=1, le=256)

    @model_validator(mode="after")
    def validate_scene(self):
        if bool(self.source_sha256) == bool(self.objects):
            raise ValueError("choose procedural objects or a packed local blend digest")
        if self.camera == self.target:
            raise ValueError("camera and target coincide")
        for body in self.objects:
            times = [p.frame for p in body.poses]
            if times[0] != 0 or times != sorted(set(times)):
                raise ValueError("poses must start at zero and increase")
        return self
