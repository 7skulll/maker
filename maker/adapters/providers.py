"""Optional external provider gateway with authorization, BudgetLedger, guard_kit audit, and safe timeout recovery."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from libs.core import BudgetExceededError, BudgetLedger
from libs.guard_kit import build_audit_event, validate_egress_url
from libs.media_kit import synthesize_pulse_wav

from maker.config import Settings
from maker.contracts.errors import ForbiddenError, MakerError


@dataclass
class ExternalTaskRecord:
    provider_name: str
    external_task_id: str
    operation: str  # "tts" | "ai_image"
    status: str  # "completed" | "pending" | "unknown_timeout" | "canceled" | "failed"
    estimated_cost_usd: float
    actual_cost_usd: float = 0.0
    output_path: Path | None = None
    audit_events: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


class ExternalProvider(Protocol):
    name: str
    endpoint_url: str

    def submit_tts(self, *, text: str, language: str, output_path: Path) -> tuple[str, float]: ...
    def query_task(self, external_task_id: str) -> dict[str, Any]: ...
    def cancel_task(self, external_task_id: str) -> dict[str, Any]: ...


class MockExternalProvider:
    """Deterministic mock provider for testing authorization, budget tracking, timeout reconciliation, and cancellation."""

    def __init__(
        self,
        *,
        name: str = "mock_tts",
        endpoint_url: str = "https://api.mock-provider.example/v1/tts",
        simulate_timeout: bool = False,
        resolve_after_timeout: bool = True,
        cost_usd: float = 0.05,
    ) -> None:
        self.name = name
        self.endpoint_url = endpoint_url
        self.simulate_timeout = simulate_timeout
        self.resolve_after_timeout = resolve_after_timeout
        self.cost_usd = cost_usd
        self._tasks: dict[str, dict[str, Any]] = {}
        self.submit_calls = 0
        self.query_calls = 0
        self.cancel_calls = 0

    def submit_tts(self, *, text: str, language: str, output_path: Path) -> tuple[str, float]:
        self.submit_calls += 1
        task_id = f"ext_{secrets.token_hex(6)}"
        duration_sec = max(2.0, min(15.0, len(text) * 0.15))
        if self.simulate_timeout:
            # Record task as pending/timeout; only materialize audio if resolve_after_timeout=True
            if self.resolve_after_timeout:
                synthesize_pulse_wav(output_path, bpm=110.0, duration_sec=duration_sec)
            self._tasks[task_id] = {
                "status": "completed" if self.resolve_after_timeout else "unknown",
                "output_path": output_path if self.resolve_after_timeout else None,
                "actual_cost_usd": self.cost_usd,
            }
            raise TimeoutError(f"Provider '{self.name}' timed out after submitting task {task_id}|{task_id}")

        synthesize_pulse_wav(output_path, bpm=110.0, duration_sec=duration_sec)
        self._tasks[task_id] = {
            "status": "completed",
            "output_path": output_path,
            "actual_cost_usd": self.cost_usd,
        }
        return task_id, self.cost_usd

    def query_task(self, external_task_id: str) -> dict[str, Any]:
        self.query_calls += 1
        return self._tasks.get(external_task_id, {"status": "unknown", "output_path": None, "actual_cost_usd": 0.0})

    def cancel_task(self, external_task_id: str) -> dict[str, Any]:
        self.cancel_calls += 1
        rec = self._tasks.get(external_task_id)
        if rec is None:
            return {"canceled": False, "reason": "not_found"}
        rec["status"] = "canceled"
        return {"canceled": True, "external_task_id": external_task_id}


class ProviderManager:
    """Enforces 3-layer authorization (service + project + task), BudgetLedger, egress guard, and safe retry."""

    def __init__(
        self,
        settings: Settings,
        *,
        allowed_domains: tuple[str, ...] = ("api.mock-provider.example",),
        tts_provider: ExternalProvider | None = None,
    ) -> None:
        self.settings = settings
        self.allowed_domains = allowed_domains
        self.tts_provider = tts_provider or MockExternalProvider()
        self.ledger = BudgetLedger(
            limit_usd=settings.provider_budget_limit_usd,
            log_path=settings.budget_log_path,
        )

    def is_authorized(
        self,
        *,
        project_allows_external: bool,
        task_allows_external: bool,
        operation_allowed: bool,
    ) -> bool:
        return bool(
            self.settings.allow_external_providers
            and project_allows_external
            and task_allows_external
            and operation_allowed
        )

    def synthesize_tts(
        self,
        *,
        project_id: str,
        job_id: str,
        text: str,
        language: str,
        output_path: Path,
        project_allows_external: bool,
        task_allows_external: bool,
        task_allow_tts: bool,
        max_cost_usd: float,
        existing_task_id: str | None = None,
    ) -> ExternalTaskRecord:
        if not self.is_authorized(
            project_allows_external=project_allows_external,
            task_allows_external=task_allows_external,
            operation_allowed=task_allow_tts,
        ):
            raise ForbiddenError(
                "external_provider_not_authorized",
                "External TTS provider is disabled by service, project, or task authorization policy.",
            )

        # Validate provider egress URL via libs.guard_kit
        egress = validate_egress_url(
            self.tts_provider.endpoint_url,
            allowed_domains=list(self.allowed_domains),
            allowed_schemes=("https",),
            block_private_ips=True,
        )
        if not egress.get("allowed", False):
            raise ForbiddenError(
                "provider_egress_blocked",
                f"Provider endpoint blocked by egress policy: {egress.get('reasons')}",
            )

        # If we already have an external_task_id (e.g. after timeout), query before re-submitting!
        if existing_task_id:
            status_info = self.tts_provider.query_task(existing_task_id)
            audit = build_audit_event(
                action="external_provider_query",
                decision="allow",
                actor=f"job:{job_id}",
                tool_name=self.tts_provider.name,
                reason=f"Queried existing task {existing_task_id}: {status_info.get('status')}",
                metadata={"project_id": project_id, "external_task_id": existing_task_id},
            )
            if status_info.get("status") == "completed" and status_info.get("output_path"):
                return ExternalTaskRecord(
                    provider_name=self.tts_provider.name,
                    external_task_id=existing_task_id,
                    operation="tts",
                    status="completed",
                    estimated_cost_usd=float(status_info.get("actual_cost_usd", 0.0)),
                    actual_cost_usd=float(status_info.get("actual_cost_usd", 0.0)),
                    output_path=Path(status_info["output_path"]),
                    audit_events=[audit],
                )
            return ExternalTaskRecord(
                provider_name=self.tts_provider.name,
                external_task_id=existing_task_id,
                operation="tts",
                status="unknown_timeout",
                estimated_cost_usd=0.0,
                audit_events=[audit],
                error="External task status still unknown; requires explicit user confirmation before re-billing.",
            )

        estimated = min(0.05, max_cost_usd)
        if estimated > max_cost_usd:
            raise MakerError(
                "task_budget_exceeded",
                f"Estimated cost {estimated} exceeds task max_cost_usd {max_cost_usd}",
                status_code=402,
            )

        try:
            reservation = self.ledger.reserve(
                self.tts_provider.name,
                estimated,
                approved=True,
                metadata={"project_id": project_id, "job_id": job_id, "operation": "tts"},
            )
            reservation_id = str(reservation["reservation_id"])
        except BudgetExceededError as exc:
            raise MakerError("budget_exceeded", str(exc), status_code=402) from exc

        try:
            task_id, actual_cost = self.tts_provider.submit_tts(
                text=text, language=language, output_path=output_path
            )
            self.ledger.reconcile(reservation_id, actual_cost)
            audit = build_audit_event(
                action="external_provider_call",
                decision="allow",
                actor=f"job:{job_id}",
                tool_name=self.tts_provider.name,
                reason="TTS synthesized within budget",
                metadata={"project_id": project_id, "external_task_id": task_id, "cost_usd": actual_cost},
            )
            return ExternalTaskRecord(
                provider_name=self.tts_provider.name,
                external_task_id=task_id,
                operation="tts",
                status="completed",
                estimated_cost_usd=estimated,
                actual_cost_usd=actual_cost,
                output_path=output_path,
                audit_events=[audit],
            )
        except TimeoutError as exc:
            # Parse task ID if provider returned one, and immediately query once before giving up
            parts = str(exc).split("|")
            ext_id = parts[-1] if len(parts) > 1 else f"ext_timeout_{secrets.token_hex(4)}"
            queried = self.tts_provider.query_task(ext_id)
            if queried.get("status") == "completed" and queried.get("output_path"):
                actual_cost = float(queried.get("actual_cost_usd", estimated))
                self.ledger.reconcile(reservation_id, actual_cost)
                audit = build_audit_event(
                    action="external_provider_timeout_recovered",
                    decision="allow",
                    actor=f"job:{job_id}",
                    tool_name=self.tts_provider.name,
                    reason=f"Recovered completed task {ext_id} via query after timeout",
                    metadata={"project_id": project_id, "external_task_id": ext_id},
                )
                return ExternalTaskRecord(
                    provider_name=self.tts_provider.name,
                    external_task_id=ext_id,
                    operation="tts",
                    status="completed",
                    estimated_cost_usd=estimated,
                    actual_cost_usd=actual_cost,
                    output_path=Path(queried["output_path"]),
                    audit_events=[audit],
                )
            # Unknown state: release reservation? Keep record & ask user confirmation to avoid double-billing!
            self.ledger.release(reservation_id)
            audit = build_audit_event(
                action="external_provider_timeout_unknown",
                decision="require_approval",
                actor=f"job:{job_id}",
                tool_name=self.tts_provider.name,
                reason=f"Timeout with unknown status for {ext_id}; handed back for confirmation",
                metadata={"project_id": project_id, "external_task_id": ext_id},
            )
            return ExternalTaskRecord(
                provider_name=self.tts_provider.name,
                external_task_id=ext_id,
                operation="tts",
                status="unknown_timeout",
                estimated_cost_usd=estimated,
                audit_events=[audit],
                error=str(exc),
            )
        except Exception as exc:
            self.ledger.release(reservation_id)
            raise MakerError("external_provider_error", str(exc), status_code=502) from exc

    def cancel_external_task(self, external_task_id: str) -> dict[str, Any]:
        return self.tts_provider.cancel_task(external_task_id)
