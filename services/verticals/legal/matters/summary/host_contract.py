"""Host contract for Legal matter AI summary workflow mixins.

The route-facing `LegalMatterService` composes these mixins. This contract keeps
the split files readable to IDEs and static analyzers by naming the facade
attributes and sibling helper methods each workflow slice may call.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from models.billing_entitlements.enums import PlanCode

if TYPE_CHECKING:
    from repositories.verticals.legal import (
        LegalCourtImportRepository,
        LegalMatterAISummaryRepository,
        LegalMatterRepository,
    )
    from services.context_engine.ports import StructuredExtractionPort
    from services.verticals.legal.config import LegalVerticalSettings
    from services.verticals.legal.ports.outbound import LegalMatterAISummaryTransportPort


class LegalMatterAISummaryHostContract:
    """Facade surface required by the split matter-summary workflow mixins."""

    settings: LegalVerticalSettings
    repository: LegalMatterRepository
    import_repository: LegalCourtImportRepository
    matter_ai_summary_repository: LegalMatterAISummaryRepository
    context_engine_adapter: StructuredExtractionPort | None
    matter_ai_summary_transport: LegalMatterAISummaryTransportPort | None

    def request_matter_ai_summary_generation(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def process_matter_ai_summary_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        raise NotImplementedError

    def _queue_matter_ai_summary_generation(self, summary: dict[str, Any]) -> None:
        raise NotImplementedError

    def _matter_ai_summary_message(self, summary: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def _generate_matter_ai_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def _matter_ai_summary_record(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        raise NotImplementedError

    def _matter_ai_summary_ce_payload(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        run_id: str,
        matter_brief: dict[str, Any],
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _matter_ai_summary_from_ce_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def _build_matter_ai_summary_brief(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _cap_matter_brief(self, brief: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def _compact_items(
        self,
        values: Any,
        *,
        limit: int,
        fields: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def _compact_dict(self, value: dict[str, Any], *, max_value_chars: int) -> dict[str, Any]:
        raise NotImplementedError

    def _normalized_payload_from_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def _request_id(self, business_id: str, operation: str = "proof") -> str:
        raise NotImplementedError

    def _ce_tier_for_plan(self, plan_code: PlanCode | str) -> str:
        raise NotImplementedError

    def derive_token_budget(self, plan_code: PlanCode | str, action: str) -> int:
        raise NotImplementedError

    def _truncate_text(self, value: Any, max_length: int) -> str | None:
        raise NotImplementedError

    def _error_message(self, exc: Exception) -> str:
        raise NotImplementedError

    def _log_fingerprint(self, value: Any) -> str:
        raise NotImplementedError
