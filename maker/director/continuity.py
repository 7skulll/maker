"""Keep a visible state across shots, including non-adjacent returns."""
from typing import Annotated

from pydantic import BaseModel, StringConstraints

Detail = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Continuity(BaseModel, extra="forbid"):
    from_shot: Detail
    anchor: Detail
    baseline: Detail
    trigger: Detail
    result: Detail
    camera_path: Detail
    media: Detail


def link_errors(rows):
    """Rows must be in playback order. A return may skip intervening shots."""
    seen = set()
    linked = False
    errors = []
    for index, row in enumerate(rows):
        shot = row.get("shot_id") or f"#{index}"
        link = row.get("continuity")
        if link:
            linked = True
            if not row.get("shot_id") or link["from_shot"] not in seen or link["from_shot"] == shot:
                errors.append(f"{shot} continuity.from_shot 必须指向已建立的前镜 ID")
            states = [link[k].strip() for k in ("baseline", "trigger", "result")]
            if len(set(states)) != len(states):
                errors.append(f"{shot} 原状态、触发和结果必须可区分")
        seen.add(shot)
    if len(seen) > 1 and not linked:
        errors.append("多镜缺跨镜对照。选主过程的后镜填写 continuity，指向前镜已建立的对象")
    return errors
