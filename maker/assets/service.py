"""Project isolation and Asset Service (upload, magic/MIME detection, probing via libs, SHA-256 dedupe)."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any

import filetype
from PIL import Image

from libs.guard_kit import validate_path_scope
from libs.media_kit import probe_audio, probe_media

from maker.config import Settings
from maker.contracts.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    QuotaExceededError,
    ValidationDomainError,
)
from maker.contracts.requests import ProjectCreateRequest
from maker.db import Database, json_dumps, json_loads, utc_now_iso


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class ProjectService:
    """Manages projects and project-level authorization."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def create_project(self, req: ProjectCreateRequest) -> dict[str, Any]:
        project_id = req.project_id or f"prj_{secrets.token_hex(6)}"
        api_token = f"mkr_{secrets.token_urlsafe(24)}"
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            existing = conn.execute(
                "SELECT project_id FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
            if existing is not None:
                raise ConflictError("project_exists", f"Project '{project_id}' already exists")
            conn.execute(
                """
                INSERT INTO projects (
                    project_id, name, api_token, allow_external_providers,
                    budget_limit_usd, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    req.name,
                    api_token,
                    1 if req.allow_external_providers else 0,
                    req.budget_limit_usd,
                    now,
                    now,
                ),
            )
        (self.settings.projects_dir / project_id).mkdir(parents=True, exist_ok=True)
        return {
            "project_id": project_id,
            "name": req.name,
            "api_token": api_token,
            "allow_external_providers": req.allow_external_providers,
            "budget_limit_usd": req.budget_limit_usd,
            "created_at": now,
            "updated_at": now,
        }

    def get_project(self, project_id: str) -> dict[str, Any]:
        with self.db.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError("project_not_found", f"Project '{project_id}' not found")
        return {
            "project_id": row["project_id"],
            "name": row["name"],
            "api_token": row["api_token"],
            "allow_external_providers": bool(row["allow_external_providers"]),
            "budget_limit_usd": float(row["budget_limit_usd"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_projects(self) -> list[dict[str, Any]]:
        with self.db.read_conn() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        return [
            {
                "project_id": r["project_id"],
                "name": r["name"],
                "allow_external_providers": bool(r["allow_external_providers"]),
                "budget_limit_usd": float(r["budget_limit_usd"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def verify_project_token(self, project_id: str, token: str | None) -> dict[str, Any]:
        """Verify project token when provided, enforcing cross-project isolation."""
        project = self.get_project(project_id)
        if token is not None and token != project["api_token"]:
            raise ForbiddenError(
                "project_access_denied",
                f"Invalid token for project '{project_id}'",
                {"project_id": project_id},
            )
        return project


class AssetService:
    """Handles upload, MIME/magic detection, probing via libs.media_kit, quota enforcement, and dedupe."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def project_root(self, project_id: str) -> Path:
        root = (self.settings.projects_dir / project_id).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def resolve_safe_path(self, project_id: str, relpath: str) -> Path:
        root = self.project_root(project_id)
        candidate = (root / relpath).resolve()
        check = validate_path_scope(str(candidate), [str(root)], check_sensitive=False)
        if not check.get("allowed", False):
            raise ForbiddenError(
                "path_scope_violation",
                "Asset path escapes project directory",
                {"reasons": check.get("reasons", [])},
            )
        return candidate

    def _detect_mime_and_kind(self, filename: str, data: bytes, declared_mime: str | None) -> tuple[str, str]:
        kind_guess = filetype.guess(data)
        mime = kind_guess.mime if kind_guess else None
        ext = Path(filename).suffix.lower()

        if not mime:
            if ext in {".ttf", ".otf", ".ttc", ".woff", ".woff2"}:
                mime = "font/ttf" if ext in {".ttf", ".ttc"} else "font/otf"
            elif ext in {".srt"}:
                mime = "application/x-subrip"
            elif ext in {".vtt"}:
                mime = "text/vtt"
            elif ext in {".md", ".markdown"}:
                mime = "text/markdown"
            elif ext in {".json"}:
                mime = "application/json"
            elif ext in {".txt"}:
                mime = "text/plain"
            else:
                guessed, _ = mimetypes.guess_type(filename)
                mime = guessed or declared_mime or "application/octet-stream"

        if mime.startswith("image/"):
            return mime, "image"
        if mime.startswith("video/"):
            return mime, "video"
        if mime.startswith("audio/"):
            return mime, "audio"
        if mime.startswith("font/") or ext in {".ttf", ".otf", ".ttc"}:
            return mime, "font"
        if ext in {".srt", ".vtt", ".ass"}:
            return mime, "subtitle"
        if mime in {"application/json", "text/markdown", "text/plain"}:
            return mime, "document"
        return mime, "other"

    def upload_asset(
        self,
        *,
        project_id: str,
        filename: str,
        data: bytes,
        declared_mime: str | None = None,
        role_hint: str | None = None,
        authorization: dict[str, Any] | None = None,
        asset_id: str | None = None,
    ) -> dict[str, Any]:
        # Ensure project exists
        with self.db.read_conn() as conn:
            if conn.execute("SELECT 1 FROM projects WHERE project_id = ?", (project_id,)).fetchone() is None:
                raise NotFoundError("project_not_found", f"Project '{project_id}' not found")

        size_bytes = len(data)
        if size_bytes == 0:
            raise ValidationDomainError("empty_asset", "Uploaded file is empty")
        if size_bytes > self.settings.max_upload_bytes:
            raise QuotaExceededError(
                "asset_too_large",
                f"Upload size {size_bytes} exceeds limit {self.settings.max_upload_bytes}",
                {"size_bytes": size_bytes, "limit_bytes": self.settings.max_upload_bytes},
            )

        digest = sha256_bytes(data)
        safe_name = Path(filename or "upload.bin").name
        ext = Path(safe_name).suffix.lower() or ".bin"
        mime_type, media_kind = self._detect_mime_and_kind(safe_name, data, declared_mime)

        # Deduplicated blob storage path per project
        relpath = f"blobs/{digest[:2]}/{digest}{ext}"
        blob_path = self.resolve_safe_path(project_id, relpath)
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        if not blob_path.exists():
            fd, tmp_name = tempfile.mkstemp(prefix=".upload_", dir=str(blob_path.parent))
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_name, blob_path)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise

        width_px: int | None = None
        height_px: int | None = None
        duration_ms: int | None = None
        codec_info: dict[str, Any] = {}
        probe_info: dict[str, Any] = {}

        # Probe media metadata & enforce pixel/duration quotas
        if media_kind == "image":
            try:
                with Image.open(blob_path) as img:
                    width_px, height_px = img.size
                    pixels = width_px * height_px
                    if pixels > self.settings.max_image_pixels:
                        raise QuotaExceededError(
                            "image_pixels_exceeded",
                            f"Image pixels {pixels} exceed limit {self.settings.max_image_pixels}",
                            {"pixels": pixels, "limit": self.settings.max_image_pixels},
                        )
                    codec_info = {"format": img.format, "mode": img.mode}
                    probe_info = {"width_px": width_px, "height_px": height_px, "format": img.format}
            except QuotaExceededError:
                raise
            except Exception as exc:
                raise ValidationDomainError(
                    "invalid_image", f"Unable to decode image '{safe_name}': {exc}"
                ) from exc
        elif media_kind == "video":
            try:
                probe_info = probe_media(blob_path, ffprobe_bin=self.settings.ffprobe_bin)
                width_px = probe_info.get("width")
                height_px = probe_info.get("height")
                dur_sec = probe_info.get("duration_sec")
                if dur_sec is not None:
                    duration_ms = int(round(float(dur_sec) * 1000))
                    if duration_ms > self.settings.max_media_duration_ms:
                        raise QuotaExceededError(
                            "media_duration_exceeded",
                            f"Video duration {duration_ms}ms exceeds limit {self.settings.max_media_duration_ms}ms",
                        )
                codec_info = {
                    "video_codec": probe_info.get("video_codec"),
                    "audio_codec": probe_info.get("audio_codec"),
                    "pix_fmt": probe_info.get("pix_fmt"),
                    "fps": probe_info.get("fps"),
                    "has_audio": probe_info.get("has_audio"),
                }
            except QuotaExceededError:
                raise
            except Exception as exc:
                raise ValidationDomainError(
                    "invalid_video", f"Unable to probe video '{safe_name}': {exc}"
                ) from exc
        elif media_kind == "audio":
            try:
                probe_info = probe_audio(blob_path, ffprobe_bin=self.settings.ffprobe_bin)
                dur_sec = probe_info.get("duration_sec")
                if dur_sec is not None:
                    duration_ms = int(round(float(dur_sec) * 1000))
                    if duration_ms > self.settings.max_media_duration_ms:
                        raise QuotaExceededError(
                            "media_duration_exceeded",
                            f"Audio duration {duration_ms}ms exceeds limit {self.settings.max_media_duration_ms}ms",
                        )
                codec_info = {
                    "audio_codec": probe_info.get("audio_codec") or probe_info.get("codec"),
                    "sample_rate": probe_info.get("sample_rate"),
                    "channels": probe_info.get("channels"),
                }
            except QuotaExceededError:
                raise
            except Exception as exc:
                raise ValidationDomainError(
                    "invalid_audio", f"Unable to probe audio '{safe_name}': {exc}"
                ) from exc

        aid = asset_id or f"ast_{secrets.token_hex(6)}"
        now = utc_now_iso()
        auth_obj = authorization or {"allow_external_provider": False}

        with self.db.transaction(immediate=True) as conn:
            # Check deduplication info (blob is deduped on disk; record preserves role & auth separately)
            dedup_row = conn.execute(
                "SELECT asset_id FROM assets WHERE project_id = ? AND sha256 = ? LIMIT 1",
                (project_id, digest),
            ).fetchone()
            deduplicated_blob = dedup_row is not None
            conn.execute(
                """
                INSERT INTO assets (
                    asset_id, project_id, sha256, filename, mime_type, media_kind,
                    size_bytes, width_px, height_px, duration_ms, codec_json,
                    storage_relpath, role_hint, authorization_json, probe_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aid,
                    project_id,
                    digest,
                    safe_name,
                    mime_type,
                    media_kind,
                    size_bytes,
                    width_px,
                    height_px,
                    duration_ms,
                    json_dumps(codec_info),
                    relpath,
                    role_hint,
                    json_dumps(auth_obj),
                    json_dumps(probe_info),
                    now,
                ),
            )

        return {
            "asset_id": aid,
            "project_id": project_id,
            "sha256": digest,
            "filename": safe_name,
            "mime_type": mime_type,
            "media_kind": media_kind,
            "size_bytes": size_bytes,
            "width_px": width_px,
            "height_px": height_px,
            "duration_ms": duration_ms,
            "codec": codec_info,
            "role_hint": role_hint,
            "authorization": auth_obj,
            "deduplicated_blob": deduplicated_blob,
            "created_at": now,
        }

    def get_asset(self, project_id: str, asset_id: str) -> dict[str, Any]:
        with self.db.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM assets WHERE asset_id = ? AND project_id = ?",
                (asset_id, project_id),
            ).fetchone()
        if row is None:
            raise NotFoundError(
                "asset_not_found",
                f"Asset '{asset_id}' not found in project '{project_id}'",
                {"asset_id": asset_id, "project_id": project_id},
            )
        return self._row_to_dict(row)

    def get_asset_path(self, project_id: str, asset_id: str) -> Path:
        asset = self.get_asset(project_id, asset_id)
        return self.resolve_safe_path(project_id, asset["storage_relpath"])

    def list_assets(self, project_id: str) -> list[dict[str, Any]]:
        with self.db.read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM assets WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _row_to_dict(self, row: Any) -> dict[str, Any]:
        return {
            "asset_id": row["asset_id"],
            "project_id": row["project_id"],
            "sha256": row["sha256"],
            "filename": row["filename"],
            "mime_type": row["mime_type"],
            "media_kind": row["media_kind"],
            "size_bytes": int(row["size_bytes"]),
            "width_px": row["width_px"],
            "height_px": row["height_px"],
            "duration_ms": row["duration_ms"],
            "codec": json_loads(row["codec_json"], {}),
            "storage_relpath": row["storage_relpath"],
            "role_hint": row["role_hint"],
            "authorization": json_loads(row["authorization_json"], {}),
            "probe": json_loads(row["probe_json"], {}),
            "created_at": row["created_at"],
        }
