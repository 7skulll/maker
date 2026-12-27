"""Project-local X4 outbox. Admission is separate from consumer acknowledgement."""

from contextlib import closing, contextmanager
import json
import sqlite3

from .protocol import Error, digest, encode
from .registry import ProjectRegistry
from .x4 import _validate_event, _plan, _match


@contextmanager
def _database(root, project):
    with ProjectRegistry(root).transaction(project) as folder:
        path = folder / "feedback.sqlite"
        if path.is_symlink():
            raise Error("UNSAFE_PATH", path.name)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS deliveries(
                id TEXT PRIMARY KEY, entry BLOB NOT NULL, receipt BLOB,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, acknowledged_at TEXT)""")
            yield db


def prepare(root, package, event, retry=False):
    row = _validate_event(package, event)
    if event.get("current_publication") is not None and not isinstance(
        event["current_publication"], dict
    ):
        raise Error("INVALID_REFERENCE", "current_publication")
    with _database(root, row["project_id"]) as db:
        history = [
            json.loads(blob)
            for (blob,) in db.execute("SELECT entry FROM deliveries ORDER BY rowid")
        ]
        current = event.get("current_publication")
        check = _plan(package, event, history + [(row.copy(), current)])
        key = digest([row["target"], row["arguments_digest"]])
        result = db.execute(
            "SELECT receipt FROM deliveries WHERE id=?", (key,)
        ).fetchone()
        if check["plan"] == "duplicate" and result and not result[0]:
            if not retry:
                return dict(**check, delivery_id=key, state="pending")
            # Recheck live binding and all other history before replaying a lost handoff.
            history = [
                entry
                for entry in history
                if entry[0]["arguments_digest"] != row["arguments_digest"]
            ]
            check = _plan(package, event, history + [(row.copy(), current)])
        if check["plan"] in ("stale", "duplicate"):
            return dict(
                **check,
                delivery_id=key,
                state="recorded" if result and result[0] else "suppressed",
            )
        if not result:
            metadata = {k: v for k, v in row.items() if k != "arguments"}
            hint = (
                {k: current.get(k) for k in ("publication_id", "release_revision")}
                if current
                else None
            )
            db.execute(
                "INSERT INTO deliveries(id,entry) VALUES (?,?)",
                (key, encode([metadata, hint])),
            )
        return dict(**check, delivery_id=key, state="pending")


def _verify(row, result):
    target = row["target"]
    if not isinstance(result, dict):
        raise Error("INVALID_RECEIPT", target)
    identity = {
        k: row[k]
        for k in ("project_id", "account_id", "release_revision", "timeline_digest")
    }
    if target == "R6":
        _match(
            result,
            dict(
                imported=True,
                is_topic_feedback=True,
                approval_status=row["approval_status"],
                stale_event_ignored=False,
            ),
            target,
        )
        if (
            row["action"] == "deliver"
            and result.get("superseded_by_review_version") is not None
        ):
            raise Error("SUPERSEDED_RECEIPT", target)
        saved = result.get("feedback") or {}
        _match(
            saved,
            {
                k: row[k]
                for k in (
                    "project_id",
                    "account_id",
                    "feedback_id",
                    "review_id",
                    "review_version",
                    "finding_id",
                    "approval_status",
                )
            },
            target,
        )
        if (
            digest(
                dict(
                    project_id=row["project_id"], feedback_payload=saved.get("payload")
                )
            )
            != row["arguments_digest"]
        ):
            raise Error("ARGUMENTS_DIGEST_MISMATCH", target)
        return
    key = "{project_id}:{review_id}:rv{review_version}:{finding_id}".format(**row)
    _match(result, dict(dedupe_key=key, profile_write_allowed=False), target)
    if row["action"] == "retract":
        _match(
            result,
            dict(status="retracted", approval_status=row["approval_status"]),
            target,
        )
    elif result.get("status") == "deduplicated":
        _match(
            result.get("record") or {},
            dict(**identity, approval_status=row["approval_status"]),
            target,
        )
    else:
        _match(result, dict(status="ingested"), target)
        proposal = result.get("proposal") or {}
        _match(
            proposal,
            {k: identity[k] for k in ("project_id", "account_id", "release_revision")},
            target,
        )
        _match(
            proposal.get("source_observation") or {},
            {"feedback_id": row["feedback_id"]},
            target,
        )
        _match(
            proposal.get("attribution") or {},
            {k: identity[k] for k in ("release_revision", "timeline_digest")},
            target,
        )


def acknowledge(root, project, receipt):
    key = receipt["delivery_id"]
    with _database(root, project) as db:
        found = db.execute(
            "SELECT entry,receipt FROM deliveries WHERE id=?", (key,)
        ).fetchone()
        if not found:
            raise Error("UNKNOWN_DELIVERY", key)
        row, _ = json.loads(found[0])
        _match(receipt, {k: row[k] for k in ("target", "arguments_digest")}, key)
        _verify(row, receipt["result"])
        if found[1] and found[1] != encode(receipt):
            raise Error("RECEIPT_CONFLICT", key)
        if not found[1]:
            db.execute(
                "UPDATE deliveries SET receipt=?,acknowledged_at=CURRENT_TIMESTAMP WHERE id=?",
                (encode(receipt), key),
            )
        return dict(
            delivery_id=key,
            state="recorded",
            receipt_digest=digest(receipt),
            production_status="unconfirmed",
        )


def status(root, project):
    with _database(root, project) as db:
        return [
            dict(
                delivery_id=key,
                target=row["target"],
                release_revision=row["release_revision"],
                feedback_id=row["feedback_id"],
                decision_seq=row["decision_seq"],
                state="recorded" if receipt else "pending",
                receipt_digest=digest(json.loads(receipt)) if receipt else None,
            )
            for key, entry, receipt in db.execute(
                "SELECT id,entry,receipt FROM deliveries ORDER BY rowid"
            )
            for row in [json.loads(entry)[0]]
        ]
