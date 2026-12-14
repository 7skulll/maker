"""Background worker process with transactional lease claiming, heartbeat renewal, crash recovery, and atomic artifact archiving."""

from __future__ import annotations

import os
import secrets
import shutil
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from libs.media_kit import probe_media

from maker.adapters.providers import ProviderManager
from maker.assets.service import AssetService, sha256_file
from maker.config import Settings
from maker.contracts.errors import NotFoundError
from maker.contracts.plans import (
    ArticleOutputPlan,
    CarouselOutputPlan,
    ProductionPlan,
    VideoOutputPlan,
)
from maker.contracts.requests import JobCreateRequest
from maker.db import Database, json_dumps, json_loads, utc_now_iso
from maker.jobs.state import aggregate_job_status, compute_output_fingerprint
from maker.planning.planner import ProductionPlanner
from maker.profiles.service import ProfileService
from maker.quality.graphics_qa import verify_article_quality, verify_carousel_quality
from maker.quality.video_qa import verify_video_quality
from maker.renderers.graphics import GraphicsRenderer
from maker.renderers.video import VideoRenderer


def _lease_expiry_iso(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


class MakerWorker:
    """Claims queued or lease-expired jobs, plans, renders previews/finals, verifies quality, and commits artifacts atomically."""

    def __init__(
        self,
        db: Database,
        settings: Settings,
        assets: AssetService,
        providers: ProviderManager | None = None,
        profiles: ProfileService | None = None,
        worker_id: str | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.assets = assets
        self.providers = providers or ProviderManager(settings)
        self.profiles = profiles or ProfileService(db, settings)
        self.worker_id = worker_id or f"wrk_{os.getpid()}_{secrets.token_hex(4)}"
        self.planner = ProductionPlanner()
        self.video_renderer = VideoRenderer(settings)
        self.graphics_renderer = GraphicsRenderer(settings)

    def claim_next_job(self) -> dict[str, Any] | None:
        """Atomically claim an unleased queued job or recover a job whose lease has expired."""
        now = utc_now_iso()
        expiry = _lease_expiry_iso(self.settings.lease_duration_sec)
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE cancel_requested = 0
                  AND (
                    (
                        status = 'queued'
                        AND (lease_owner IS NULL OR lease_expires_at IS NULL OR lease_expires_at < ?)
                    )
                    OR (
                        status IN ('validating', 'planning', 'rendering_preview', 'rendering_final', 'verifying')
                        AND lease_expires_at IS NOT NULL
                        AND lease_expires_at < ?
                    )
                  )
                ORDER BY updated_at ASC
                LIMIT 1
                """,
                (now, now),
            ).fetchone()
            if row is None:
                return None

            recovered = row["lease_owner"] is not None
            cur = conn.execute(
                """
                UPDATE jobs
                SET lease_owner = ?, lease_expires_at = ?, updated_at = ?
                WHERE job_id = ?
                  AND (lease_owner IS NULL OR lease_expires_at IS NULL OR lease_expires_at < ?)
                """,
                (self.worker_id, expiry, now, row["job_id"], now),
            )
            if cur.rowcount != 1:
                return None
            if recovered:
                self.db.emit_event(
                    conn,
                    job_id=row["job_id"],
                    project_id=row["project_id"],
                    event_type="lease_recovered",
                    payload={"previous_owner": row["lease_owner"], "new_owner": self.worker_id},
                )
            return dict(row)

    @contextmanager
    def _lease_heartbeat(self, job_id: str) -> Iterator[None]:
        """Keep the job lease renewed periodically during long-running renders."""
        stop = threading.Event()
        interval = max(0.5, self.settings.lease_duration_sec / 3.0)

        def _loop() -> None:
            while not stop.wait(interval):
                if not self.renew_lease(job_id):
                    break

        t = threading.Thread(target=_loop, daemon=True, name=f"lease-hb-{job_id}")
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join(timeout=1.0)

    def renew_lease(self, job_id: str) -> bool:
        """Renew lease only if this worker still owns it (fencing check)."""
        now = utc_now_iso()
        expiry = _lease_expiry_iso(self.settings.lease_duration_sec)
        with self.db.transaction(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE jobs SET lease_expires_at = ?, updated_at = ?
                WHERE job_id = ? AND lease_owner = ? AND cancel_requested = 0
                """,
                (expiry, now, job_id, self.worker_id),
            )
            return cur.rowcount == 1

    def _owns_lease(self, conn: Any, job_id: str) -> bool:
        row = conn.execute(
            "SELECT lease_owner, cancel_requested FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        return row is not None and row["lease_owner"] == self.worker_id and not row["cancel_requested"]

    def process_once(self) -> str | None:
        """Claim and advance one job. Returns processed job_id or None if idle."""
        job = self.claim_next_job()
        if job is None:
            return None
        self.process_job(job["job_id"])
        return job["job_id"]

    def drain_until_idle(self, max_iterations: int = 50) -> int:
        """Process jobs until no claimable jobs remain (useful for synchronous CLI/tests)."""
        count = 0
        for _ in range(max_iterations):
            jid = self.process_once()
            if jid is None:
                break
            count += 1
        return count

    def run_forever(self, stop_event: Any = None) -> None:
        while stop_event is None or not stop_event.is_set():
            did = self.process_once()
            if did is None:
                time.sleep(self.settings.worker_poll_interval_sec)

    def process_job(self, job_id: str) -> None:
        with self.db.read_conn() as conn:
            job_row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if job_row is None or job_row["cancel_requested"]:
                return
            proj_row = conn.execute(
                "SELECT * FROM projects WHERE project_id = ?", (job_row["project_id"],)
            ).fetchone()
            out_rows = conn.execute(
                "SELECT * FROM outputs WHERE job_id = ? ORDER BY output_id", (job_id,)
            ).fetchall()

        project_id = job_row["project_id"]
        request = JobCreateRequest.model_validate(json_loads(job_row["request_json"]))
        current_rev = int(job_row["plan_revision"])
        current_stage = job_row["current_stage"] or "validating"

        # 1. Planning / Revision step if no plan yet or revision was submitted
        needs_planning = current_rev == 0 or current_stage in {"validating", "planning"}
        if needs_planning:
            plan = self._run_planning(job_id, project_id, request, current_rev, bool(proj_row["allow_external_providers"]))
            if plan is None:
                return  # waiting_for_input or canceled
            current_rev = plan.plan_revision
            # Check if plan approval is manual
            if request.approval.plan == "manual":
                self._pause_for_approval(job_id, project_id, "plan", current_rev)
                return
            # Auto-approve plan for outputs that are queued
            now = utc_now_iso()
            with self.db.transaction(immediate=True) as conn:
                if not self._owns_lease(conn, job_id):
                    return
                conn.execute(
                    "UPDATE outputs SET plan_approved_revision = ?, updated_at = ? "
                    "WHERE job_id = ? AND status != 'succeeded'",
                    (current_rev, now, job_id),
                )
        else:
            with self.db.read_conn() as conn:
                prow = conn.execute(
                    "SELECT plan_json FROM plan_revisions WHERE job_id = ? AND plan_revision = ?",
                    (job_id, current_rev),
                ).fetchone()
            if prow is None:
                return
            plan = ProductionPlan.model_validate(json_loads(prow["plan_json"]))

        # Reload outputs after planning
        with self.db.read_conn() as conn:
            out_rows = conn.execute(
                "SELECT * FROM outputs WHERE job_id = ? ORDER BY output_id", (job_id,)
            ).fetchall()

        # Resolve local paths and hashes for all project assets referenced in plan
        asset_paths: dict[str, Path] = {}
        asset_hashes: dict[str, str] = {}
        for aid in plan.asset_versions:
            try:
                asset_paths[aid] = self.assets.get_asset_path(project_id, aid)
                asset_hashes[aid] = plan.asset_versions[aid]
            except Exception:
                pass

        # 2. For each output that is not already succeeded/failed/canceled, run preview or final!
        for o in out_rows:
            oid = o["output_id"]
            ostatus = o["status"]
            if ostatus in {"succeeded", "canceled"}:
                continue

            out_plan = plan.outputs.get(oid)
            if out_plan is None:
                continue

            preview_approved = int(o["preview_approved_revision"]) == current_rev
            stage_to_run = "final" if (preview_approved or request.approval.preview == "auto") else "preview"
            if ostatus == "awaiting_approval" and not preview_approved:
                continue

            if not self.renew_lease(job_id):
                return

            with self._lease_heartbeat(job_id):
                self._execute_output_stage(
                    job_id=job_id,
                    project_id=project_id,
                    request=request,
                    project_allows_external=bool(proj_row["allow_external_providers"]),
                    plan_revision=current_rev,
                    out_plan=out_plan,
                    stage=stage_to_run,
                    asset_paths=asset_paths,
                    asset_hashes=asset_hashes,
                )

        # 3. Aggregate final job state and release lease
        self._finalize_job_pass(job_id, project_id, request)

    def _run_planning(
        self,
        job_id: str,
        project_id: str,
        request: JobCreateRequest,
        current_rev: int,
        project_allows_external: bool,
    ) -> ProductionPlan | None:
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            if not self._owns_lease(conn, job_id):
                return None
            conn.execute(
                "UPDATE jobs SET status = 'validating', current_stage = 'validating', updated_at = ? WHERE job_id = ?",
                (now, job_id),
            )
            self.db.emit_event(conn, job_id=job_id, project_id=project_id, event_type="validating", payload={})

        # Fetch registered assets in project
        registered = {a["asset_id"]: a for a in self.assets.list_assets(project_id)}

        # Load previous plan & merge ALL pending revision_submitted edits since last plan_created
        prev_plan: ProductionPlan | None = None
        page_edits: dict[str, dict[str, Any]] = {}
        clip_edits: dict[str, dict[str, Any]] = {}
        if current_rev > 0:
            with self.db.read_conn() as conn:
                prow = conn.execute(
                    "SELECT plan_json FROM plan_revisions WHERE job_id = ? AND plan_revision = ?",
                    (job_id, current_rev),
                ).fetchone()
                if prow:
                    prev_plan = ProductionPlan.model_validate(json_loads(prow["plan_json"]))
                last_plan_ev = conn.execute(
                    "SELECT event_id FROM job_events WHERE job_id = ? AND event_type = 'plan_created' "
                    "ORDER BY event_id DESC LIMIT 1",
                    (job_id,),
                ).fetchone()
                after_id = int(last_plan_ev["event_id"]) if last_plan_ev else 0
                rev_events = conn.execute(
                    "SELECT payload_json FROM job_events "
                    "WHERE job_id = ? AND event_type = 'revision_submitted' AND event_id > ? "
                    "ORDER BY event_id ASC",
                    (job_id, after_id),
                ).fetchall()
                for ev in rev_events:
                    ep = json_loads(ev["payload_json"], {})
                    for pid_key, patch in (ep.get("page_edits") or {}).items():
                        page_edits.setdefault(pid_key, {}).update(patch)
                    for cid_key, patch in (ep.get("clip_edits") or {}).items():
                        clip_edits.setdefault(cid_key, {}).update(patch)

        # Load creator profile (`produce` layer) if specified on the job
        profile_context: dict[str, Any] | None = None
        if request.profile_name:
            try:
                profile_context = self.profiles.load_production_context(
                    project_id=project_id, name=request.profile_name
                )
            except NotFoundError:
                waiting_missing = [
                    {
                        "code": "missing_profile",
                        "field": "profile_name",
                        "profile_name": request.profile_name,
                        "message": f"Profile '{request.profile_name}' not found in project '{project_id}'.",
                        "suggested_actions": ["create_profile", "submit_revision"],
                    }
                ]
                now_miss = utc_now_iso()
                with self.db.transaction(immediate=True) as conn:
                    if not self._owns_lease(conn, job_id):
                        return None
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'waiting_for_input', current_stage = 'validating',
                            waiting_fields_json = ?, lease_owner = NULL, lease_expires_at = NULL,
                            updated_at = ?
                        WHERE job_id = ?
                        """,
                        (json_dumps(waiting_missing), now_miss, job_id),
                    )
                    self.db.emit_event(
                        conn,
                        job_id=job_id,
                        project_id=project_id,
                        event_type="waiting_for_input",
                        payload={"waiting_fields": waiting_missing},
                    )
                return None

        next_rev = current_rev + 1
        effective_ext = bool(
            self.settings.allow_external_providers
            and project_allows_external
            and request.generation.allow_external_providers
        )
        result = self.planner.build_plan(
            request=request,
            resolved_assets=registered,
            plan_revision=next_rev,
            previous_plan=prev_plan,
            page_edits=page_edits,
            clip_edits=clip_edits,
            effective_external_allowed=effective_ext,
            profile_context=profile_context,
        )

        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            if not self._owns_lease(conn, job_id):
                return None

            if not result.ok or result.plan is None:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'waiting_for_input', current_stage = 'validating',
                        waiting_fields_json = ?, lease_owner = NULL, lease_expires_at = NULL,
                        updated_at = ?
                    WHERE job_id = ?
                    """,
                    (json_dumps(result.waiting_fields), now, job_id),
                )
                self.db.emit_event(
                    conn,
                    job_id=job_id,
                    project_id=project_id,
                    event_type="waiting_for_input",
                    payload={"waiting_fields": result.waiting_fields},
                )
                return None

            plan = result.plan
            conn.execute(
                """
                INSERT INTO plan_revisions (job_id, plan_revision, plan_json, validation_json, created_by, created_at)
                VALUES (?, ?, ?, ?, 'planner', ?)
                """,
                (
                    job_id,
                    next_rev,
                    json_dumps(plan.model_dump(mode="json")),
                    json_dumps(plan.validation_summary),
                    now,
                ),
            )

            # Partial invalidation: compare each output's plan fingerprint against previous_plan!
            for oid, out_plan in plan.outputs.items():
                new_fp = compute_output_fingerprint(out_plan.model_dump(mode="json"), plan.asset_versions)
                unchanged = False
                if prev_plan is not None and oid in prev_plan.outputs:
                    old_fp = compute_output_fingerprint(
                        prev_plan.outputs[oid].model_dump(mode="json"), prev_plan.asset_versions
                    )
                    out_row = conn.execute(
                        "SELECT status FROM outputs WHERE job_id = ? AND output_id = ?", (job_id, oid)
                    ).fetchone()
                    if old_fp == new_fp and out_row is not None and out_row["status"] == "succeeded":
                        unchanged = True

                if not unchanged:
                    conn.execute(
                        """
                        UPDATE outputs
                        SET status = 'queued', plan_revision = ?, error_json = NULL, updated_at = ?
                        WHERE job_id = ? AND output_id = ?
                        """,
                        (next_rev, now, job_id, oid),
                    )

            conn.execute(
                """
                UPDATE jobs
                SET plan_revision = ?, status = 'planning', current_stage = 'planning',
                    waiting_fields_json = '[]', updated_at = ?
                WHERE job_id = ?
                """,
                (next_rev, now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=project_id,
                event_type="plan_created",
                payload={"plan_revision": next_rev},
            )
        return plan

    def _pause_for_approval(self, job_id: str, project_id: str, stage: str, plan_revision: int) -> None:
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            if not self._owns_lease(conn, job_id):
                return
            conn.execute(
                """
                UPDATE outputs SET status = 'awaiting_approval', updated_at = ?
                WHERE job_id = ? AND status != 'succeeded'
                """,
                (now, job_id),
            )
            conn.execute(
                """
                UPDATE jobs
                SET status = 'awaiting_approval', current_stage = ?,
                    lease_owner = NULL, lease_expires_at = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (stage, now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=project_id,
                event_type="awaiting_approval",
                payload={"stage": stage, "plan_revision": plan_revision},
            )

    def _execute_output_stage(
        self,
        *,
        job_id: str,
        project_id: str,
        request: JobCreateRequest,
        project_allows_external: bool,
        plan_revision: int,
        out_plan: VideoOutputPlan | CarouselOutputPlan | ArticleOutputPlan,
        stage: str,  # "preview" | "final"
        asset_paths: dict[str, Path],
        asset_hashes: dict[str, str],
    ) -> None:
        oid = out_plan.output_id
        step_name = f"render_{stage}"
        step_status_name = "rendering_preview" if stage == "preview" else "rendering_final"
        fp = compute_output_fingerprint(out_plan.model_dump(mode="json"), asset_hashes)
        step_run_id = f"stp_{secrets.token_hex(6)}"
        now = utc_now_iso()

        with self.db.transaction(immediate=True) as conn:
            if not self._owns_lease(conn, job_id):
                return
            prev_attempts = conn.execute(
                "SELECT COUNT(*) AS c FROM step_runs WHERE job_id = ? AND output_id = ? AND step_name = ? AND plan_revision = ?",
                (job_id, oid, step_name, plan_revision),
            ).fetchone()["c"]
            attempt = int(prev_attempts) + 1
            conn.execute(
                """
                INSERT INTO step_runs (
                    step_run_id, job_id, output_id, step_name, plan_revision,
                    input_fingerprint, tool_version, status, attempt, started_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'running', ?, ?)
                """,
                (
                    step_run_id,
                    job_id,
                    oid,
                    step_name,
                    plan_revision,
                    fp,
                    VideoRenderer.TOOL_VERSION if isinstance(out_plan, VideoOutputPlan) else GraphicsRenderer.TOOL_VERSION,
                    attempt,
                    now,
                ),
            )
            conn.execute(
                "UPDATE outputs SET status = ?, updated_at = ? WHERE job_id = ? AND output_id = ?",
                (step_status_name, now, job_id, oid),
            )
            conn.execute(
                "UPDATE jobs SET status = ?, current_stage = ?, updated_at = ? WHERE job_id = ?",
                (step_status_name, stage, now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=project_id,
                event_type=step_status_name,
                payload={"output_id": oid, "plan_revision": plan_revision, "attempt": attempt},
            )

        attempt_dir = (
            self.assets.project_root(project_id)
            / "attempts"
            / job_id
            / f"{oid}_r{plan_revision}_{stage}_a{attempt}_{secrets.token_hex(3)}"
        )
        attempt_dir.mkdir(parents=True, exist_ok=True)

        external_task_id: str | None = None
        provider_name: str | None = None
        cost_usd = 0.0

        try:
            archived_specs: list[dict[str, Any]] = []
            qa_report_dict: dict[str, Any] = {}
            qa_passed = True

            if isinstance(out_plan, VideoOutputPlan):
                # Synthesize TTS tracks if planned
                synth_paths: dict[str, Path] = {}
                for tr in out_plan.audio_tracks:
                    if tr.role == "synthesized_tts" and tr.tts_text:
                        tts_out = attempt_dir / f"{tr.track_id}.wav"
                        # Check if a prior step_run already recorded an external_task_id for this fingerprint
                        with self.db.read_conn() as conn:
                            prior = conn.execute(
                                "SELECT external_task_id FROM step_runs WHERE job_id = ? AND output_id = ? "
                                "AND input_fingerprint = ? AND external_task_id IS NOT NULL ORDER BY started_at DESC LIMIT 1",
                                (job_id, oid, fp),
                            ).fetchone()
                        existing_ext_id = prior["external_task_id"] if prior else None
                        rec = self.providers.synthesize_tts(
                            project_id=project_id,
                            job_id=job_id,
                            text=tr.tts_text,
                            language=request.brief.language,
                            output_path=tts_out,
                            project_allows_external=project_allows_external,
                            task_allows_external=request.generation.allow_external_providers,
                            task_allow_tts=request.generation.allow_tts,
                            max_cost_usd=request.generation.max_cost_usd,
                            existing_task_id=existing_ext_id,
                        )
                        external_task_id = rec.external_task_id
                        provider_name = rec.provider_name
                        cost_usd += rec.actual_cost_usd
                        if rec.status == "unknown_timeout":
                            # Hand back to user for confirmation to avoid double billing!
                            self._mark_step_unknown_timeout(
                                job_id, project_id, oid, step_run_id, rec.external_task_id, rec.provider_name, rec.error or ""
                            )
                            return
                        if rec.output_path:
                            synth_paths[tr.track_id] = rec.output_path

                vres = self.video_renderer.render(
                    plan=out_plan,
                    asset_paths=asset_paths,
                    attempt_dir=attempt_dir,
                    stage=stage,
                    synthesized_audio_paths=synth_paths,
                )
                qa = verify_video_quality(
                    plan=out_plan,
                    plan_revision=plan_revision,
                    stage=stage,
                    mp4_path=vres.mp4_path,
                    srt_path=vres.srt_path,
                    expected_width=vres.width_px,
                    expected_height=vres.height_px,
                    settings=self.settings,
                    programmatic_audits=vres.programmatic_audits,
                    contact_sheet_path=vres.contact_sheet_path,
                    layout_stills=vres.layout_stills,
                )
                qa_report_dict = qa.model_dump(mode="json")
                qa_passed = qa.passed

                mp4_probe = probe_media(vres.mp4_path, ffprobe_bin=self.settings.ffprobe_bin)
                dur_ms = int(round(float(mp4_probe.get("duration_sec") or 0) * 1000))
                archived_specs = [
                    {
                        "src": vres.mp4_path,
                        "role": "video_preview" if stage == "preview" else "video_final",
                        "mime_type": "video/mp4",
                        "width_px": vres.width_px,
                        "height_px": vres.height_px,
                        "duration_ms": dur_ms,
                        "source_asset_ids": vres.source_asset_ids,
                        "metadata": vres.metadata,
                    },
                    {
                        "src": vres.cover_path,
                        "role": "cover",
                        "mime_type": "image/png",
                        "width_px": vres.width_px,
                        "height_px": vres.height_px,
                        "duration_ms": None,
                        "source_asset_ids": vres.source_asset_ids,
                        "metadata": {},
                    },
                    {
                        "src": vres.srt_path,
                        "role": "subtitles_srt",
                        "mime_type": "application/x-subrip",
                        "width_px": None,
                        "height_px": None,
                        "duration_ms": dur_ms,
                        "source_asset_ids": vres.source_asset_ids,
                        "metadata": {},
                    },
                    {
                        "src": vres.timeline_path,
                        "role": "timeline_json",
                        "mime_type": "application/json",
                        "width_px": None,
                        "height_px": None,
                        "duration_ms": dur_ms,
                        "source_asset_ids": vres.source_asset_ids,
                        "metadata": {},
                    },
                ]
                if vres.contact_sheet_path and vres.contact_sheet_path.exists():
                    archived_specs.append(
                        {
                            "src": vres.contact_sheet_path,
                            "role": "contact_sheet",
                            "mime_type": "image/png",
                            "width_px": None,
                            "height_px": None,
                            "duration_ms": dur_ms,
                            "source_asset_ids": vres.source_asset_ids,
                            "metadata": {},
                        }
                    )
                if vres.ass_path and vres.ass_path.exists():
                    archived_specs.append(
                        {
                            "src": vres.ass_path,
                            "role": "subtitles_ass",
                            "mime_type": "text/plain",
                            "width_px": None,
                            "height_px": None,
                            "duration_ms": dur_ms,
                            "source_asset_ids": vres.source_asset_ids,
                            "metadata": {"preset": out_plan.subtitle_preset},
                        }
                    )

            elif isinstance(out_plan, CarouselOutputPlan):
                cres = self.graphics_renderer.render_carousel(
                    plan=out_plan,
                    asset_paths=asset_paths,
                    asset_hashes=asset_hashes,
                    attempt_dir=attempt_dir,
                    stage=stage,
                    language=request.brief.language,
                )
                exp_w = cres.pages[0].width_px if cres.pages else out_plan.width_px
                exp_h = cres.pages[0].height_px if cres.pages else out_plan.height_px
                qa = verify_carousel_quality(
                    plan=out_plan,
                    plan_revision=plan_revision,
                    stage=stage,
                    result=cres,
                    expected_width=exp_w,
                    expected_height=exp_h,
                    strict_template=self.settings.strict_template_export,
                )
                qa_report_dict = qa.model_dump(mode="json")
                qa_passed = qa.passed

                for rp in cres.pages:
                    archived_specs.append(
                        {
                            "src": rp.png_path,
                            "role": f"card_page_{rp.order:02d}",
                            "mime_type": "image/png",
                            "width_px": rp.width_px,
                            "height_px": rp.height_px,
                            "duration_ms": None,
                            "source_asset_ids": rp.source_asset_ids,
                            "metadata": {
                                "page_id": rp.page_id,
                                "order": rp.order,
                                "cache_hit": rp.cache_hit,
                                "dom_overflow": rp.dom_overflow,
                            },
                        }
                    )
                archived_specs.append(
                    {
                        "src": cres.markdown_path,
                        "role": "carousel_markdown",
                        "mime_type": "text/markdown",
                        "width_px": None,
                        "height_px": None,
                        "duration_ms": None,
                        "source_asset_ids": cres.source_asset_ids,
                        "metadata": {},
                    }
                )
                archived_specs.append(
                    {
                        "src": cres.preview_html_path,
                        "role": "carousel_preview_html",
                        "mime_type": "text/html",
                        "width_px": None,
                        "height_px": None,
                        "duration_ms": None,
                        "source_asset_ids": cres.source_asset_ids,
                        "metadata": {},
                    }
                )

            elif isinstance(out_plan, ArticleOutputPlan):
                ares = self.graphics_renderer.render_article(
                    plan=out_plan,
                    asset_paths=asset_paths,
                    attempt_dir=attempt_dir,
                    stage=stage,
                    language=request.brief.language,
                )
                qa = verify_article_quality(
                    plan=out_plan,
                    plan_revision=plan_revision,
                    stage=stage,
                    result=ares,
                )
                qa_report_dict = qa.model_dump(mode="json")
                qa_passed = qa.passed

                archived_specs = [
                    {
                        "src": ares.markdown_path,
                        "role": "article_markdown",
                        "mime_type": "text/markdown",
                        "width_px": None,
                        "height_px": None,
                        "duration_ms": None,
                        "source_asset_ids": ares.source_asset_ids,
                        "metadata": {},
                    },
                    {
                        "src": ares.html_path,
                        "role": "article_html",
                        "mime_type": "text/html",
                        "width_px": None,
                        "height_px": None,
                        "duration_ms": None,
                        "source_asset_ids": ares.source_asset_ids,
                        "metadata": {},
                    },
                ]

            # Optional persona consistency evaluation via libs.profile_kit
            if request.persona_scores is not None:
                persona_rep = self.profiles.evaluate_persona(
                    dimension_scores=request.persona_scores,
                    redline_triggered=request.persona_redline_triggered,
                    blocking=request.persona_blocking,
                )
                persona_ok = bool(persona_rep.get("publish_allowed", True))
                qa_report_dict.setdefault("checks", []).append(
                    {
                        "code": "persona_consistency",
                        "category": "technical" if request.persona_blocking else "content_review",
                        "severity": "error" if not persona_ok else ("warning" if persona_rep["verdict"] != "consistent" else "info"),
                        "passed": persona_rep["verdict"] == "consistent",
                        "actual": {
                            "overall_score": persona_rep["overall_score"],
                            "verdict": persona_rep["verdict"],
                            "publish_allowed": persona_ok,
                        },
                        "target": {"verdict": "consistent", "blocking": request.persona_blocking},
                        "message": f"Persona consistency verdict={persona_rep['verdict']} (score={persona_rep['overall_score']}).",
                        "target_ref": {"profile_name": request.profile_name},
                    }
                )
                qa_report_dict.setdefault("measurements", {})["persona_consistency"] = persona_rep
                if not persona_ok:
                    qa_passed = False
                    qa_report_dict["passed"] = False

            # Atomically archive artifacts only if this worker still holds the valid lease!
            now = utc_now_iso()
            with self.db.transaction(immediate=True) as conn:
                if not self._owns_lease(conn, job_id):
                    return

                release_rev = 0
                if stage == "final" and qa_passed:
                    cur_rel = conn.execute(
                        "SELECT release_revision FROM jobs WHERE job_id = ?", (job_id,)
                    ).fetchone()["release_revision"]
                    release_rev = int(cur_rel) + 1
                    conn.execute(
                        "UPDATE jobs SET release_revision = ?, updated_at = ? WHERE job_id = ?",
                        (release_rev, now, job_id),
                    )

                archive_rel_dir = f"artifacts/{job_id}/{oid}/r{plan_revision}_{stage}"
                archive_abs_dir = self.assets.resolve_safe_path(project_id, archive_rel_dir)
                archive_abs_dir.mkdir(parents=True, exist_ok=True)

                # Replace any previous artifacts for the exact same (job_id, output_id, plan_revision, stage)
                conn.execute(
                    "DELETE FROM artifacts WHERE job_id = ? AND output_id = ? AND plan_revision = ? AND stage = ?",
                    (job_id, oid, plan_revision, stage),
                )

                for spec in archived_specs:
                    src_file: Path = spec["src"]
                    dst_file = archive_abs_dir / src_file.name
                    tmp_dst = archive_abs_dir / f".{src_file.name}.{secrets.token_hex(4)}.tmp"
                    shutil.copy2(src_file, tmp_dst)
                    os.replace(tmp_dst, dst_file)

                    art_id = f"art_{secrets.token_hex(6)}"
                    digest = sha256_file(dst_file)
                    relpath = f"{archive_rel_dir}/{dst_file.name}"
                    conn.execute(
                        """
                        INSERT INTO artifacts (
                            artifact_id, project_id, job_id, output_id, plan_revision,
                            release_revision, stage, role, mime_type, size_bytes, sha256,
                            width_px, height_px, duration_ms, source_asset_ids_json,
                            storage_relpath, metadata_json, created_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            art_id,
                            project_id,
                            job_id,
                            oid,
                            plan_revision,
                            release_rev,
                            stage,
                            spec["role"],
                            spec["mime_type"],
                            dst_file.stat().st_size,
                            digest,
                            spec["width_px"],
                            spec["height_px"],
                            spec["duration_ms"],
                            json_dumps(spec["source_asset_ids"]),
                            relpath,
                            json_dumps(spec["metadata"]),
                            now,
                        ),
                    )

                if not qa_passed:
                    next_out_status = "failed"
                    out_error = {
                        "code": "quality_check_failed",
                        "message": f"Output '{oid}' failed technical quality checks at stage '{stage}'.",
                        "failed_checks": [c for c in qa_report_dict.get("checks", []) if not c.get("passed")],
                    }
                elif stage == "preview":
                    next_out_status = "awaiting_approval"
                    out_error = None
                else:
                    next_out_status = "succeeded"
                    out_error = None

                conn.execute(
                    """
                    UPDATE outputs
                    SET status = ?, release_revision = CASE WHEN ? > 0 THEN ? ELSE release_revision END,
                        quality_report_json = ?, error_json = ?, updated_at = ?
                    WHERE job_id = ? AND output_id = ?
                    """,
                    (
                        next_out_status,
                        release_rev,
                        release_rev,
                        json_dumps(qa_report_dict),
                        json_dumps(out_error) if out_error else None,
                        now,
                        job_id,
                        oid,
                    ),
                )
                conn.execute(
                    """
                    UPDATE step_runs
                    SET status = ?, external_task_id = ?, provider_name = ?, cost_usd = ?,
                        result_json = ?, finished_at = ?
                    WHERE step_run_id = ?
                    """,
                    (
                        "succeeded" if qa_passed else "failed",
                        external_task_id,
                        provider_name,
                        cost_usd,
                        json_dumps({"stage": stage, "qa_passed": qa_passed}),
                        now,
                        step_run_id,
                    ),
                )
                self.db.emit_event(
                    conn,
                    job_id=job_id,
                    project_id=project_id,
                    event_type=f"output_{next_out_status}",
                    payload={
                        "output_id": oid,
                        "stage": stage,
                        "plan_revision": plan_revision,
                        "release_revision": release_rev,
                        "qa_passed": qa_passed,
                    },
                )

        except Exception as exc:
            now = utc_now_iso()
            err_obj = {"code": "render_error", "message": str(exc)}
            with self.db.transaction(immediate=True) as conn:
                if not self._owns_lease(conn, job_id):
                    return
                conn.execute(
                    "UPDATE outputs SET status = 'failed', error_json = ?, updated_at = ? WHERE job_id = ? AND output_id = ?",
                    (json_dumps(err_obj), now, job_id, oid),
                )
                conn.execute(
                    "UPDATE step_runs SET status = 'failed', error_json = ?, finished_at = ? WHERE step_run_id = ?",
                    (json_dumps(err_obj), now, step_run_id),
                )
                self.db.emit_event(
                    conn,
                    job_id=job_id,
                    project_id=project_id,
                    event_type="output_failed",
                    payload={"output_id": oid, "stage": stage, "error": err_obj},
                )

    def _mark_step_unknown_timeout(
        self,
        job_id: str,
        project_id: str,
        output_id: str,
        step_run_id: str,
        external_task_id: str,
        provider_name: str,
        error_msg: str,
    ) -> None:
        now = utc_now_iso()
        waiting = [
            {
                "code": "external_task_timeout_unknown",
                "output_id": output_id,
                "provider_name": provider_name,
                "external_task_id": external_task_id,
                "message": error_msg or "External provider timed out with unknown status. Confirm before re-billing.",
                "suggested_actions": ["retry", "cancel"],
            }
        ]
        with self.db.transaction(immediate=True) as conn:
            if not self._owns_lease(conn, job_id):
                return
            conn.execute(
                """
                UPDATE step_runs
                SET status = 'timeout_unknown', external_task_id = ?, provider_name = ?,
                    error_json = ?, finished_at = ?
                WHERE step_run_id = ?
                """,
                (external_task_id, provider_name, json_dumps({"message": error_msg}), now, step_run_id),
            )
            conn.execute(
                """
                UPDATE jobs
                SET status = 'waiting_for_input', waiting_fields_json = ?,
                    lease_owner = NULL, lease_expires_at = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (json_dumps(waiting), now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=project_id,
                event_type="external_timeout_unknown",
                payload=waiting[0],
            )

    def _finalize_job_pass(self, job_id: str, project_id: str, request: JobCreateRequest) -> None:
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            if not self._owns_lease(conn, job_id):
                return
            job_row = conn.execute("SELECT status, cancel_requested FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if job_row["status"] == "waiting_for_input":
                return
            out_rows = conn.execute("SELECT status FROM outputs WHERE job_id = ?", (job_id,)).fetchall()
            statuses = [r["status"] for r in out_rows]
            agg = aggregate_job_status(statuses, cancel_requested=bool(job_row["cancel_requested"]))
            stage = "preview" if agg == "awaiting_approval" else agg
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, current_stage = ?, lease_owner = NULL,
                    lease_expires_at = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (agg, stage, now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=project_id,
                event_type=f"job_{agg}",
                payload={"status": agg, "output_statuses": statuses},
            )


def run_cli() -> None:
    """Entry point for `maker-worker` standalone background process."""
    settings = Settings()
    settings.ensure_dirs()
    db = Database(settings.db_path)
    assets = AssetService(db, settings)
    worker = MakerWorker(db, settings, assets)
    print(f"[maker-worker] started worker_id={worker.worker_id} db={settings.db_path}")
    worker.run_forever()
