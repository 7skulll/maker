"""SQLite WAL persistence layer for projects, assets, jobs, plans, steps, events, approvals, and artifacts."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    api_token TEXT NOT NULL,
    allow_external_providers INTEGER NOT NULL DEFAULT 0,
    budget_limit_usd REAL NOT NULL DEFAULT 5.0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    asset_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    media_kind TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    width_px INTEGER,
    height_px INTEGER,
    duration_ms INTEGER,
    codec_json TEXT NOT NULL DEFAULT '{}',
    storage_relpath TEXT NOT NULL,
    role_hint TEXT,
    authorization_json TEXT NOT NULL DEFAULT '{}',
    probe_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assets_project_sha ON assets(project_id, sha256);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    idempotency_key TEXT,
    request_canonical_hash TEXT NOT NULL,
    request_json TEXT NOT NULL,
    source_brief_json TEXT,
    status TEXT NOT NULL,
    current_stage TEXT,
    plan_revision INTEGER NOT NULL DEFAULT 0,
    release_revision INTEGER NOT NULL DEFAULT 0,
    waiting_fields_json TEXT NOT NULL DEFAULT '[]',
    error_json TEXT,
    lease_owner TEXT,
    lease_expires_at TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_jobs_project_status ON jobs(project_id, status);
CREATE INDEX IF NOT EXISTS idx_jobs_lease ON jobs(status, lease_expires_at);

CREATE TABLE IF NOT EXISTS outputs (
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    output_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    status TEXT NOT NULL,
    plan_revision INTEGER NOT NULL DEFAULT 0,
    release_revision INTEGER NOT NULL DEFAULT 0,
    plan_approved_revision INTEGER NOT NULL DEFAULT 0,
    preview_approved_revision INTEGER NOT NULL DEFAULT 0,
    quality_report_json TEXT,
    error_json TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (job_id, output_id)
);

CREATE TABLE IF NOT EXISTS plan_revisions (
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    plan_revision INTEGER NOT NULL,
    plan_json TEXT NOT NULL,
    validation_json TEXT NOT NULL DEFAULT '{}',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    PRIMARY KEY (job_id, plan_revision)
);

CREATE TABLE IF NOT EXISTS step_runs (
    step_run_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    output_id TEXT,
    step_name TEXT NOT NULL,
    plan_revision INTEGER NOT NULL,
    input_fingerprint TEXT NOT NULL,
    tool_version TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 1,
    external_task_id TEXT,
    provider_name TEXT,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    result_json TEXT,
    error_json TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_step_runs_lookup ON step_runs(job_id, output_id, step_name, input_fingerprint, status);

CREATE TABLE IF NOT EXISTS job_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    project_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_events_job_id ON job_events(job_id, event_id);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    output_id TEXT,
    stage TEXT NOT NULL,
    plan_revision INTEGER NOT NULL,
    decision TEXT NOT NULL,
    actor TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    output_id TEXT NOT NULL,
    plan_revision INTEGER NOT NULL,
    release_revision INTEGER NOT NULL DEFAULT 0,
    stage TEXT NOT NULL,
    role TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    width_px INTEGER,
    height_px INTEGER,
    duration_ms INTEGER,
    source_asset_ids_json TEXT NOT NULL DEFAULT '[]',
    storage_relpath TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_artifacts_job ON artifacts(job_id, output_id, plan_revision, stage);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def json_loads(raw: str | None, default: Any = None) -> Any:
    if raw is None:
        return default
    return json.loads(raw)


class Database:
    """SQLite WAL database wrapper with explicit transaction and lease helpers."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_schema(self) -> None:
        conn = self.connect()
        try:
            conn.executescript(SCHEMA_SQL)
        finally:
            conn.close()

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE;" if immediate else "BEGIN;")
            yield conn
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    @contextmanager
    def read_conn(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    def emit_event(
        self,
        conn: sqlite3.Connection,
        *,
        job_id: str,
        project_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> int:
        cur = conn.execute(
            """
            INSERT INTO job_events (job_id, project_id, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (job_id, project_id, event_type, json_dumps(payload), utc_now_iso()),
        )
        return int(cur.lastrowid)
