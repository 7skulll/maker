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
            with TemporaryDirectory(dir=root) as tmp:
                staged = Path(tmp) / "package"
                staged.mkdir()
                for a in m.artifacts:
                    dest = staged / a.path
                    dest.parent.mkdir(exist_ok=True, parents=True)
                    dest.write_bytes(files[a.path])
                (staged / "project.json").write_bytes(raw)
                (staged / ".receipt.json").write_bytes(
                    encode(dict(key=key, project_json_sha256=sha(raw)))
                )
                load_package(staged)
                staged.rename(folder)
            history.append((key, sha(raw), m, folder))
            self._index(root, history)
            return self._result(history[-1], False)
