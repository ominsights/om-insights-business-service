"""Legal matter AI summary generation workflow."""

# ruff: noqa: F401,F403,F405,I001
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION = "1.0.0"
MATTER_AI_SUMMARY_ACTION = "generate_legal_matter_ai_summary"
MATTER_AI_SUMMARY_TOOL = "legal_case_summary_generation"


class LegalMatterAISummaryMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def request_matter_ai_summary_generation(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
    ) -> dict[str, Any] | None:
        """Create or reuse a pending summary run and enqueue async generation.

        Import confirmation must not depend on CE or provider availability. This
        method records durable intent first, then attempts queue dispatch.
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

        source_hash = self.matter_ai_summary_repository.normalized_hash(normalized_payload)
        self.matter_ai_summary_repository.mark_stale_for_matter(
            business_id=business_id,
            matter_id=matter_id,
            except_source_hash=source_hash,
        )
        summary, created = self.matter_ai_summary_repository.create_or_get_pending(
            business_id=business_id,
            matter_id=matter_id,
            source_snapshot_id=snapshot_id,
            source_normalized_hash=source_hash,
            generated_by=generated_by,
        )
        if not created and summary.get("status") in {"completed", "stale"}:
            return summary
        if not created and summary.get("status") == "pending" and summary.get("queued_at"):
            return summary
        self._queue_matter_ai_summary_generation(summary)
        return summary

    def process_matter_ai_summary_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one worker message created by `request_matter_ai_summary_generation`."""

        if message.get("action") != MATTER_AI_SUMMARY_ACTION:
            raise ValueError("Unsupported Legal matter AI summary worker action")
        business_id = self._required_message_string(message, "business_id")
        matter_id = self._required_message_string(message, "matter_id")
        summary_id = self._required_message_string(message, "summary_id")
        summary = self._matter_ai_summary_record(
            business_id=business_id,
            summary_id=summary_id,
        )
        if not summary:
            raise ValueError("Legal matter AI summary record was not found")
        if summary.get("status") == "completed":
            return summary

        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal matter not found",
            )
        snapshot_id = str(summary.get("source_snapshot_id") or message.get("source_snapshot_id") or "").strip()
        snapshot = self.import_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        if not snapshot:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal import source snapshot not found",
            )
        normalized_payload = self._normalized_payload_from_snapshot(snapshot)
        source_hash = self.matter_ai_summary_repository.normalized_hash(normalized_payload)
        if source_hash != summary.get("source_normalized_hash"):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal import source snapshot changed before summary generation",
                warnings=[
                    {
                        "code": "LEGAL_MATTER_SUMMARY_SOURCE_CHANGED",
                        "message": (
                            "The normalized court snapshot changed. Import confirm should request a new summary."
                        ),
                    }
                ],
            )
        return self._generate_matter_ai_summary(
            business_id=business_id,
            matter=matter,
            summary=summary,
            normalized_payload=normalized_payload,
        )

    def generate_matter_ai_summary_now(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
    ) -> dict[str, Any] | None:
        """Direct processor for tests, scripts, or a future job runner."""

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
                "source_normalized_hash": summary["source_normalized_hash"],
                "user_id": generated_by,
                "idempotency_key": summary["idempotency_key"],
            }
        )

    def _generate_matter_ai_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not self.context_engine_adapter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Context Engine adapter is not configured",
            )
        self.matter_ai_summary_repository.mark_started(
            business_id=business_id,
            summary_id=summary["summary_id"],
        )
        run_id = self._request_id(business_id, operation="matter-summary")
        matter_brief = self._build_matter_ai_summary_brief(
            matter=matter,
            normalized_payload=normalized_payload,
        )
        payload = {
            "business_id": business_id,
            "user_id": summary.get("generated_by") or "system:legal-matter-summary",
            "domain": "legal",
            "tier": self._ce_tier_for_plan(PlanCode.FREE),
            "project_id": matter.get("linked_project_id"),
            "query": "Generate the imported legal matter AI summary from the provided matter brief.",
            "response_mode": "raw_json",
            "token_budget": self.derive_token_budget(PlanCode.FREE, "matter_ai_summary"),
            "active_tools": [MATTER_AI_SUMMARY_TOOL],
            "request_id": run_id,
            "metadata": {
                "operation": "legal_matter_summary_enrichment",
                "vertical": "legal",
                "matter_id": matter.get("matter_id"),
                "source_snapshot_id": summary.get("source_snapshot_id"),
                "source_normalized_hash": summary.get("source_normalized_hash"),
                "matter_brief": matter_brief,
                "execution_policy": {
                    "allowed_tools": [MATTER_AI_SUMMARY_TOOL],
                    "max_tool_calls": 5,
                    "skip_cache": True,
                    "tool_stage_deadline_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                    "tool_execution_timeout_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                },
            },
        }
        try:
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=run_id)
            parsed = self._matter_ai_summary_from_ce_response(ce_response)
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
            )
        except ValueError as exc:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata={"raw_response_status": "invalid_schema"},
            )

        return self.matter_ai_summary_repository.mark_completed(
            business_id=business_id,
            summary_id=summary["summary_id"],
            summary_sections=parsed["summary_sections"],
            research_results=parsed["research_results"],
            warnings=parsed["warnings"],
            model_metadata={
                **parsed["model_metadata"],
                "ce_request_id": run_id,
                "source_normalized_hash": summary.get("source_normalized_hash"),
            },
        )

    def _queue_matter_ai_summary_generation(self, summary: dict[str, Any]) -> None:
        if not self.settings.matter_ai_summary_queue_url:
            if self.settings.is_strict_environment:
                self.matter_ai_summary_repository.mark_failed(
                    business_id=summary["business_id"],
                    summary_id=summary["summary_id"],
                    failure_reason="Legal matter AI summary queue is not configured",
                )
            logger.warning(
                "Production legal matter AI summary worker is not wired yet",
                component="LegalMatterService",
                operation="queue_matter_ai_summary_generation",
                business_id=summary.get("business_id"),
                matter_id=summary.get("matter_id"),
                summary_id=summary.get("summary_id"),
                idempotency_key_hash=self._log_fingerprint(summary.get("idempotency_key")),
            )
            return
        if not self.matter_ai_summary_transport:
            self.matter_ai_summary_repository.mark_failed(
                business_id=summary["business_id"],
                summary_id=summary["summary_id"],
                failure_reason="Legal matter AI summary transport is not configured",
            )
            logger.warning(
                "Legal matter AI summary transport is not configured",
                component="LegalMatterService",
                operation="queue_matter_ai_summary_generation",
                business_id=summary.get("business_id"),
                matter_id=summary.get("matter_id"),
                summary_id=summary.get("summary_id"),
            )
            return
        message = self._matter_ai_summary_message(summary)
        try:
            self.matter_ai_summary_transport.send_summary_message(
                queue_url=self.settings.matter_ai_summary_queue_url,
                message=message,
                message_group_id=f"legal-matter-summary:{summary['business_id']}:{summary['matter_id']}",
                deduplication_id=message["idempotency_key"],
            )
            self.matter_ai_summary_repository.mark_queued(
                business_id=summary["business_id"],
                summary_id=summary["summary_id"],
            )
        except Exception as exc:  # noqa: BLE001 - queue send failure must not fail matter import.
            self.matter_ai_summary_repository.mark_failed(
                business_id=summary["business_id"],
                summary_id=summary["summary_id"],
                failure_reason=f"Could not queue matter AI summary generation: {self._error_message(exc)}",
            )
            logger.warning(
                "Could not queue legal matter AI summary generation",
                component="LegalMatterService",
                operation="queue_matter_ai_summary_generation",
                business_id=summary.get("business_id"),
                matter_id=summary.get("matter_id"),
                summary_id=summary.get("summary_id"),
                error_type=exc.__class__.__name__,
            )

    def _matter_ai_summary_message(self, summary: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
            "action": MATTER_AI_SUMMARY_ACTION,
            "business_id": summary["business_id"],
            "matter_id": summary["matter_id"],
            "summary_id": summary["summary_id"],
            "source_snapshot_id": summary["source_snapshot_id"],
            "source_normalized_hash": summary["source_normalized_hash"],
            "user_id": summary.get("generated_by"),
            "idempotency_key": summary["idempotency_key"],
        }

    def _matter_ai_summary_record(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        if not self.matter_ai_summary_repository:
            return None
        return self.matter_ai_summary_repository.find_by_id(
            business_id=business_id,
            summary_id=summary_id,
        )

    def _build_matter_ai_summary_brief(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any]:
        source_matter = normalized_payload.get("matter") if isinstance(normalized_payload, dict) else {}
        source_matter = source_matter if isinstance(source_matter, dict) else {}
        brief = {
            "matter": self._compact_dict(
                {
                    "matter_id": matter.get("matter_id"),
                    "title": matter.get("title") or source_matter.get("title"),
                    "cnr_number": matter.get("cnr_number") or source_matter.get("cnr_number"),
                    "court_name": matter.get("court_name") or source_matter.get("court_name"),
                    "case_type": matter.get("case_type") or source_matter.get("case_type"),
                    "case_type_full": matter.get("case_type_full") or source_matter.get("case_type_full"),
                    "status": matter.get("status") or source_matter.get("status"),
                    "court_stage": matter.get("court_stage") or source_matter.get("stage"),
                    "current_purpose": matter.get("current_purpose") or source_matter.get("current_purpose"),
                    "client_role": matter.get("client_role"),
                    "client_name": matter.get("client_name"),
                    "opponent_name": matter.get("opponent_name"),
                    "petitioners": matter.get("petitioners") or source_matter.get("petitioners"),
                    "respondents": matter.get("respondents") or source_matter.get("respondents"),
                    "advocates": matter.get("advocates") or source_matter.get("advocates"),
                    "acts_sections": matter.get("acts_sections") or source_matter.get("acts_sections"),
                    "next_date": matter.get("next_date") or source_matter.get("next_date"),
                    "filing_date": matter.get("filing_date") or source_matter.get("filing_date"),
                    "registration_date": matter.get("registration_date") or source_matter.get("registration_date"),
                    "last_business_text": matter.get("last_business_text") or source_matter.get("last_business_text"),
                    "judges": matter.get("judges") or source_matter.get("judges"),
                    "district": matter.get("district") or source_matter.get("district"),
                    "state": matter.get("state") or source_matter.get("state"),
                },
                max_value_chars=700,
            ),
            "timeline_highlights": self._compact_items(
                normalized_payload.get("timeline_events"),
                limit=12,
                fields=("event_date", "event_type", "title", "description", "business_text", "source_ref"),
            ),
            "recent_orders": self._compact_items(
                normalized_payload.get("orders"),
                limit=8,
                fields=("order_date", "title", "filename", "text_excerpt", "source_ref", "pdf_status"),
            ),
            "obligation_candidates": self._compact_items(
                normalized_payload.get("obligation_candidates"),
                limit=8,
                fields=("description", "responsible_party", "due_date", "source_ref", "proof_required"),
            ),
            "change_signals": self._compact_items(
                normalized_payload.get("change_signals"),
                limit=8,
                fields=("change_kind", "title", "description", "severity", "source_refs"),
            ),
            "source_limits": {
                "timeline_events_total": len(normalized_payload.get("timeline_events") or []),
                "orders_total": len(normalized_payload.get("orders") or []),
                "obligation_candidates_total": len(normalized_payload.get("obligation_candidates") or []),
                "change_signals_total": len(normalized_payload.get("change_signals") or []),
            },
        }
        return self._cap_matter_brief(brief)

    def _cap_matter_brief(self, brief: dict[str, Any]) -> dict[str, Any]:
        max_chars = int(getattr(self.settings, "matter_ai_summary_matter_brief_max_chars", 0) or 0)
        max_chars = max(max_chars, 2000)
        payload = json.dumps(brief, sort_keys=True, separators=(",", ":"), default=str)
        if len(payload) <= max_chars:
            brief["truncated"] = False
            return brief
        trimmed = dict(brief)
        for key in ("change_signals", "obligation_candidates", "recent_orders", "timeline_highlights"):
            items = list(trimmed.get(key) or [])
            while items and len(json.dumps(trimmed, sort_keys=True, separators=(",", ":"), default=str)) > max_chars:
                items.pop()
                trimmed[key] = items
        trimmed["truncated"] = True
        trimmed["truncation_reason"] = "matter_brief_max_chars"
        return trimmed

    def _compact_items(
        self,
        values: Any,
        *,
        limit: int,
        fields: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        if not isinstance(values, list):
            return []
        return [
            self._compact_dict(
                {field: item.get(field) for field in fields if isinstance(item, dict)},
                max_value_chars=500,
            )
            for item in values[: max(int(limit), 0)]
            if isinstance(item, dict)
        ]

    def _compact_dict(self, value: dict[str, Any], *, max_value_chars: int) -> dict[str, Any]:
        compact: dict[str, Any] = {}
        for key, item in value.items():
            if item in (None, "", [], {}):
                continue
            if isinstance(item, str):
                compact[key] = self._truncate_text(item, max_value_chars)
            elif isinstance(item, list):
                compact[key] = [
                    self._truncate_text(entry, 180) if isinstance(entry, str) else entry
                    for entry in item[:10]
                    if entry not in (None, "", [], {})
                ]
            else:
                compact[key] = item
        return compact

    def _matter_ai_summary_from_ce_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        structured = ce_response.get("structured_data")
        if isinstance(structured, dict) and structured.get("matter_ai_summary") is not None:
            payload = structured
        else:
            response_text = str(ce_response.get("response") or "").strip()
            if not response_text:
                raise ValueError("Empty CE matter summary response")
            try:
                parsed = json.loads(response_text)
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Invalid JSON in CE matter summary response") from exc
            if not isinstance(parsed, dict):
                raise ValueError("CE matter summary response JSON was not an object")
            payload = parsed

        matter_ai_summary = payload.get("matter_ai_summary")
        if not isinstance(matter_ai_summary, dict):
            raise ValueError("CE response did not include matter_ai_summary")
        summary_sections = matter_ai_summary.get("summary_sections")
        if not isinstance(summary_sections, dict) or not summary_sections:
            raise ValueError("matter_ai_summary.summary_sections is required")
        research_results = matter_ai_summary.get("research_results")
        if not isinstance(research_results, dict):
            research_results = (
                payload.get("research_results") if isinstance(payload.get("research_results"), dict) else {}
            )
        warnings = matter_ai_summary.get("warnings")
        if not isinstance(warnings, list):
            warnings = payload.get("warnings") if isinstance(payload.get("warnings"), list) else []
        token_usage = ce_response.get("token_usage") if isinstance(ce_response.get("token_usage"), dict) else {}
        return {
            "summary_sections": summary_sections,
            "research_results": research_results,
            "warnings": [warning for warning in warnings if isinstance(warning, dict)],
            "model_metadata": {
                "model_name": ce_response.get("model_name"),
                "token_usage": token_usage,
                "tool_slug": MATTER_AI_SUMMARY_TOOL,
            },
        }

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        value = str(message.get(key) or "").strip()
        if not value:
            raise ValueError(f"Legal matter AI summary worker message missing {key}")
        return value

    def _log_fingerprint(self, value: Any) -> str:
        try:
            from services.common.observability import log_fingerprint

            return log_fingerprint(value)
        except Exception:  # noqa: BLE001 - logging helper fallback only.
            return "<unavailable>"
