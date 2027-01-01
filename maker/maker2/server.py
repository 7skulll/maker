"""Maker2 FastAPI GPU/CPU Render Server with SQLite queue, X-API-Key auth, and live Web dashboard."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from libs.media_kit import detect_hw_encoders

from maker.maker2.blender_jobs import WaitingBlender, folder_for
from maker.maker2.config import Maker2Settings
from maker.maker2.engine import HardwareRenderEngine
from maker.protocol.render_bundle import JobProgress, RenderManifest


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            target = (dest_resolved / member.filename).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"Unsafe zip entry path: {member.filename}")
        zf.extractall(dest_resolved)


class _Maker2Store:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS render_jobs (
                    job_id TEXT PRIMARY KEY,
                    job_slug TEXT NOT NULL,
                    status TEXT NOT NULL,
                    render_mode TEXT NOT NULL,
                    encoder_override TEXT,
                    workers_override INTEGER,
                    stage TEXT NOT NULL,
                    progress_pct REAL NOT NULL,
                    current_act TEXT,
                    encoder_used TEXT,
                    cache_hits INTEGER NOT NULL DEFAULT 0,
                    total_acts INTEGER NOT NULL DEFAULT 0,
                    elapsed_sec REAL NOT NULL DEFAULT 0.0,
                    error TEXT,
                    bundle_dir TEXT NOT NULL,
                    output_dir TEXT NOT NULL,
                    artifacts_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def create_job(
        self,
        *,
        job_id: str,
        job_slug: str,
        render_mode: str,
        encoder_override: str | None,
        workers_override: int | None,
        total_acts: int,
        bundle_dir: Path,
        output_dir: Path,
    ) -> JobProgress:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO render_jobs (
                    job_id, job_slug, status, render_mode, encoder_override, workers_override,
                    stage, progress_pct, total_acts, bundle_dir, output_dir, created_at, updated_at
                ) VALUES (?, ?, 'queued', ?, ?, ?, 'queued', 0.0, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    job_slug,
                    render_mode,
                    encoder_override,
                    workers_override,
                    total_acts,
                    str(bundle_dir),
                    str(output_dir),
                    now,
                    now,
                ),
            )
        return self.get_job(job_id)  # type: ignore[return-value]

    def _row_to_progress(self, row: sqlite3.Row) -> JobProgress:
        return JobProgress(
            job_id=row["job_id"],
            job_slug=row["job_slug"],
            status=row["status"],
            render_mode=row["render_mode"],
            stage=row["stage"],
            progress_pct=float(row["progress_pct"]),
            current_act=row["current_act"],
            encoder_used=row["encoder_used"],
            cache_hits=int(row["cache_hits"]),
            total_acts=int(row["total_acts"]),
            elapsed_sec=float(row["elapsed_sec"]),
            error=row["error"],
            artifacts=json.loads(row["artifacts_json"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_job(self, job_id: str) -> JobProgress | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM render_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_progress(row) if row else None

    def get_job_row(self, job_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM render_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return dict(row) if row else None

    def list_jobs(self, limit: int = 50) -> list[JobProgress]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM render_jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_progress(r) for r in rows]

    def resume_frozen(self, cfg):
        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT job_id,output_dir FROM render_jobs WHERE status='waiting_blender'").fetchall()
            for row in rows:
                try:
                    pending = json.loads((Path(row["output_dir"])/"blender_pending.json").read_bytes())
                    ready = pending and all((folder_for(cfg,p["id"])/"frozen.json").is_file() for p in pending)
                except (OSError,KeyError,ValueError,TypeError):
                    continue
                if ready:
                    conn.execute("UPDATE render_jobs SET status='queued', stage='queued', error=NULL WHERE job_id=?",
                                 (row["job_id"],))

    def claim_next_queued(self) -> dict[str, Any] | None:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM render_jobs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE render_jobs SET status = 'running', stage = 'starting', updated_at = ? WHERE job_id = ?",
                (_utc_now(), row["job_id"]),
            )
            return dict(row)

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = _utc_now()
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [job_id]
        with self._lock, self._conn() as conn:
            conn.execute(f"UPDATE render_jobs SET {cols} WHERE job_id = ?", vals)


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8" /><title>Maker2 GPU/CPU Render Node</title>
<style>
body { background:#080C14; color:#E2E8F0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; margin:0; padding:32px; }
h1 { margin:0 0 8px; font-size:24px; color:#F59E0B; }
.meta { color:#94A3B8; font-size:14px; margin-bottom:24px; font-family:monospace; }
table { width:100%; border-collapse:collapse; background:#111827; border-radius:10px; overflow:hidden; }
th, td { padding:12px 16px; text-align:left; border-bottom:1px solid #1F2937; font-size:14px; }
th { color:#94A3B8; font-weight:600; background:#0F172A; }
.st-succeeded { color:#34D399; font-weight:700; }
.st-running { color:#38BDF8; font-weight:700; }
.st-queued { color:#F59E0B; font-weight:700; }
.st-failed { color:#FB7185; font-weight:700; }
a { color:#38BDF8; text-decoration:none; margin-right:10px; }
</style></head><body>
<h1>Maker2 · 私有 GPU/CPU 渲染节点</h1>
<div class="meta" id="hw">Loading hardware status...</div>
<table><thead><tr><th>Job ID</th><th>Project</th><th>Mode</th><th>Status</th><th>Stage / Progress</th><th>Encoder</th><th>Elapsed</th><th>Artifacts</th></tr></thead>
<tbody id="rows"></tbody></table>
<script>
async function refresh() {
  const h = await fetch('/v1/health').then(r => r.json());
  document.getElementById('hw').textContent =
    `CPU Cores: ${h.cpu_count} | Preferred H.264: ${h.hw_encoders.preferred_h264} (${h.hw_encoders.preferred_backend}) | GPU Ready: ${h.hw_encoders.has_gpu}`;
  const jobs = await fetch('/v1/jobs').then(r => r.json());
  document.getElementById('rows').innerHTML = jobs.map(j => {
    const links = Object.entries(j.artifacts || {}).map(([k, f]) =>
      `<a href="/v1/jobs/${j.job_id}/artifacts/${encodeURIComponent(f)}" target="_blank">${k}</a>`
    ).join('');
    return `<tr><td><code>${j.job_id}</code></td><td>${j.job_slug}</td><td>${j.render_mode}</td>` +
      `<td class="st-${j.status}">${j.status}</td><td>${j.stage} (${j.progress_pct.toFixed(0)}%) ${j.current_act || ''}</td>` +
      `<td>${j.encoder_used || '-'}</td><td>${j.elapsed_sec.toFixed(1)}s</td><td>${links}</td></tr>`;
  }).join('');
}
refresh(); setInterval(refresh, 3000);
</script></body></html>"""


def create_maker2_app(settings: Maker2Settings | None = None, *, start_worker: bool = True) -> FastAPI:
    cfg = settings or Maker2Settings()
    cfg.ensure_dirs()
    store = _Maker2Store(cfg.db_path)
    engine = HardwareRenderEngine(cfg)
    stop_event = threading.Event()
    wake_event = threading.Event()

    def _worker_loop() -> None:
        while not stop_event.is_set():
            store.resume_frozen(cfg)
            row = store.claim_next_queued()
            if row is None:
                wake_event.wait(timeout=0.5)
                wake_event.clear()
                continue
            jid = row["job_id"]
            try:
                res = engine.execute_bundle(
                    Path(row["bundle_dir"]),
                    Path(row["output_dir"]),
                    render_mode_override=row["render_mode"],
                    encoder_override=row["encoder_override"],
                    workers_override=row["workers_override"],
                    on_progress=lambda stage, pct, act, hits: store.update_job(
                        jid, stage=stage, progress_pct=pct, current_act=act, cache_hits=hits
                    ),
                )
                store.update_job(
                    jid,
                    status="succeeded",
                    stage="succeeded",
                    progress_pct=100.0,
                    current_act=None,
                    encoder_used=res.encoder_used,
                    cache_hits=res.cache_hits,
                    elapsed_sec=res.elapsed_sec,
                    artifacts_json=json.dumps({k: p.name for k, p in res.artifacts.items()}),
                )
            except WaitingBlender as exc:
                files={"blender_pending":"blender_pending.json"}
                files.update({"blender_"+p["act"]:p["preview"] for p in exc.pending})
                store.update_job(jid,status="waiting_blender",stage="waiting_blender",
                                 artifacts_json=json.dumps(files))
            except Exception as exc:
                store.update_job(jid, status="failed", stage="failed", error=str(exc))

    worker_thread = threading.Thread(target=_worker_loop, daemon=True, name="maker2-render-lane")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if start_worker:
            worker_thread.start()
        try:
            yield
        finally:
            stop_event.set()
            wake_event.set()
            if worker_thread.is_alive():
                worker_thread.join(timeout=3.0)

    app = FastAPI(title="Maker2 Hardware Render Server", version="1.0.0", lifespan=lifespan)

    def _check_auth(x_api_key: str | None = Header(default=None)) -> None:
        if cfg.api_key and x_api_key != cfg.api_key:
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

    @app.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        return DASHBOARD_HTML

    @app.get("/v1/health")
    def health(_: None = Depends(_check_auth)) -> dict[str, Any]:
        from maker.renderers.three_runtime import get_three_runtime_info

        return {
            "status": "ok",
            "service": "maker2",
            "engine_version": engine.ENGINE_VERSION,
            "cpu_count": os.cpu_count() or 1,
            "default_workers": cfg.default_workers,
            "gpu_browser": cfg.gpu_browser,
            "three_max_workers": cfg.three_max_workers,
            "three_parallel_acts": cfg.three_parallel_acts,
            "three_runtime": get_three_runtime_info(),
            "default_encoder": cfg.default_encoder,
            "default_alpha_codec": cfg.default_alpha_codec,
            "hw_encoders": detect_hw_encoders(ffmpeg_bin=cfg.ffmpeg_bin, probe_hardware=True),
        }

    @app.post("/v1/jobs", response_model=JobProgress)
    async def submit_job(
        bundle: UploadFile = File(...),
        render_mode: str | None = Form(default=None),
        encoder: str | None = Form(default=None),
        workers: int | None = Form(default=None),
        _: None = Depends(_check_auth),
    ) -> JobProgress:
        job_id = f"m2_{secrets.token_hex(6)}"
        job_root = cfg.jobs_dir / job_id
        bundle_dir = job_root / "bundle"
        output_dir = job_root / "output"
        bundle_dir.mkdir(parents=True, exist_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)

        zip_path = job_root / "upload.zip"
        content = await bundle.read()
        zip_path.write_bytes(content)
        try:
            _safe_extract_zip(zip_path, bundle_dir)
            manifest_path = bundle_dir / "render_manifest.json"
            if not manifest_path.exists():
                raise ValueError("Uploaded bundle.zip missing render_manifest.json at root")
            manifest = RenderManifest.model_validate(json.loads(manifest_path.read_text(encoding="utf-8")))
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid render bundle: {exc}") from exc
        finally:
            zip_path.unlink(missing_ok=True)

        prog = store.create_job(
            job_id=job_id,
            job_slug=manifest.job_slug,
            render_mode=render_mode or manifest.render_mode,
            encoder_override=encoder,
            workers_override=workers,
            total_acts=len(manifest.acts),
            bundle_dir=bundle_dir,
            output_dir=output_dir,
        )
        wake_event.set()
        return prog

    @app.get("/v1/jobs", response_model=list[JobProgress])
    def list_jobs(_: None = Depends(_check_auth)) -> list[JobProgress]:
        return store.list_jobs()

    @app.get("/v1/jobs/{job_id}", response_model=JobProgress)
    def get_job(job_id: str, _: None = Depends(_check_auth)) -> JobProgress:
        prog = store.get_job(job_id)
        if prog is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        return prog

    @app.get("/v1/jobs/{job_id}/artifacts/{filename}")
    def download_artifact(job_id: str, filename: str, _: None = Depends(_check_auth)) -> FileResponse:
        row = store.get_job_row(job_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        out_dir = Path(row["output_dir"]).resolve()
        target = (out_dir / filename).resolve()
        if not str(target).startswith(str(out_dir)) or not target.is_file():
            raise HTTPException(status_code=404, detail=f"Artifact not found: {filename}")
        return FileResponse(target, filename=target.name)

    return app
