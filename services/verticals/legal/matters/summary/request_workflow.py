"""Request-side orchestration for Legal matter AI summaries.

This file owns the synchronous path called during matter import confirmation.
Its job is to record durable intent before any asynchronous work begins. It does
not call CE directly and it does not shape summary content. Those belong to the
worker and CE boundary slices.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from services.verticals.legal.matters.source_context.fingerprint import LegalBriefSourceFingerprintBuilder
from services.verticals.legal.matters.source_context.models import LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION
from services.verticals.legal.matters.summary.constants import (
    MATTER_AI_SUMMARY_ACTION,
    MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract

logger = StructuredLogger.get_logger("business-service")


class LegalMatterAISummaryRequestWorkflowMixin(LegalMatterAISummaryHostContract):
    """Create or reuse durable summary runs before asynchronous processing.

    This mixin is the entry point used by the Legal import workflow. It protects
    import confirmation from provider/CE availability by persisting a summary
    row first, then best-effort enqueueing the worker message.
    """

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
        """Create or reuse a pending summary run and enqueue async generation.

        Import confirmation must not depend on CE or provider availability. This
        method records durable intent first, then attempts queue dispatch. If the
        same normalized source payload is requested again, the repository returns
        the existing row and this method avoids duplicate worker messages.
        """

        if not self.matter_ai_summary_repository:
            logger.warning(
                "Legal matter AI summary repository is not configured",
                component="LegalMatterService",
                operation="request_matter_ai_summary_generation",
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
            )
            return None

        source_hash = self.matter_ai_summary_repository.summary_source_hash_for_payload(normalized_payload)
        self.matter_ai_summary_repository.fail_pending_enrichments_for_matter(
            business_id=business_id,
            matter_id=matter_id,
            failure_reason="superseded_by_court_refresh",
        )
        matter = self.repository.find_by_id(business_id, matter_id)
        existing_court_source = self._existing_court_snapshot_source(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
        )
        existing_court_metadata = (
            existing_court_source.get("metadata")
            if isinstance(existing_court_source, dict) and isinstance(existing_court_source.get("metadata"), dict)
            else {}
        )
        court_source_metadata = {**existing_court_metadata, "refresh_reason": refresh_reason}
        court_source_title = (
            str(existing_court_source.get("title"))
            if generation_mode == "court_refresh" and existing_court_source and existing_court_source.get("title")
            else ("Court refresh snapshot" if generation_mode == "court_refresh" else "Court source snapshot")
        )
        source_manifest = self._initial_source_manifest(
            snapshot_id=snapshot_id,
            source_hash=source_hash,
            matter=matter,
            title=court_source_title,
            court_source_metadata=court_source_metadata,
        )
        if self.matter_source_ledger_repository:
            self.matter_source_ledger_repository.upsert_entry(
                business_id=business_id,
                matter_id=matter_id,
                source_type="court_snapshot",
                source_id=snapshot_id,
                source_hash=source_hash,
                change_relevant_hash=source_hash,
                fingerprint_version=LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
                title=court_source_title,
                metadata=court_source_metadata,
            )
        self.matter_ai_summary_repository.mark_stale_for_matter(
            business_id=business_id,
            matter_id=matter_id,
            except_source_hash=source_hash,
        )
        summary, created = self.matter_ai_summary_repository.create_or_get_pending(
            business_id=business_id,
            matter_id=matter_id,
            source_snapshot_id=snapshot_id,
            summary_source_hash=source_hash,
            generated_by=generated_by,
            generation_mode=generation_mode,
            summary_input_hash=source_hash,
            source_manifest=source_manifest,
            refresh_reason=refresh_reason,
        )
        if not created and summary.get("status") in {"completed", "stale"}:
            return summary
        if not created and summary.get("status") == "pending" and summary.get("queued_at"):
            return summary
        self._queue_matter_ai_summary_generation(summary)
        return summary

    def _existing_court_snapshot_source(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
    ) -> dict[str, Any] | None:
        if not self.matter_source_ledger_repository:
            return None
        for entry in self.matter_source_ledger_repository.list_for_matter(
            business_id=business_id,
            matter_id=matter_id,
        ):
            if (
                isinstance(entry, dict)
                and entry.get("source_type") == "court_snapshot"
                and entry.get("source_id") == snapshot_id
            ):
                return entry
        return None

    def generate_matter_ai_summary_now(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
    ) -> dict[str, Any] | None:
        """Run the same durable workflow inline for tests and scripts.

        This keeps test and maintenance code on the production path: first
        create or replay the summary row, then process the same versioned worker
        message the queue would have delivered.
        """

        summary = self.request_matter_ai_summary_generation(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            normalized_payload=normalized_payload,
            generated_by=generated_by,
        )
        if not summary:
            return None
        return self.process_matter_ai_summary_message(
            {
                "schema_version": MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
                "action": MATTER_AI_SUMMARY_ACTION,
                "business_id": business_id,
                "matter_id": matter_id,
                "summary_id": summary["summary_id"],
                "source_snapshot_id": snapshot_id,
                "summary_source_hash": summary["summary_source_hash"],
                "user_id": generated_by,
                "idempotency_key": summary["idempotency_key"],
            }
        )

    def _initial_source_manifest(
        self,
        *,
        snapshot_id: str,
        source_hash: str,
        matter: dict[str, Any] | None = None,
        title: str = "Court source snapshot",
        court_source_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        note_items = []
        note_source = LegalBriefSourceFingerprintBuilder().note_fingerprint(matter=matter or {})
        if note_source:
            note_items.append(self._manifest_item_from_source(note_source))
        court_metadata = court_source_metadata if isinstance(court_source_metadata, dict) else {}
        court_snapshot = {
            "source_id": snapshot_id,
            "source_hash": source_hash,
            "change_relevant_hash": source_hash,
            "fingerprint_version": LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
            "linked_at": None,
            "updated_at": None,
            "source_role": None,
            "title": title,
        }
        summary_signals = court_metadata.get("summary_relevant_signals")
        if isinstance(summary_signals, list):
            court_snapshot["summary_relevant_signal_keys"] = [
                str(signal.get("resolution_key") or signal.get("change_id") or "")
                for signal in summary_signals
                if isinstance(signal, dict) and (signal.get("resolution_key") or signal.get("change_id"))
            ]
            court_snapshot["summary_relevant_signal_count"] = len(summary_signals)
        if court_metadata.get("refresh_reason") == "court_refresh":
            court_snapshot["refresh_reason"] = "court_refresh"
            if "brief_refresh_eligible" in court_metadata:
                court_snapshot["brief_refresh_eligible"] = bool(court_metadata.get("brief_refresh_eligible"))
        return {
            "court_snapshot": court_snapshot,
            "documents": [],
            "notes": note_items,
            "hearing_outcomes": [],
        }

    def _manifest_item_from_source(self, source: dict[str, Any]) -> dict[str, Any]:
        return {
            key: source.get(key)
            for key in (
                "source_id",
                "source_hash",
                "change_relevant_hash",
                "content_hash",
                "context_hash",
                "processing_hash",
                "display_hash",
                "fingerprint_version",
                "linked_at",
                "updated_at",
                "source_role",
                "title",
            )
        }
