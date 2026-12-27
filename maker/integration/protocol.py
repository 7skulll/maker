"""CP/1.0 wire contract. Structural validity alone never grants user approval."""

from datetime import datetime, timedelta
from graphlib import TopologicalSorter
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ConfigDict

Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Name = Annotated[str, Field(min_length=1, pattern=r"\S")]


def sha(data: bytes):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    ).encode()


def digest(value):
    return sha(encode(value))


class Error(ValueError):
    def __init__(
        self, code, object_id, owner="producer", retry="correct and resubmit", **details
    ):
        self.code = code
        self.details = dict(
            code=code, object_id=object_id, owner=owner, retry=retry, **details
        )
        super().__init__(encode(self.details).decode())


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="allow")


class Artifact(Record):
    id: Name
    kind: Name
    path: Name
    sha256: Hash
    depends_on: list[Name]


class Gap(Record):
    code: Name
    object_id: Name
    owner: Name
    blocking: bool
    reason: Name


class Decision(Record):
    scope: Name
    subject_id: Name
    subject_sha256: Hash
    actor: Name
    decision: Name
    observed_artifact_sha256: Hash
    time_utc: Name
    evidence_ref: Name


class Manifest(Record):
    schema_version: Literal["1.0"]
    project_id: Name
    revision: int = Field(gt=0)
    parent_sha256: Hash | None
    profile_id: Name
    stage: Literal["research", "script", "direction", "preview", "final", "feedback"]
    status: Literal["draft", "blocked", "ready", "superseded"]
    artifacts: list[Artifact] = Field(min_length=1)
    decisions: list[Name]
    gaps: list[Gap]


def safe(path):
    for part in path.split("/"):
        if (
            not part
            or part in (".", "..")
            or part.endswith((" ", "."))
            or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
            or re.fullmatch(
                r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", part.split(".")[0]
            )
        ):
            raise Error("UNSAFE_PATH", path)
    return unicodedata.normalize("NFC", path).casefold()


def project_name(name):
    safe(name)
    if "/" in name or name.startswith("."):
        raise Error("INVALID_PROJECT", name)
    return name


def check_graph(graph):
    for key, refs in graph.items():
        if set(refs) - graph.keys():
            raise Error(
                "DANGLING_REFERENCE", key, missing=sorted(set(refs) - graph.keys())
            )
    try:
        return list(TopologicalSorter(graph).static_order())
    except ValueError as exc:
        raise Error("DEPENDENCY_CYCLE", str(exc)) from exc


def read_file(root, path):
    safe(path)
    current = Path(root)
    for part in path.split("/"):
        current /= part
        if current.is_symlink():
            raise Error("UNSAFE_PATH", path)
    if not current.is_file():
        raise Error("MISSING_ARTIFACT", path)
    return current.read_bytes()


def validate(raw, files):
    data = json.loads(raw.decode("utf8"))
    if data.get("schema_version") != "1.0":
        raise Error("UNKNOWN_VERSION", data.get("schema_version"))
    m = Manifest.model_validate(data)
    project_name(m.project_id)
    if (m.revision == 1) != (m.parent_sha256 is None) or m.parent_sha256 == "0" * 64:
        raise Error("INVALID_PARENT", m.project_id)
    if m.status == "ready" and any(g.blocking for g in m.gaps):
        raise Error("BLOCKED", m.project_id)
    ids = {}
    paths = {"project.json", ".receipt.json"}
    for a in m.artifacts:
        path = safe(a.path)
        if path in paths or a.id in ids:
            raise Error("DUPLICATE_ARTIFACT", a.id)
        paths.add(path)
        ids[a.id] = a
        if a.path not in files:
            raise Error("MISSING_ARTIFACT", a.path)
        if sha(files[a.path]) != a.sha256 or a.sha256 == "0" * 64:
            raise Error("HASH_MISMATCH", a.id)
    check_graph({a.id: a.depends_on for a in m.artifacts})
    if len(set(m.decisions)) != len(m.decisions):
        raise Error("DUPLICATE_DECISION", m.project_id)
    for key in m.decisions:
        if key not in ids or ids[key].kind != "decision":
            raise Error("MISSING_DECISION", key)
        d = Decision.model_validate_json(files[ids[key].path])
        subject = ids.get(d.subject_id)
        if (
            not re.fullmatch("user(?::[^ ]+)?", d.actor)
            or datetime.fromisoformat(d.time_utc).utcoffset() != timedelta(0)
            or "0" * 64 in (d.subject_sha256, d.observed_artifact_sha256)
            or (subject and subject.sha256 != d.subject_sha256)
            or (
                d.scope == "script"
                and (
                    not subject
                    or subject.kind != "script"
                    or d.observed_artifact_sha256 != subject.sha256
                )
            )
        ):
            raise Error("INVALID_DECISION", key)
    return m


def load_package(root):
    raw = read_file(root, "project.json")
    data = json.loads(raw.decode("utf8"))
    if data.get("schema_version") != "1.0":
        raise Error("UNKNOWN_VERSION", data.get("schema_version"))
    files = {
        a.path: read_file(root, a.path) for a in Manifest.model_validate(data).artifacts
    }
    return validate(raw, files), raw, files
