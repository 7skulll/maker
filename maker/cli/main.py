"""Maker REST commands and the local phase-one scene renderer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import typer

app = typer.Typer(help="Maker media production CLI")


class MakerClient:
    """Thin HTTP client shared by the CLI and Agent callers."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        *,
        project_token: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.project_token = project_token
        self._client = client or httpx.Client(base_url=self.base_url, timeout=60.0)

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h: dict[str, str] = {}
        if self.project_token:
            h["X-Project-Token"] = self.project_token
        if extra:
            h.update(extra)
        return h

    def create_project(self, name: str, project_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": name}
        if project_id:
            payload["project_id"] = project_id
        r = self._client.post("/v1/projects", json=payload, headers=self._headers())
        r.raise_for_status()
        return r.json()

    def upload_asset(
        self,
        project_id: str,
        file_path: Path,
        *,
        role_hint: str | None = None,
        asset_id: str | None = None,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {}
        if role_hint:
            data["role_hint"] = role_hint
        if asset_id:
            data["asset_id"] = asset_id
        with file_path.open("rb") as f:
            r = self._client.post(
                f"/v1/projects/{project_id}/assets",
                files={"file": (file_path.name, f)},
                data=data,
                headers=self._headers(),
            )
        r.raise_for_status()
        return r.json()

    def submit_job(
        self, project_id: str, request_payload: dict[str, Any], *, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        extra = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        r = self._client.post(
            f"/v1/projects/{project_id}/jobs",
            json=request_payload,
            headers=self._headers(extra),
        )
        r.raise_for_status()
        return r.json()

    def get_job(self, job_id: str) -> dict[str, Any]:
        r = self._client.get(f"/v1/jobs/{job_id}", headers=self._headers())
        r.raise_for_status()
        return r.json()

    def approve_job(
        self, job_id: str, *, stage: str, plan_revision: int, output_id: str | None = None, actor: str = "cli"
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "stage": stage,
            "plan_revision": plan_revision,
            "decision": "approve",
            "actor": actor,
        }
        if output_id:
            payload["output_id"] = output_id
        r = self._client.post(f"/v1/jobs/{job_id}/approvals", json=payload, headers=self._headers())
        r.raise_for_status()
        return r.json()

    def submit_revision(self, job_id: str, revision_payload: dict[str, Any]) -> dict[str, Any]:
        r = self._client.post(f"/v1/jobs/{job_id}/revisions", json=revision_payload, headers=self._headers())
        r.raise_for_status()
        return r.json()

    def get_manifest(self, job_id: str, *, output_id: str | None = None) -> dict[str, Any]:
        params = {"output_id": output_id} if output_id else None
        r = self._client.get(f"/v1/jobs/{job_id}/manifest", params=params, headers=self._headers())
        r.raise_for_status()
        return r.json()

    def download_artifact(self, artifact_id: str, output_path: Path) -> Path:
        r = self._client.get(f"/v1/artifacts/{artifact_id}", headers=self._headers())
        r.raise_for_status()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(r.content)
        return output_path

    def create_profile(
        self, project_id: str, name: str, *, dimensions: dict[str, str] | None = None
    ) -> dict[str, Any]:
        r = self._client.post(
            f"/v1/projects/{project_id}/profiles",
            json={"name": name, "dimensions": dimensions or {}},
            headers=self._headers(),
        )
        r.raise_for_status()
        return r.json()

    def list_profiles(self, project_id: str) -> dict[str, Any]:
        r = self._client.get(f"/v1/projects/{project_id}/profiles", headers=self._headers())
        r.raise_for_status()
        return r.json()

    def get_profile(self, project_id: str, name: str, *, layer: str | None = None) -> dict[str, Any]:
        params = {"layer": layer} if layer else None
        r = self._client.get(
            f"/v1/projects/{project_id}/profiles/{name}", params=params, headers=self._headers()
        )
        r.raise_for_status()
        return r.json()


@app.command("create-project")
def cmd_create_project(
    name: str,
    project_id: str | None = None,
    api_url: str = typer.Option("http://127.0.0.1:8000", envvar="MAKER_API_URL"),
) -> None:
    res = MakerClient(api_url).create_project(name=name, project_id=project_id)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("upload")
def cmd_upload(
    project_id: str,
    file_path: Path,
    role: str | None = None,
    token: str | None = typer.Option(None, envvar="MAKER_PROJECT_TOKEN"),
    api_url: str = typer.Option("http://127.0.0.1:8000", envvar="MAKER_API_URL"),
) -> None:
    res = MakerClient(api_url, project_token=token).upload_asset(project_id, file_path, role_hint=role)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("submit")
def cmd_submit(
    project_id: str,
    request_json: Path,
    idempotency_key: str | None = None,
    token: str | None = typer.Option(None, envvar="MAKER_PROJECT_TOKEN"),
    api_url: str = typer.Option("http://127.0.0.1:8000", envvar="MAKER_API_URL"),
) -> None:
    payload = json.loads(request_json.read_text(encoding="utf-8"))
    res = MakerClient(api_url, project_token=token).submit_job(
        project_id, payload, idempotency_key=idempotency_key
    )
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("status")
def cmd_status(
    job_id: str,
    token: str | None = typer.Option(None, envvar="MAKER_PROJECT_TOKEN"),
    api_url: str = typer.Option("http://127.0.0.1:8000", envvar="MAKER_API_URL"),
) -> None:
    res = MakerClient(api_url, project_token=token).get_job(job_id)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("approve")
def cmd_approve(
    job_id: str,
    stage: str = "preview",
    plan_revision: int = 1,
    output_id: str | None = None,
    token: str | None = typer.Option(None, envvar="MAKER_PROJECT_TOKEN"),
    api_url: str = typer.Option("http://127.0.0.1:8000", envvar="MAKER_API_URL"),
) -> None:
    res = MakerClient(api_url, project_token=token).approve_job(
        job_id, stage=stage, plan_revision=plan_revision, output_id=output_id
    )
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("manifest")
def cmd_manifest(
    job_id: str,
    output_id: str | None = None,
    token: str | None = typer.Option(None, envvar="MAKER_PROJECT_TOKEN"),
    api_url: str = typer.Option("http://127.0.0.1:8000", envvar="MAKER_API_URL"),
) -> None:
    res = MakerClient(api_url, project_token=token).get_manifest(job_id, output_id=output_id)
    typer.echo(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("render-leverage-demo")
def cmd_render_leverage_demo(
    output_dir: Path = typer.Argument(help="Local directory for the phase-one demo."),
    fps: int = typer.Option(12, min=1, max=60, help="Preview frame rate."),
    narration: Path | None = typer.Option(None, exists=True, dir_okay=False),
) -> None:
    """Render the built-in Maker 2D camera and visual design demo locally."""
    from maker.renderers.leverage_demo import render_demo

    typer.echo(render_demo(output_dir, fps=fps, narration=narration))
