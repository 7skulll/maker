"""FastAPI routes for Maker REST and SSE API."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sse_starlette.sse import EventSourceResponse

from maker.adapters.draft import import_draft_plan_response
from maker.contracts.errors import ForbiddenError
from maker.contracts.requests import (
    ApprovalPolicy,
    ApprovalRequest,
    AssetRef,
    GenerationPolicy,
    JobCreateRequest,
    PersonaCheckRequest,
    ProfileCreateRequest,
    ProfileDeltasRequest,
    ProfileDimensionUpdateRequest,
    ProfileMemoryRequest,
    ProjectCreateRequest,
    RevisionRequest,
)
from maker.jobs.state import JOB_TERMINAL_STATES

router = APIRouter(prefix="/v1")


def _extract_token(x_project_token: str | None, authorization: str | None) -> str | None:
    if x_project_token:
        return x_project_token
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def _check_project_auth(
    request: Request,
    project_id: str,
    x_project_token: str | None,
    authorization: str | None,
    x_project_id: str | None = None,
) -> None:
    if x_project_id is not None and x_project_id != project_id:
        raise ForbiddenError(
            "project_scope_mismatch",
            f"Header X-Project-Id '{x_project_id}' does not match resource project '{project_id}'",
        )
    token = _extract_token(x_project_token, authorization)
    if token is not None:
        request.app.state.projects.verify_project_token(project_id, token)


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/projects", status_code=201)
def create_project(req: ProjectCreateRequest, request: Request) -> dict[str, Any]:
    return request.app.state.projects.create_project(req)


@router.get("/projects")
def list_projects(request: Request) -> dict[str, Any]:
    return {"projects": request.app.state.projects.list_projects()}


@router.post("/projects/{project_id}/assets", status_code=201)
async def upload_asset(
    project_id: str,
    request: Request,
    file: UploadFile = File(...),
    role_hint: str | None = Form(default=None),
    allow_external_provider: bool = Form(default=False),
    asset_id: str | None = Form(default=None),
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    data = await file.read()
    return request.app.state.assets.upload_asset(
        project_id=project_id,
        filename=file.filename or "upload.bin",
        data=data,
        declared_mime=file.content_type,
        role_hint=role_hint,
        authorization={"allow_external_provider": allow_external_provider},
        asset_id=asset_id,
    )


@router.get("/projects/{project_id}/assets")
def list_assets(
    project_id: str,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return {"assets": request.app.state.assets.list_assets(project_id)}


@router.post("/projects/{project_id}/jobs", status_code=202)
def create_job(
    project_id: str,
    req: JobCreateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> JSONResponse:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    job_view, is_replay = request.app.state.jobs.create_job(
        project_id=project_id,
        request=req,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(
        status_code=202,
        content=job_view.model_dump(mode="json"),
        headers={"X-Idempotent-Replay": "true" if is_replay else "false"},
    )


@router.get("/projects/{project_id}/jobs")
def list_jobs(
    project_id: str,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return {"jobs": request.app.state.jobs.list_jobs(project_id)}


@router.post("/projects/{project_id}/draft/import")
def import_draft(
    project_id: str,
    body: dict[str, Any],
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> JSONResponse:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    plan_response = body.get("plan_response", body)
    assets_raw = body.get("assets") or []
    assets_refs = [AssetRef.model_validate(a) for a in assets_raw]
    approval = ApprovalPolicy.model_validate(body["approval"]) if "approval" in body else None
    generation = GenerationPolicy.model_validate(body["generation"]) if "generation" in body else None

    imported = import_draft_plan_response(
        plan_response,
        project_id=project_id,
        assets=assets_refs,
        approval=approval,
        generation=generation,
    )
    if not imported.ok or imported.request is None:
        status_map = {"need_input": 422, "rejected": 422, "error": 400}
        return JSONResponse(
            status_code=status_map.get(imported.status, 400),
            content={"status": imported.status, "diagnostics": imported.diagnostics},
        )

    job_view, _ = request.app.state.jobs.create_job(
        project_id=project_id,
        request=imported.request,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(
        status_code=202,
        content={"status": "accepted", "diagnostics": imported.diagnostics, "job": job_view.model_dump(mode="json")},
    )


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    job = request.app.state.jobs.get_job(job_id)
    _check_project_auth(request, job.project_id, x_project_token, authorization, x_project_id)
    return job.model_dump(mode="json")


@router.get("/jobs/{job_id}/events")
async def stream_job_events(
    job_id: str,
    request: Request,
    after_event_id: int = Query(default=0, ge=0),
    follow: bool = Query(default=False),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> EventSourceResponse:
    job = request.app.state.jobs.get_job(job_id)
    _check_project_auth(request, job.project_id, x_project_token, authorization, x_project_id)
    cursor = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else after_event_id

    async def event_generator():
        nonlocal cursor
        while True:
            if await request.is_disconnected():
                break
            events = request.app.state.jobs.list_events(job_id, after_event_id=cursor)
            for ev in events:
                cursor = ev["event_id"]
                yield {
                    "id": str(ev["event_id"]),
                    "event": ev["event_type"],
                    "data": json.dumps(ev, ensure_ascii=False),
                }
            if not follow:
                break
            cur_job = request.app.state.jobs.get_job(job_id)
            if cur_job.status in JOB_TERMINAL_STATES:
                break
            await asyncio.sleep(0.3)

    return EventSourceResponse(event_generator())


@router.post("/jobs/{job_id}/revisions")
def submit_revision(
    job_id: str,
    rev: RevisionRequest,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    job = request.app.state.jobs.get_job(job_id)
    _check_project_auth(request, job.project_id, x_project_token, authorization, x_project_id)
    return request.app.state.jobs.submit_revision(job_id, rev, project_id=job.project_id).model_dump(mode="json")


@router.post("/jobs/{job_id}/approvals")
def submit_approval(
    job_id: str,
    approval: ApprovalRequest,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    job = request.app.state.jobs.get_job(job_id)
    _check_project_auth(request, job.project_id, x_project_token, authorization, x_project_id)
    return request.app.state.jobs.submit_approval(job_id, approval, project_id=job.project_id).model_dump(mode="json")


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: str,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    job = request.app.state.jobs.get_job(job_id)
    _check_project_auth(request, job.project_id, x_project_token, authorization, x_project_id)
    return request.app.state.jobs.cancel_job(job_id, project_id=job.project_id).model_dump(mode="json")


@router.post("/jobs/{job_id}/retry")
def retry_job(
    job_id: str,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    job = request.app.state.jobs.get_job(job_id)
    _check_project_auth(request, job.project_id, x_project_token, authorization, x_project_id)
    return request.app.state.jobs.retry_job(job_id, project_id=job.project_id).model_dump(mode="json")


@router.get("/jobs/{job_id}/manifest")
def get_manifest(
    job_id: str,
    request: Request,
    output_id: str | None = Query(default=None),
    format: str = Query(default="json"),
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> Any:
    job = request.app.state.jobs.get_job(job_id)
    _check_project_auth(request, job.project_id, x_project_token, authorization, x_project_id)
    if format == "zip":
        zip_path = request.app.state.jobs.build_release_zip(job_id, output_id=output_id, project_id=job.project_id)
        return FileResponse(path=str(zip_path), media_type="application/zip", filename=zip_path.name)
    manifest = request.app.state.jobs.get_manifest(job_id, output_id=output_id, project_id=job.project_id)
    return manifest.model_dump(mode="json")


@router.get("/artifacts/{artifact_id}")
def download_artifact(
    artifact_id: str,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> FileResponse:
    path, row = request.app.state.jobs.get_artifact_file(artifact_id)
    _check_project_auth(request, row["project_id"], x_project_token, authorization, x_project_id)
    return FileResponse(path=str(path), media_type=row["mime_type"], filename=path.name)


# --- Creator / Account Profiles (powered by libs.profile_kit) ---


@router.post("/projects/{project_id}/profiles", status_code=201)
def create_profile(
    project_id: str,
    req: ProfileCreateRequest,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return request.app.state.profiles.create_profile(
        project_id=project_id,
        name=req.name,
        dimensions=req.dimensions,
        overwrite=req.overwrite,
    )


@router.get("/projects/{project_id}/profiles")
def list_project_profiles(
    project_id: str,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return {"profiles": request.app.state.profiles.list_profiles(project_id=project_id)}


@router.get("/projects/{project_id}/profiles/diff")
def diff_project_profiles(
    project_id: str,
    request: Request,
    name_a: str = Query(...),
    name_b: str = Query(...),
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return {"diffs": request.app.state.profiles.diff(project_id=project_id, name_a=name_a, name_b=name_b)}


@router.get("/projects/{project_id}/profiles/{name}")
def get_project_profile(
    project_id: str,
    name: str,
    request: Request,
    layer: str | None = Query(default=None),
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return request.app.state.profiles.get_profile(project_id=project_id, name=name, layer=layer)


@router.put("/projects/{project_id}/profiles/{name}/files/{filename}")
def update_profile_dimension(
    project_id: str,
    name: str,
    filename: str,
    req: ProfileDimensionUpdateRequest,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return request.app.state.profiles.update_dimension(
        project_id=project_id,
        name=name,
        filename=filename,
        content=req.content,
    )


@router.post("/projects/{project_id}/profiles/{name}/memory")
def append_profile_memory_entry(
    project_id: str,
    name: str,
    req: ProfileMemoryRequest,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    return request.app.state.profiles.append_memory(
        project_id=project_id,
        name=name,
        date_str=req.date_str,
        source=req.source,
        finding=req.finding,
        action_hint=req.action_hint,
        filename=req.filename,
        dedupe=req.dedupe,
    )


@router.post("/projects/{project_id}/profiles/{name}/deltas")
def apply_project_profile_deltas(
    project_id: str,
    name: str,
    req: ProfileDeltasRequest,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    results = request.app.state.profiles.apply_deltas(
        project_id=project_id,
        name=name,
        deltas=req.deltas,
        date_str=req.date_str,
        dry_run=req.dry_run,
        dedupe=req.dedupe,
    )
    return {"dry_run": req.dry_run, "results": results}


@router.post("/projects/{project_id}/profiles/{name}/persona-check")
def check_profile_persona(
    project_id: str,
    name: str,
    req: PersonaCheckRequest,
    request: Request,
    x_project_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_project_id: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_project_auth(request, project_id, x_project_token, authorization, x_project_id)
    # Ensure profile exists in this project
    request.app.state.profiles.get_profile(project_id=project_id, name=name)
    return request.app.state.profiles.evaluate_persona(
        dimension_scores=req.dimension_scores,
        redline_triggered=req.redline_triggered,
        blocking=req.blocking,
        weights=req.weights,
    )
