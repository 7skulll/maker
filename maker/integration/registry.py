"""Single-host coordinator. The directory rename is the commit point."""

from contextlib import contextmanager, closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .protocol import (
    Error,
    digest,
    encode,
    load_package,
    project_name,
    safe,
    sha,
    validate,
)


class ProjectRegistry:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def directory(self, project_id):
        path = self.root / project_name(project_id)
        if path.is_symlink():
            raise Error("UNSAFE_PATH", project_id)
        path.mkdir(exist_ok=True)
        return path

    @contextmanager
    def transaction(self, project_id):
        root = self.directory(project_id)
        # Keep the lock independent of the disposable index, even during rebuild.
        with (
            closing(sqlite3.connect(root / ".writer.sqlite", timeout=30)) as lock,
            lock,
        ):
            lock.execute("BEGIN IMMEDIATE")
            yield root

    def _recover(self, root):
        revisions = root / "revisions"
        if revisions.is_symlink():
            raise Error("UNSAFE_PATH", "revisions")
        revisions.mkdir(exist_ok=True)
        history = []
        head = None
        for folder in sorted(p for p in revisions.iterdir() if p.name.isdecimal()):
            if folder.is_symlink():
                raise Error("UNSAFE_PATH", folder.name)
            m, raw, _ = load_package(folder)
            receipt = json.loads((folder / ".receipt.json").read_bytes())
            if (
                m.revision != len(history) + 1
                or folder.name != f"{m.revision:09d}"
                or m.project_id != root.name
                or m.parent_sha256 != head
                or sha(raw) != receipt["project_json_sha256"]
            ):
                raise Error(
                    "BROKEN_ARCHIVE", folder.name, "Maker", "restore sealed package"
                )
            head = sha(raw)
            history.append((receipt["key"], head, m, folder))
        return history

    def _index(self, root, history):
        # Build a new database, so a corrupt or absent old index needs no special path.
        with TemporaryDirectory(dir=root) as tmp:
            db = Path(tmp) / "index.sqlite"
            with closing(sqlite3.connect(db)) as con, con:
                con.execute(
                    "CREATE TABLE revisions(revision INTEGER PRIMARY KEY, request TEXT UNIQUE, sha TEXT UNIQUE, stage TEXT)"
                )
                con.executemany(
                    "INSERT INTO revisions VALUES (?,?,?,?)",
                    [(m.revision, key, h, m.stage) for key, h, m, _ in history],
                )
            db.replace(root / db.name)

    def rebuild(self, project_id):
        with self.transaction(project_id) as root:
            history = self._recover(root)
            self._index(root, history)
            return [self._result(row, True) for row in history]

    @staticmethod
    def _result(row, replayed):
        key, h, m, folder = row
        return dict(
            project_id=m.project_id,
            revision=m.revision,
            project_json_sha256=h,
            package_dir=str(folder),
            request_key=key,
            replayed=replayed,
        )

    @staticmethod
    def _snapshots(packages, expected_head):
        snapshots = []
        parent = None
        account = None
        for number, folder in enumerate(packages, 1):
            m, raw, files = load_package(folder)
            if m.revision != number or m.parent_sha256 != parent:
                raise Error("INVALID_PARENT", str(folder))
            prev = snapshots[-1][0] if snapshots else None
            if prev and (m.project_id, m.profile_id) != (
                prev.project_id,
                prev.profile_id,
            ):
                raise Error("ACCOUNT_MISMATCH", m.project_id)
            incoming = getattr(m, "account_id", None)
            if incoming and account and incoming != account:
                raise Error("ACCOUNT_MISMATCH", m.project_id)
            account = incoming or account
            ids = {a.id: a for a in m.artifacts}
            changes = []
            old_decisions = set()
            if prev:
                if m.stage == "research" and prev.stage != "research":
                    raise Error("UPSTREAM_CHANGED", "research")
                old_decisions = set(prev.decisions)
                if not old_decisions.issubset(m.decisions):
                    raise Error("UPSTREAM_CHANGED", "decisions")
                allowed = set()
                if (
                    prev.stage == m.stage == "research"
                    and prev.status == m.status == "ready"
                    and not old_decisions
                ):
                    allowed = {
                        "research",
                        "draft_payload_article",
                        "draft_payload_carousel",
                        "maker_visual_brief",
                        "reviewer_tracking_manifest",
                        "handoff_markdown",
                    }
                if (
                    prev.stage == m.stage == "script"
                    and prev.status == "draft"
                    and m.status == "ready"
                ):
                    allowed = {
                        "director_input",
                        "maker_plan",
                        "handoff_markdown",
                        "quality_report",
                        "revision_diff",
                    }
                for a in prev.artifacts:
                    new = ids.get(a.id)
                    if new == a:
                        continue
                    if (
                        not new
                        or a.kind not in allowed
                        or a.model_copy(update={"sha256": new.sha256}) != new
                        or (
                            m.stage == "script"
                            and not any(
                                ids[k].kind
                                in ("script", "beats", "director_input", "maker_plan")
                                for k in a.depends_on
                            )
                        )
                    ):
                        raise Error("UPSTREAM_CHANGED", a.id)
                    changes.append(dict(id=a.id, old=a.sha256, new=new.sha256))
            if {a.id for a in m.artifacts if a.kind == "decision"} != set(m.decisions):
                raise Error("INVALID_DECISION", "unlisted decision")
            added = set(m.decisions) - old_decisions
            approved = set()
            for k in added:
                d = json.loads(files[ids[k].path])
                if (
                    d["scope"] not in {"script", "preview", "final"}
                    or d["scope"] != m.stage
                    or d["subject_id"] not in ids
                    or d["decision"] != "approved"
                    or m.status != "ready"
                ):
                    raise Error("INVALID_DECISION", k)
                approved.add(d["subject_id"])
            if m.status == "ready" and m.stage in ("script", "final"):
                if len(added) != 1:
                    raise Error("REVIEW_REQUIRED", m.stage)
                if m.stage == "script" and approved != {
                    a.id for a in m.artifacts if a.kind == "script"
                }:
                    raise Error("INVALID_DECISION", "script")
                if (
                    m.stage == "script"
                    and prev
                    and prev.stage == "script"
                    and approved != {a.id for a in prev.artifacts if a.kind == "script"}
                ):
                    raise Error("INVALID_DECISION", "changed script set")
                if m.stage == "final":
                    from .evidence import verify_archive
                    from .x4 import timeline

                    verify_archive(folder)
                    mapping, h, _ = timeline(folder)
                    scripts = [s for s in snapshots if s[0].stage == "script"]
                    if (
                        not scripts
                        or scripts[-1][0].status != "ready"
                        or h != sha(raw)
                        or (
                            mapping["script_revision"],
                            mapping["script_project_sha256"],
                        )
                        != (scripts[-1][0].revision, sha(scripts[-1][1]))
                    ):
                        raise Error("STALE_SCRIPT", m.project_id)
                    for a in m.artifacts:
                        if (
                            a.kind == "provenance"
                            and a.path == f"render/{number}/chain.json"
                        ):
                            if json.loads(files[a.path]) != [s[3] for s in snapshots]:
                                raise Error("INVALID_PARENT", a.path)
            parent = sha(raw)
            record = dict(
                revision=number,
                project_sha256=parent,
                stage=m.stage,
                status=m.status,
                artifacts=len(m.artifacts),
            )
            snapshots.append((m, raw, files, record, changes))
        if not snapshots or parent != expected_head:
            raise Error("HASH_MISMATCH", "history head")
        return snapshots

    @classmethod
    def preflight(cls, packages, expected_head):
        """No coordinator directory, lock, receipt or index created."""
        return [
            dict(row, changes=changes)
            for _, _, _, row, changes in cls._snapshots(packages, expected_head)
        ]

    def import_history(self, packages, expected_head):
        """Install a pinned full chain only into an empty archive or an identical prefix."""
        snapshots = self._snapshots(packages, expected_head)
        project = snapshots[0][0].project_id
        with self.transaction(project) as root:
            history = self._recover(root)
            count = len(history)
            if count > len(snapshots) or any(
                row[1] != sha(s[1]) for row, s in zip(history, snapshots)
            ):
                raise Error("HISTORY_CONFLICT", project)
            for m, raw, files, _, _ in snapshots[count:]:
                key = digest(["history", sha(raw)])
                folder = root / "revisions" / f"{m.revision:09d}"
                self._install(root, folder, raw, files, key)
                history.append((key, sha(raw), m, folder))
            if count < len(history):
                self._index(root, history)
            return [self._result(row, i < count) for i, row in enumerate(history)]

    @staticmethod
    def _install(root, folder, raw, files, key):
        with TemporaryDirectory(dir=root) as tmp:
            staged = Path(tmp) / "package"
            staged.mkdir()
            for path, content in files.items():
                safe(path)
                dest = staged / path
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_bytes(content)
            (staged / "project.json").write_bytes(raw)
            (staged / ".receipt.json").write_bytes(
                encode(dict(key=key, project_json_sha256=sha(raw)))
            )
            load_package(staged)
            staged.rename(folder)

    def submit(self, folder, config_digest="cp1", tool_version="cp1"):
        m, raw, files = load_package(folder)
        return self.publish_revision(
            **m.model_dump(exclude={"revision", "schema_version", "artifacts"}),
            artifact_specs=[a.model_dump() for a in m.artifacts],
            files=files,
            input_digest=sha(raw),
            config_digest=config_digest,
            tool_version=tool_version,
            _raw=raw,
        )

    def publish_revision(
        self,
        *,
        project_id,
        stage,
        profile_id,
        parent_sha256,
        files,
        artifact_specs,
        decisions,
        gaps,
        status,
        input_digest,
        config_digest,
        tool_version,
        _raw=None,
        **extra,
    ):
        entries = []
        for spec in artifact_specs:
            path = spec["path"]
            safe(path)
            if path not in files:
                raise Error("MISSING_ARTIFACT", path)
            entries.append({"sha256": sha(files[path]), **spec})
        data = dict(
            schema_version="1.0",
            project_id=project_id,
            stage=stage,
            profile_id=profile_id,
            parent_sha256=parent_sha256,
            artifacts=entries,
            decisions=decisions,
            status=status,
            gaps=[g.model_dump() if hasattr(g, "model_dump") else g for g in gaps],
            **extra,
        )
        key = digest([data, input_digest, config_digest, tool_version])
        with self.transaction(project_id) as root:
            history = self._recover(root)
            for row in history:
                if row[0] == key or (_raw is not None and row[1] == sha(_raw)):
                    self._index(root, history)
                    return self._result(row, True)
            head = history[-1][1] if history else None
            if parent_sha256 != head:

                def snapshot(h):
                    return next(
                        (
                            {a.id: a.sha256 for a in m.artifacts}
                            for _, s, m, _ in history
                            if s == h
                        ),
                        {},
                    )

                old, new = snapshot(parent_sha256), snapshot(head)
                proposed = {a["id"]: a["sha256"] for a in entries}
                changed = {
                    k for k in old.keys() | new.keys() if old.get(k) != new.get(k)
                }
                incoming = {
                    k
                    for k in old.keys() | proposed.keys()
                    if old.get(k) != proposed.get(k)
                }
                raise Error(
                    "STALE_PARENT",
                    project_id,
                    "producer",
                    "merge and revalidate against head",
                    expected=head,
                    received=parent_sha256,
                    changed=sorted(changed),
                    incoming=sorted(incoming),
                    overlap=sorted(changed & incoming),
                )
            revision = len(history) + 1
            raw = (
                _raw
                or json.dumps(
                    dict(data, revision=revision), ensure_ascii=False, indent=2
                ).encode()
            )
            m = validate(raw, files)
            if m.revision != revision or m.model_dump() != dict(
                data, revision=revision
            ):
                raise Error("REVISION_MISMATCH", project_id)
            if history:
                previous = history[-1][2]
                if m.profile_id != previous.profile_id:
                    raise Error("ACCOUNT_MISMATCH", project_id)
                by_id = {a.id: a for a in m.artifacts}
                for a in previous.artifacts:
                    if by_id.get(a.id) != a:
                        raise Error("UPSTREAM_CHANGED", a.id)
            folder = root / "revisions" / f"{revision:09d}"
            self._install(
                root, folder, raw, {a.path: files[a.path] for a in m.artifacts}, key
            )
            history.append((key, sha(raw), m, folder))
            self._index(root, history)
            return self._result(history[-1], False)
