"""HTTP client used by Maker1 (Mac) to submit bundles to Maker2 (Windows GPU/CPU server) and pull results."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from maker.maker1.bundler import pack_bundle
from maker.protocol.render_bundle import JobProgress


class Maker2Client:
    """Thin HTTP client for communicating with a remote Maker2 render server over Tailscale/LAN."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        api_key: str | None = None,
        timeout_sec: float = 120.0,
        client: httpx.Client | None = None,
    ) -> None:
        resolved_url = (base_url or os.environ.get("MAKER2_URL") or "http://127.0.0.1:8090").rstrip("/")
        self.base_url = resolved_url
        self.api_key = api_key if api_key is not None else os.environ.get("MAKER2_API_KEY", "").strip()
        self._owns_client = client is None
        self._client = client or httpx.Client(base_url=self.base_url, timeout=timeout_sec)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Maker2Client:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key} if self.api_key else {}

    def health(self) -> dict[str, Any]:
        r = self._client.get("/v1/health", headers=self._headers())
        r.raise_for_status()
        return r.json()

    def submit_bundle(
        self,
        bundle_path: Path,
        *,
        render_mode: str | None = None,
        encoder: str | None = None,
        workers: int | None = None,
    ) -> JobProgress:
        """Upload a bundle directory (auto-packed to zip) or an existing .zip to Maker2."""
        bundle_path = Path(bundle_path).resolve()
        tmp_zip: Path | None = None
        if bundle_path.is_dir():
            from .motion_gate import require_review
            require_review(bundle_path, render_mode)
            tmp_zip = pack_bundle(bundle_path)
            zip_to_send = tmp_zip
        elif bundle_path.is_file() and bundle_path.suffix.lower() == ".zip":
            from .motion_gate import verify_release
            verify_release(bundle_path, render_mode)
            zip_to_send = bundle_path
        else:
            raise ValueError(f"bundle_path must be a directory or .zip file: {bundle_path}")

        data: dict[str, str] = {}
        if render_mode:
            data["render_mode"] = render_mode
        if encoder:
            data["encoder"] = encoder
        if workers is not None:
            data["workers"] = str(workers)

        try:
            with zip_to_send.open("rb") as fh:
                r = self._client.post(
                    "/v1/jobs",
                    files={"bundle": (zip_to_send.name, fh, "application/zip")},
                    data=data,
                    headers=self._headers(),
                )
            r.raise_for_status()
            return JobProgress.model_validate(r.json())
        finally:
            if tmp_zip is not None and tmp_zip.exists():
                tmp_zip.unlink(missing_ok=True)

    def get_job(self, job_id: str) -> JobProgress:
        r = self._client.get(f"/v1/jobs/{job_id}", headers=self._headers())
        r.raise_for_status()
        return JobProgress.model_validate(r.json())

    def list_jobs(self) -> list[JobProgress]:
        r = self._client.get("/v1/jobs", headers=self._headers())
        r.raise_for_status()
        return [JobProgress.model_validate(item) for item in r.json()]

    def wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval_sec: float = 2.0,
        timeout_sec: float = 3600.0,
        on_progress: Callable[[JobProgress], None] | None = None,
    ) -> JobProgress:
        deadline = time.monotonic() + timeout_sec
        last_key: tuple[Any, ...] | None = None
        while True:
            prog = self.get_job(job_id)
            key = (prog.status, prog.stage, prog.current_act, round(prog.progress_pct, 1))
            if on_progress and key != last_key:
                on_progress(prog)
                last_key = key
            if prog.status in {"succeeded", "failed", "canceled", "waiting_blender"}:
                return prog
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for Maker2 job {job_id}")
            time.sleep(poll_interval_sec)

    def download_artifact(self, job_id: str, artifact_name: str, output_path: Path) -> Path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with self._client.stream(
            "GET",
            f"/v1/jobs/{job_id}/artifacts/{artifact_name}",
            headers=self._headers(),
        ) as r:
            r.raise_for_status()
            with output_path.open("wb") as fh:
                for chunk in r.iter_bytes(chunk_size=1024 * 256):
                    fh.write(chunk)
        return output_path

    def pull_deliverables(
        self,
        job_id: str,
        out_dir: Path,
        *,
        contact_sheet_only: bool = False,
    ) -> dict[str, Path]:
        """Download finished artifacts (all deliverables, or only contact_sheet + qa for fast remote review)."""
        prog = self.get_job(job_id)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        downloaded: dict[str, Path] = {}
        for key, filename in prog.artifacts.items():
            if contact_sheet_only and not key.startswith("blender_") and key not in {"contact_sheet", "qa_report", "motion_peaks"}:
                continue
            downloaded[key] = self.download_artifact(job_id, filename, out_dir / filename)
        return downloaded
