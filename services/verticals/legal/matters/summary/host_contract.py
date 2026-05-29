"""Host contract for Legal matter AI summary workflow mixins.

The split summary files are mixins, not standalone services. At runtime they are
composed into `LegalMatterService`, which supplies repositories, adapters,
settings, and helper methods from other Legal matter slices. Without this
contract, each split file works at runtime but looks incomplete to IDEs and
future readers.

This file is deliberately not a container and not business logic. It is a
readability contract for the composed facade surface:
* attributes are supplied by `LegalMatterService.__init__`;
* public workflow methods are implemented by sibling summary mixins;
* shared private helpers come from other Legal matter slices mixed into the same
  facade.

The concrete mixins must appear before this class in the final MRO. These
abstract guard methods raise `NotImplementedError` so any accidental direct use
fails loudly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from models.billing_entitlements.enums import PlanCode

if TYPE_CHECKING:
    from repositories.verticals.legal import (
        LegalCourtSnapshotRepository,
        LegalIntelligenceJudgeJobRepository,
        LegalMatterAISummaryRepository,
        LegalMatterRepository,
        MatterSourceLedgerRepository,
    )
    from services.context_engine.ports import StructuredExtractionPort
    from services.verticals.legal.config import LegalVerticalSettings
    from services.verticals.legal.intelligence import LegalCourtIntelligenceService
    from services.verticals.legal.ports import LegalDocumentMetadataPort
    from services.verticals.legal.ports.outbound import LegalMatterAISummaryTransportPort


class LegalMatterAISummaryHostContract:
    """Attributes and helpers the composed summary workflow expects.

    Add to this contract when a summary slice starts calling a new facade-owned
    collaborator or sibling helper. Do not add new behavior here. New behavior
    belongs in the focused workflow file that owns it.
    """

    # Constructor-wired collaborators from LegalMatterService.
    settings: LegalVerticalSettings
    repository: LegalMatterRepository
    document_repository: LegalDocumentMetadataPort
    snapshot_repository: LegalCourtSnapshotRepository
    matter_ai_summary_repository: LegalMatterAISummaryRepository
    matter_source_ledger_repository: MatterSourceLedgerRepository | None
    legal_intelligence_judge_job_repository: LegalIntelligenceJudgeJobRepository | None
    context_engine_adapter: StructuredExtractionPort | None
    matter_ai_summary_transport: LegalMatterAISummaryTransportPort | None
    legal_intelligence: LegalCourtIntelligenceService | None

    # Public workflow entry points implemented inside this summary package.
    def request_matter_ai_summary_generation(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
        generation_mode: str = "initial",
        refresh_reason: str = "initial_import",
    ) -> dict[str, Any] | None:
        """Create or replay a durable summary run, then enqueue if needed."""
        raise NotImplementedError

    def process_matter_ai_summary_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one queued worker message into completed or failed state."""
        raise NotImplementedError

    def process_legal_intelligence_judge_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one async observe-only judge job message."""
        raise NotImplementedError

    def request_matter_intelligence_brief_refresh(
        self,
        *,
        business_id: str,
        matter_id: str,
        generated_by: str | None,
        include_research: bool = False,
    ) -> dict[str, Any]:
        """Create or replay a user-triggered delta-aware brief refresh."""
        raise NotImplementedError

    def _build_source_packet_reference_context(
        self,
        *,
        matter: dict[str, Any],
        source_delta: dict[str, Any],
    ) -> dict[str, Any]:
        """Build compact reference clarity for delta-aware source packets."""
        raise NotImplementedError

    def get_matter_ai_summary_latest(self, *, business_id: str, matter_id: str) -> dict[str, Any]:
        """Return the UI-facing matter intelligence brief and status."""
        raise NotImplementedError

    # Queue dispatch helpers implemented by queue_dispatch.py.
    def _queue_matter_ai_summary_generation(self, summary: dict[str, Any]) -> None:
        """Send the SQS message for a pending summary, or mark failure safely."""
        raise NotImplementedError

    def _matter_ai_summary_message(self, summary: dict[str, Any]) -> dict[str, Any]:
        """Build the versioned worker message from a persisted summary row."""
        raise NotImplementedError

    def _queue_legal_intelligence_judge_job(self, job: dict[str, Any]) -> None:
        """Send the observe-only judge job message, or mark the job failed safely."""
        raise NotImplementedError

    # Worker and CE boundary helpers implemented by summary workflow slices.
    def _generate_matter_ai_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Call CE for one verified source snapshot and persist terminal status."""
        raise NotImplementedError

    def _matter_ai_summary_record(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        """Load the durable summary row for worker processing."""
        raise NotImplementedError

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        """Extract a required worker message string field or fail fast."""
        raise NotImplementedError

    def _matter_ai_summary_ce_payload(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        run_id: str,
        matter_intelligence_packet: dict[str, Any],
    ) -> dict[str, Any]:
        """Build the CE structured-extraction payload for this workflow."""
        raise NotImplementedError

    def _matter_ai_summary_research_ce_payload(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        run_id: str,
        matter_intelligence_packet: dict[str, Any],
    ) -> dict[str, Any]:
        """Build the CE payload for optional provider-backed legal research."""
        raise NotImplementedError

    def _matter_ai_summary_from_ce_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        """Validate CE output and return repository-ready summary fields."""
        raise NotImplementedError

    # Intelligence packet helpers implemented by the intelligence_packet package.
    def _build_matter_intelligence_packet(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
        generation_mode: str = "initial",
        research_policy: str = "bounded_research",
        source_context: dict[str, Any] | None = None,
        previous_summary: dict[str, Any] | None = None,
        research_recommendation: dict[str, Any] | None = None,
        current_research: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create the compact Legal matter intelligence packet passed to CE."""
        raise NotImplementedError

    def _cap_matter_intelligence_packet(self, packet: dict[str, Any]) -> dict[str, Any]:
        """Enforce the configured packet size cap before CE receives it."""
        raise NotImplementedError

    def _compact_items(
        self,
        values: Any,
        *,
        limit: int,
        fields: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        """Select a bounded list of source items and compact their fields."""
        raise NotImplementedError

    def _compact_dict(self, value: dict[str, Any], *, max_value_chars: int) -> dict[str, Any]:
        """Drop empty values and truncate large strings inside CE-facing data."""
        raise NotImplementedError

    # Shared Legal matter helpers implemented by other mixins in the facade.
    def _normalized_payload_from_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        """Extract the normalized import payload from a source snapshot."""
        raise NotImplementedError

    def _request_id(self, business_id: str, operation: str = "proof") -> str:
        """Build a traceable operation request id for downstream calls."""
        raise NotImplementedError

    def _ce_tier_for_plan(self, plan_code: PlanCode | str) -> str:
        """Translate a BS plan into CE's tier vocabulary."""
        raise NotImplementedError

    def derive_token_budget(self, plan_code: PlanCode | str, action: str) -> int:
        """Return the Legal AI token budget for a plan and action."""
        raise NotImplementedError

    def _truncate_text(self, value: Any, max_length: int) -> str | None:
        """Trim text for compact prompts while preserving empty/null semantics."""
        raise NotImplementedError

    def _log_fingerprint(self, value: Any) -> str:
        """Return a non-sensitive fingerprint for structured logs."""
        raise NotImplementedError
