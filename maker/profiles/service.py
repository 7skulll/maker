"""Project-isolated creator/account profile service wrapping libs.profile_kit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from libs.core.errors import InputInvalidError
from libs.profile_kit import (
    DEFAULT_PROFILE_FILES,
    append_profile_memory,
    apply_profile_deltas,
    diff_profiles,
    evaluate_persona_consistency,
    extract_substantive_text,
    init_profile,
    list_profiles,
    profile_exists,
    read_profile_files,
    render_profile_text,
    write_profile_file,
)

from maker.config import Settings
from maker.contracts.errors import ConflictError, NotFoundError, ValidationDomainError
from maker.db import Database


class ProfileService:
    """Manages six-dimension creator/account profiles per project using libs.profile_kit."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def _ensure_project(self, project_id: str) -> None:
        with self.db.read_conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError("project_not_found", f"Project '{project_id}' not found")

    def profiles_dir(self, project_id: str) -> Path:
        self._ensure_project(project_id)
        d = (self.settings.projects_dir / project_id / "profiles").resolve()
        d.mkdir(parents=True, exist_ok=True)
        return d

    def create_profile(
        self,
        *,
        project_id: str,
        name: str,
        dimensions: dict[str, str] | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        pdir = self.profiles_dir(project_id)
        try:
            if not overwrite and profile_exists(pdir, name):
                raise ConflictError("profile_exists", f"Profile '{name}' already exists in project '{project_id}'")
            init_profile(pdir, name, overwrite=overwrite)
            if dimensions:
                for filename, content in dimensions.items():
                    write_profile_file(pdir, name, filename, content)
        except ConflictError:
            raise
        except InputInvalidError as exc:
            raise ValidationDomainError("invalid_profile_input", str(exc)) from exc
        return self.get_profile(project_id=project_id, name=name)

    def list_profiles(self, *, project_id: str) -> list[dict[str, Any]]:
        pdir = self.profiles_dir(project_id)
        return list_profiles(pdir, file_order=DEFAULT_PROFILE_FILES)

    def get_profile(
        self,
        *,
        project_id: str,
        name: str,
        layer: str | None = None,
    ) -> dict[str, Any]:
        pdir = self.profiles_dir(project_id)
        try:
            if not profile_exists(pdir, name):
                raise NotFoundError("profile_not_found", f"Profile '{name}' not found in project '{project_id}'")
            files = read_profile_files(pdir, name, layer=layer)
            rendered = render_profile_text(pdir, name, layer=layer, missing_ok=True)
        except NotFoundError:
            raise
        except InputInvalidError as exc:
            raise ValidationDomainError("invalid_profile_input", str(exc)) from exc

        return {
            "project_id": project_id,
            "name": name,
            "layer": layer,
            "files": files,
            "rendered_text": rendered,
        }

    def update_dimension(
        self,
        *,
        project_id: str,
        name: str,
        filename: str,
        content: str,
    ) -> dict[str, Any]:
        pdir = self.profiles_dir(project_id)
        try:
            if not profile_exists(pdir, name):
                raise NotFoundError("profile_not_found", f"Profile '{name}' not found in project '{project_id}'")
            write_profile_file(pdir, name, filename, content)
        except NotFoundError:
            raise
        except InputInvalidError as exc:
            raise ValidationDomainError("invalid_profile_input", str(exc)) from exc
        return self.get_profile(project_id=project_id, name=name)

    def diff(self, *, project_id: str, name_a: str, name_b: str) -> list[dict[str, Any]]:
        pdir = self.profiles_dir(project_id)
        try:
            if not profile_exists(pdir, name_a):
                raise NotFoundError("profile_not_found", f"Profile '{name_a}' not found")
            if not profile_exists(pdir, name_b):
                raise NotFoundError("profile_not_found", f"Profile '{name_b}' not found")
            return diff_profiles(pdir, name_a, name_b)
        except NotFoundError:
            raise
        except InputInvalidError as exc:
            raise ValidationDomainError("invalid_profile_input", str(exc)) from exc

    def append_memory(
        self,
        *,
        project_id: str,
        name: str,
        date_str: str,
        source: str,
        finding: str,
        action_hint: str,
        filename: str = "memory.md",
        dedupe: bool = True,
    ) -> dict[str, Any]:
        pdir = self.profiles_dir(project_id)
        try:
            if not profile_exists(pdir, name):
                raise NotFoundError("profile_not_found", f"Profile '{name}' not found")
            return append_profile_memory(
                pdir,
                name,
                date_str=date_str,
                source=source,
                finding=finding,
                action_hint=action_hint,
                filename=filename,
                dedupe=dedupe,
            )
        except NotFoundError:
            raise
        except InputInvalidError as exc:
            raise ValidationDomainError("invalid_profile_input", str(exc)) from exc

    def apply_deltas(
        self,
        *,
        project_id: str,
        name: str,
        deltas: list[dict[str, Any]],
        date_str: str | None = None,
        dry_run: bool = True,
        dedupe: bool = True,
    ) -> list[dict[str, Any]]:
        pdir = self.profiles_dir(project_id)
        try:
            if not profile_exists(pdir, name):
                raise NotFoundError("profile_not_found", f"Profile '{name}' not found")
            return apply_profile_deltas(
                pdir,
                name,
                deltas,
                date_str=date_str,
                dry_run=dry_run,
                dedupe=dedupe,
            )
        except NotFoundError:
            raise
        except InputInvalidError as exc:
            raise ValidationDomainError("invalid_profile_input", str(exc)) from exc

    def evaluate_persona(
        self,
        *,
        dimension_scores: dict[str, float],
        redline_triggered: bool = False,
        blocking: bool = False,
        weights: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        try:
            return evaluate_persona_consistency(
                dimension_scores,
                weights=weights,
                redline_triggered=redline_triggered,
                blocking=blocking,
            )
        except InputInvalidError as exc:
            raise ValidationDomainError("invalid_persona_scores", str(exc)) from exc

    def load_production_context(self, *, project_id: str, name: str) -> dict[str, Any]:
        """Load `produce` layer context (style, audience, platforms, preferences, memory) for planning & QA."""
        pdir = self.profiles_dir(project_id)
        if not profile_exists(pdir, name):
            raise NotFoundError("profile_not_found", f"Profile '{name}' not found in project '{project_id}'")
        files = read_profile_files(pdir, name, layer="produce")
        by_name = {f["filename"]: extract_substantive_text(f.get("content", "")) for f in files}
        rendered = render_profile_text(pdir, name, layer="produce", missing_ok=True)
        return {
            "profile_name": name,
            "layer": "produce",
            "audience_summary": by_name.get("audience.md", ""),
            "style_summary": by_name.get("style.md", ""),
            "preferences_redlines": by_name.get("preferences.md", ""),
            "memory_summary": by_name.get("memory.md", ""),
            "rendered_text": rendered,
        }
