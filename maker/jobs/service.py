"""Job service: idempotent creation, revisions, approvals, cancel/retry, manifest, and release ZIP."""

from __future__ import annotations

import hashlib
import secrets
import zipfile
from pathlib import Path
from typing import Any

from libs.core import write_json

from maker.adapters.providers import ProviderManager
from maker.assets.service import AssetService
from maker.config import Settings
from maker.contracts.errors import ConflictError, ForbiddenError, NotFoundError, ValidationDomainError
from maker.contracts.outputs import ArtifactEntry, ArtifactManifest, JobStatusView, OutputStatusView
from maker.contracts.requests import ApprovalRequest, AssetRef, JobCreateRequest, RevisionRequest
from maker.db import Database, json_dumps, json_loads, utc_now_iso
from maker.jobs.state import compute_next_actions


def canonical_request_hash(req: JobCreateRequest) -> str:
    payload = req.model_dump(mode="json", exclude={"project_id"})
    return hashlib.sha256(json_dumps(payload).encode("utf-8")).hexdigest()


class JobService:
    """Manages job lifecycle operations, idempotency, versioning, and delivery manifests."""

    def __init__(
        self,
        db: Database,
        settings: Settings,
        assets: AssetService,
        providers: ProviderManager | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.assets = assets
        self.providers = providers

    def create_job(
        self,
        *,
        project_id: str,
        request: JobCreateRequest,
        idempotency_key: str | None = None,
    ) -> tuple[JobStatusView, bool]:
        """Create a job with project-level idempotency. Returns (job_view, is_replay)."""
        req_with_proj = request.model_copy(update={"project_id": project_id})
        req_hash = canonical_request_hash(req_with_proj)
        now = utc_now_iso()

        with self.db.transaction(immediate=True) as conn:
            proj = conn.execute(
                "SELECT project_id FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
            if proj is None:
                raise NotFoundError("project_not_found", f"Project '{project_id}' not found")

            if idempotency_key:
                existing = conn.execute(
                    "SELECT job_id, request_canonical_hash FROM jobs WHERE project_id = ? AND idempotency_key = ?",
                    (project_id, idempotency_key),
                ).fetchone()
                if existing is not None:
                    if existing["request_canonical_hash"] == req_hash:
                        job_id = existing["job_id"]
                        # Replay existing job
                        return self.get_job(job_id, project_id=project_id), True
                    raise ConflictError(
                        "idempotency_conflict",
                        f"Idempotency-Key '{idempotency_key}' was already used with different request parameters.",
                        {"idempotency_key": idempotency_key, "existing_job_id": existing["job_id"]},
                    )

            job_id = f"job_{secrets.token_hex(6)}"
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, project_id, idempotency_key, request_canonical_hash,
                    request_json, source_brief_json, status, current_stage,
                    plan_revision, release_revision, waiting_fields_json,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, '[]', ?, ?)
                """,
                (
                    job_id,
                    project_id,
                    idempotency_key,
                    req_hash,
                    json_dumps(req_with_proj.model_dump(mode="json")),
                    json_dumps(req_with_proj.source_brief.model_dump(mode="json"))
                    if req_with_proj.source_brief
                    else None,
                    "queued",
                    "validating",
                    now,
                    now,
                ),
            )
            for out_spec in req_with_proj.outputs:
                conn.execute(
                    """
                    INSERT INTO outputs (
                        job_id, output_id, project_id, kind, spec_json, status,
                        plan_revision, release_revision, plan_approved_revision,
                        preview_approved_revision, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, 'queued', 0, 0, 0, 0, ?)
                    """,
                    (
                        job_id,
                        out_spec.output_id,
                        project_id,
                        out_spec.kind,
                        json_dumps(out_spec.model_dump(mode="json")),
                        now,
                    ),
                )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=project_id,
                event_type="job_queued",
                payload={"status": "queued", "output_ids": [o.output_id for o in req_with_proj.outputs]},
            )

        return self.get_job(job_id, project_id=project_id), False

    def get_job(self, job_id: str, *, project_id: str | None = None) -> JobStatusView:
        with self.db.read_conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("job_not_found", f"Job '{job_id}' not found")
            if project_id is not None and row["project_id"] != project_id:
                raise ForbiddenError("project_access_denied", "Job belongs to a different project")

            out_rows = conn.execute(
                "SELECT * FROM outputs WHERE job_id = ? ORDER BY output_id", (job_id,)
            ).fetchall()
            art_rows = conn.execute(
                "SELECT * FROM artifacts WHERE job_id = ? ORDER BY created_at ASC", (job_id,)
            ).fetchall()
            plan_row = conn.execute(
                "SELECT plan_json FROM plan_revisions WHERE job_id = ? AND plan_revision = ?",
                (job_id, row["plan_revision"]),
            ).fetchone()

        artifacts_by_output: dict[str, list[ArtifactEntry]] = {}
        for a in art_rows:
            entry = self._artifact_row_to_entry(a)
            artifacts_by_output.setdefault(a["output_id"], []).append(entry)

        outputs_map: dict[str, OutputStatusView] = {}
        for o in out_rows:
            outputs_map[o["output_id"]] = OutputStatusView(
                output_id=o["output_id"],
                kind=o["kind"],
                status=o["status"],
                plan_revision=int(o["plan_revision"]),
                release_revision=int(o["release_revision"]),
                plan_approved_revision=int(o["plan_approved_revision"]),
                preview_approved_revision=int(o["preview_approved_revision"]),
                quality_report=json_loads(o["quality_report_json"]),
                error=json_loads(o["error_json"]),
                artifacts=artifacts_by_output.get(o["output_id"], []),
            )

        return JobStatusView(
            job_id=row["job_id"],
            project_id=row["project_id"],
            status=row["status"],
            current_stage=row["current_stage"],
            plan_revision=int(row["plan_revision"]),
            release_revision=int(row["release_revision"]),
            source_brief=json_loads(row["source_brief_json"]),
            waiting_fields=json_loads(row["waiting_fields_json"], []),
            next_actions=compute_next_actions(row["status"], row["current_stage"]),
            error=json_loads(row["error_json"]),
            outputs=outputs_map,
            plan=json_loads(plan_row["plan_json"]) if plan_row else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_jobs(self, project_id: str) -> list[dict[str, Any]]:
        with self.db.read_conn() as conn:
            rows = conn.execute(
                "SELECT job_id, project_id, status, current_stage, plan_revision, release_revision, created_at, updated_at "
                "FROM jobs WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def submit_revision(
        self, job_id: str, rev: RevisionRequest, *, project_id: str | None = None
    ) -> JobStatusView:
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("job_not_found", f"Job '{job_id}' not found")
            if project_id is not None and row["project_id"] != project_id:
                raise ForbiddenError("project_access_denied", "Job belongs to a different project")

            current_rev = int(row["plan_revision"])
            if rev.base_plan_revision != current_rev:
                raise ConflictError(
                    "stale_revision",
                    f"base_plan_revision={rev.base_plan_revision} does not match current plan_revision={current_rev}",
                    {"expected_plan_revision": current_rev, "provided": rev.base_plan_revision},
                )

            req_dict = json_loads(row["request_json"])
            # Apply asset additions / replacements
            assets_list: list[dict[str, Any]] = list(req_dict.get("assets", []))
            if rev.replace_assets:
                for item in assets_list:
                    old_id = item.get("asset_id")
                    if old_id in rev.replace_assets:
                        item["asset_id"] = rev.replace_assets[old_id]
                # Also update locked_asset_ids if replaced
                locked_ids = req_dict.get("brief", {}).get("locked_asset_ids", [])
                req_dict["brief"]["locked_asset_ids"] = [
                    rev.replace_assets.get(x, x) for x in locked_ids
                ]

            if rev.add_assets:
                for new_ref in rev.add_assets:
                    assets_list.append(new_ref.model_dump(mode="json"))
            req_dict["assets"] = assets_list

            # Apply brief patches
            if rev.brief_patch:
                req_dict["brief"].update(rev.brief_patch)

            # Apply output spec patches
            if rev.output_spec_patch:
                for out_item in req_dict.get("outputs", []):
                    oid = out_item.get("output_id")
                    if oid in rev.output_spec_patch:
                        out_item.update(rev.output_spec_patch[oid])

            # Validate updated request contract
            try:
                validated_req = JobCreateRequest.model_validate(req_dict)
            except Exception as exc:
                raise ValidationDomainError("invalid_revision_request", str(exc)) from exc

            # Persist pending page_edits / clip_edits in job error_json? Better: store in a dedicated revision metadata record
            # We encode pending edits in waiting_fields_json? No — store cleanly in plan_revisions or a special key in request_json?
            # Let's store validated_req in request_json and emit a revision event; pass edits via a pending_edits field in a sidecar json file or table.
            # Simplest & transactional: store in job_events as `revision_submitted` with page_edits & clip_edits so worker reads latest revision_submitted!
            conn.execute(
                """
                UPDATE jobs
                SET request_json = ?, status = 'queued', current_stage = 'planning',
                    waiting_fields_json = '[]', error_json = NULL,
                    cancel_requested = 0, lease_owner = NULL, lease_expires_at = NULL,
                    updated_at = ?
                WHERE job_id = ?
                """,
                (json_dumps(validated_req.model_dump(mode="json")), now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=row["project_id"],
                event_type="revision_submitted",
                payload={
                    "base_plan_revision": current_rev,
                    "output_id": rev.output_id,
                    "page_edits": rev.page_edits,
                    "clip_edits": rev.clip_edits,
                    "replace_assets": rev.replace_assets,
                    "actor": rev.actor,
                },
            )

        return self.get_job(job_id)

    def submit_approval(
        self, job_id: str, approval: ApprovalRequest, *, project_id: str | None = None
    ) -> JobStatusView:
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("job_not_found", f"Job '{job_id}' not found")
            if project_id is not None and row["project_id"] != project_id:
                raise ForbiddenError("project_access_denied", "Job belongs to a different project")

            current_rev = int(row["plan_revision"])
            if approval.plan_revision != current_rev:
                raise ConflictError(
                    "stale_approval",
                    f"Approval plan_revision={approval.plan_revision} is stale; current plan_revision={current_rev}",
                    {"expected_plan_revision": current_rev, "provided": approval.plan_revision},
                )

            if approval.output_id:
                target_outputs = conn.execute(
                    "SELECT * FROM outputs WHERE job_id = ? AND output_id = ?",
                    (job_id, approval.output_id),
                ).fetchall()
                if not target_outputs:
                    raise NotFoundError(
                        "output_not_found",
                        f"Output '{approval.output_id}' not found in job '{job_id}'",
                    )
            else:
                target_outputs = conn.execute(
                    "SELECT * FROM outputs WHERE job_id = ?", (job_id,)
                ).fetchall()

            # Check per-output revision match for preview approval
            for out_r in target_outputs:
                out_rev = int(out_r["plan_revision"])
                if approval.output_id and out_rev != approval.plan_revision:
                    raise ConflictError(
                        "stale_output_approval",
                        f"Output '{out_r['output_id']}' is at revision {out_rev}, not {approval.plan_revision}",
                    )

            approval_id = f"apr_{secrets.token_hex(6)}"
            conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, job_id, output_id, stage, plan_revision, decision, actor, note, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval_id,
                    job_id,
                    approval.output_id,
                    approval.stage,
                    approval.plan_revision,
                    approval.decision,
                    approval.actor,
                    approval.note,
                    now,
                ),
            )

            if approval.decision == "approve":
                col = "plan_approved_revision" if approval.stage == "plan" else "preview_approved_revision"
                next_stage = "rendering_preview" if approval.stage == "plan" else "rendering_final"
                for out_r in target_outputs:
                    # Only advance outputs that aren't already succeeded at this revision
                    if out_r["status"] == "succeeded" and int(out_r["plan_revision"]) == current_rev:
                        continue
                    conn.execute(
                        f"UPDATE outputs SET {col} = ?, status = 'queued', updated_at = ? "
                        "WHERE job_id = ? AND output_id = ?",
                        (current_rev, now, job_id, out_r["output_id"]),
                    )
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued', current_stage = ?, lease_owner = NULL,
                        lease_expires_at = NULL, updated_at = ?
                    WHERE job_id = ?
                    """,
                    (next_stage, now, job_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'waiting_for_input',
                        waiting_fields_json = ?,
                        updated_at = ?
                    WHERE job_id = ?
                    """,
                    (
                        json_dumps(
                            [
                                {
                                    "code": "approval_rejected",
                                    "stage": approval.stage,
                                    "output_id": approval.output_id,
                                    "note": approval.note or "Rejected by reviewer",
                                }
                            ]
                        ),
                        now,
                        job_id,
                    ),
                )

            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=row["project_id"],
                event_type="approval_recorded",
                payload={
                    "approval_id": approval_id,
                    "stage": approval.stage,
                    "plan_revision": approval.plan_revision,
                    "output_id": approval.output_id,
                    "decision": approval.decision,
                    "actor": approval.actor,
                },
            )

        return self.get_job(job_id)

    def cancel_job(self, job_id: str, *, project_id: str | None = None) -> JobStatusView:
        now = utc_now_iso()
        external_cancellations: list[dict[str, Any]] = []
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("job_not_found", f"Job '{job_id}' not found")
            if project_id is not None and row["project_id"] != project_id:
                raise ForbiddenError("project_access_denied", "Job belongs to a different project")

            # Attempt to cancel any active external provider tasks
            ext_rows = conn.execute(
                "SELECT step_run_id, external_task_id FROM step_runs WHERE job_id = ? AND external_task_id IS NOT NULL",
                (job_id,),
            ).fetchall()
            if self.providers:
                for er in ext_rows:
                    res = self.providers.cancel_external_task(er["external_task_id"])
                    external_cancellations.append({"external_task_id": er["external_task_id"], "result": res})

            conn.execute(
                """
                UPDATE outputs SET status = 'canceled', updated_at = ?
                WHERE job_id = ? AND status NOT IN ('succeeded', 'failed')
                """,
                (now, job_id),
            )
            conn.execute(
                """
                UPDATE jobs
                SET cancel_requested = 1, status = 'canceled', lease_owner = NULL,
                    lease_expires_at = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=row["project_id"],
                event_type="job_canceled",
                payload={"external_cancellations": external_cancellations},
            )
        return self.get_job(job_id)

    def retry_job(self, job_id: str, *, project_id: str | None = None) -> JobStatusView:
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("job_not_found", f"Job '{job_id}' not found")
            if project_id is not None and row["project_id"] != project_id:
                raise ForbiddenError("project_access_denied", "Job belongs to a different project")

            # Only re-queue outputs that did NOT already succeed!
            conn.execute(
                """
                UPDATE outputs SET status = 'queued', error_json = NULL, updated_at = ?
                WHERE job_id = ? AND status != 'succeeded'
                """,
                (now, job_id),
            )
            conn.execute(
                """
                UPDATE jobs
                SET status = 'queued', cancel_requested = 0, error_json = NULL,
                    lease_owner = NULL, lease_expires_at = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (now, job_id),
            )
            self.db.emit_event(
                conn,
                job_id=job_id,
                project_id=row["project_id"],
                event_type="job_retried",
                payload={"plan_revision": int(row["plan_revision"])},
            )
        return self.get_job(job_id)

    def get_manifest(
        self, job_id: str, *, output_id: str | None = None, project_id: str | None = None
    ) -> ArtifactManifest:
        with self.db.read_conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("job_not_found", f"Job '{job_id}' not found")
            if project_id is not None and row["project_id"] != project_id:
                raise ForbiddenError("project_access_denied", "Job belongs to a different project")

            out_rows = conn.execute(
                "SELECT * FROM outputs WHERE job_id = ?" + (" AND output_id = ?" if output_id else ""),
                (job_id, output_id) if output_id else (job_id,),
            ).fetchall()
            art_rows = conn.execute(
                "SELECT * FROM artifacts WHERE job_id = ?"
                + (" AND output_id = ?" if output_id else "")
                + " ORDER BY created_at ASC",
                (job_id, output_id) if output_id else (job_id,),
            ).fetchall()

        outputs_summary: dict[str, dict[str, Any]] = {}
        for o in out_rows:
            outputs_summary[o["output_id"]] = {
                "kind": o["kind"],
                "status": o["status"],
                "plan_revision": int(o["plan_revision"]),
                "release_revision": int(o["release_revision"]),
                "quality_report": json_loads(o["quality_report_json"]),
            }

        return ArtifactManifest(
            project_id=row["project_id"],
            job_id=row["job_id"],
            output_id=output_id,
            plan_revision=int(row["plan_revision"]),
            release_revision=int(row["release_revision"]),
            source_brief=json_loads(row["source_brief_json"]),
            outputs=outputs_summary,
            artifacts=[self._artifact_row_to_entry(a) for a in art_rows],
        )

    def build_release_zip(
        self, job_id: str, *, output_id: str | None = None, project_id: str | None = None
    ) -> Path:
        manifest = self.get_manifest(job_id, output_id=output_id, project_id=project_id)
        with self.db.read_conn() as conn:
            art_rows = conn.execute(
                """
                SELECT a.*
                FROM artifacts a
                JOIN outputs o
                  ON a.job_id = o.job_id
                 AND a.output_id = o.output_id
                 AND a.plan_revision = o.plan_revision
                WHERE a.job_id = ? AND a.stage = 'final'
                """
                + (" AND a.output_id = ?" if output_id else "")
                + " ORDER BY a.created_at ASC",
                (job_id, output_id) if output_id else (job_id,),
            ).fetchall()

        bundle_dir = self.assets.project_root(manifest.project_id) / "bundles" / job_id
        bundle_dir.mkdir(parents=True, exist_ok=True)
        suffix = f"_{output_id}" if output_id else ""
        zip_path = bundle_dir / f"release_r{manifest.release_revision}{suffix}.zip"
        manifest_path = bundle_dir / f"manifest_r{manifest.release_revision}{suffix}.json"
        write_json(manifest_path, manifest.model_dump(mode="json"))

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(manifest_path, arcname="manifest.json")
            for a in art_rows:
                fpath = self.assets.resolve_safe_path(a["project_id"], a["storage_relpath"])
                if fpath.exists():
                    zf.write(fpath, arcname=f"{a['output_id']}/{fpath.name}")
        return zip_path

    def get_artifact_file(
        self, artifact_id: str, *, project_id: str | None = None
    ) -> tuple[Path, dict[str, Any]]:
        with self.db.read_conn() as conn:
            row = conn.execute("SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,)).fetchone()
        if row is None:
            raise NotFoundError("artifact_not_found", f"Artifact '{artifact_id}' not found")
        if project_id is not None and row["project_id"] != project_id:
            raise ForbiddenError(
                "project_access_denied",
                f"Artifact '{artifact_id}' belongs to a different project",
            )
        path = self.assets.resolve_safe_path(row["project_id"], row["storage_relpath"])
        if not path.exists():
            raise NotFoundError("artifact_file_missing", f"Artifact file for '{artifact_id}' is missing on disk")
        return path, dict(row)

    def list_events(
        self, job_id: str, *, after_event_id: int = 0, project_id: str | None = None
    ) -> list[dict[str, Any]]:
        with self.db.read_conn() as conn:
            job_row = conn.execute("SELECT project_id FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if job_row is None:
                raise NotFoundError("job_not_found", f"Job '{job_id}' not found")
            if project_id is not None and job_row["project_id"] != project_id:
                raise ForbiddenError("project_access_denied", "Job belongs to a different project")
            rows = conn.execute(
                "SELECT event_id, job_id, event_type, payload_json, created_at FROM job_events "
                "WHERE job_id = ? AND event_id > ? ORDER BY event_id ASC",
                (job_id, after_event_id),
            ).fetchall()
        return [
            {
                "event_id": int(r["event_id"]),
                "job_id": r["job_id"],
                "event_type": r["event_type"],
                "payload": json_loads(r["payload_json"], {}),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def _artifact_row_to_entry(self, row: Any) -> ArtifactEntry:
        return ArtifactEntry(
            artifact_id=row["artifact_id"],
            output_id=row["output_id"],
            stage=row["stage"],
            role=row["role"],
            mime_type=row["mime_type"],
            size_bytes=int(row["size_bytes"]),
            sha256=row["sha256"],
            width_px=row["width_px"],
            height_px=row["height_px"],
            duration_ms=row["duration_ms"],
            source_asset_ids=json_loads(row["source_asset_ids_json"], []),
            download_url=f"/v1/artifacts/{row['artifact_id']}",
            metadata=json_loads(row["metadata_json"], {}),
        )
