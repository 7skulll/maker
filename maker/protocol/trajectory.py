"""Optional screen-space observations for isolated high-contrast subjects."""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from typing import Annotated, Literal

Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Track(BaseModel):
    model_config = ConfigDict(extra="forbid")
    points: list[tuple[StrictInt, Unit, Unit]] = Field(min_length=2, max_length=256)
    threshold: int = Field(ge=1, le=254, strict=True)
    polarity: Literal["light", "dark"] = "light"
    tolerance: float = Field(gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def ordered(self):
        times = [p[0] for p in self.points]
        if times[0] < 0 or times != sorted(set(times)):
            raise ValueError("轨迹必须按幕内原始帧递增")
        return self

    @classmethod
    def for_act(cls, data, frames):
        track = cls.model_validate(data)
        if track.points[-1][0] >= frames:
            raise ValueError("轨迹超出镜头")
        return track
