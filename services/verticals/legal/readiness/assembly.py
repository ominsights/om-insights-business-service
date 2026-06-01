"""Legal readiness packet assembly methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.trust_notices import legal_public_readiness_warning
from services.verticals.legal.readiness.dependencies import *


class LegalReadinessAssemblyMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def prepare_packet(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
        degradation_level: str = "none",
        degraded_sections: list[str] | None = None,
        degraded_reason: str | None = None,
        ai_sections_included: bool = False,
    ) -> dict[str, Any]:
        started_at = perf_counter()
        step_trace: list[dict[str, Any]] = []
        matter = self._trace_step(
            step_trace,
            "matter_load",
            lambda: self._get_matter_or_raise(business_id, matter_id),
        )

        timeline = self._trace_step(
            step_trace,
            "timeline_assembly",
            lambda: self.timeline_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            ),
        )
        obligations = self._trace_step(
            step_trace,
            "obligation_assembly",
            lambda: self.action_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            ),
        )
        change_signals = self._trace_step(
            step_trace,
            "change_signal_assembly",
            lambda: reviewable_change_signals_for_matter(
                matter,
                self.change_signal_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter_id,
                ),
            ),
        )
        documents, document_warnings = self._trace_step(
            step_trace,
            "document_readiness_assembly",
            lambda: self._document_readiness_items(business_id, matter),
        )
        source_coverage = self._trace_step(
            step_trace,
            "source_coverage_assembly",
            lambda: self._source_coverage_summary(timeline, obligations, documents),
        )
        source_snapshot = self._trace_step(
            step_trace,
            "source_snapshot_lookup",
            lambda: self._source_snapshot_for_packet(business_id, matter),
        )
        source_list = self._trace_step(
            step_trace,
            "source_list_assembly",
            lambda: self._readiness_source_list(
                matter,
                timeline,
                obligations,
                change_signals,
                documents,
                source_snapshot,
            ),
        )
        warnings = self._trace_step(
            step_trace,
            "warning_assembly",
            lambda: self._readiness_warnings(
                matter,
                timeline,
                obligations,
                documents,
                source_snapshot,
                source_coverage,
            ),
        )
        warnings.extend(document_warnings)

        sections = self._trace_step(
            step_trace,
            "section_assembly",
            lambda: [
                self._with_section_provenance(self._matter_facts_section(matter, source_list), source_list),
                self._with_section_provenance(self._court_sync_section(matter, change_signals), source_list),
                self._with_section_provenance(self._next_hearing_section(matter), source_list),
                self._with_section_provenance(self._recent_timeline_section(timeline), source_list),
                self._with_section_provenance(self._hearing_notes_section(timeline), source_list),
                self._with_section_provenance(self._open_obligations_section(obligations), source_list),
                self._with_section_provenance(
                    self._unanalyzed_sources_section(source_coverage, documents),
                    source_list,
                ),
                self._with_section_provenance(self._document_readiness_section(documents), source_list),
                self._with_section_provenance(self._document_roles_section(documents), source_list),
                self._with_section_provenance(self._proof_link_status_section(obligations, documents), source_list),
                self._with_section_provenance(
                    self._missing_proof_section(matter, obligations, documents),
                    source_list,
                ),
                self._with_section_provenance(
                    self._cannot_determine_section(matter, obligations, source_snapshot),
                    source_list,
                ),
                self._with_section_provenance(self._source_list_section(source_list), source_list),
            ],
        )

        now = datetime.now(timezone.utc)
        latency_ms = int((perf_counter() - started_at) * 1000)
        step_trace.append(
            {
                "step": "deterministic_packet_complete",
                "duration_ms": latency_ms,
                "status": "ok",
            }
        )
        degraded_sections = list(degraded_sections or [])
        if degradation_level not in {"none", "partial", "full"}:
            raise ValueError("Unsupported legal readiness degradation level")
        if degradation_level == "none":
            degraded_sections = []
            degraded_reason = None
        elif not degraded_sections:
            degraded_sections = ["ai_enhancement"]
        warnings = [
            safe_warning
            for warning in warnings
            if (safe_warning := legal_public_readiness_warning(warning))
        ]
        if degraded_reason:
            degraded_warning = legal_public_readiness_warning(degraded_reason)
            if degraded_warning and degraded_warning not in warnings:
                warnings.append(degraded_warning)

        packet = {
            "packet_id": str(uuid4()),
            "business_id": business_id,
            "matter_id": matter_id,
            "generated_at": now,
            "generated_by": generated_by,
            "status": "partial" if degradation_level == "full" else "completed",
            "sections": [section.model_dump(mode="json") for section in sections],
            "source_list": source_list,
            "source_map": source_list,
            "warnings": warnings,
            "staleness_warnings": self._staleness_warnings(matter),
            "coverage_summary": source_coverage["summary"],
            "source_coverage": source_coverage,
            "missed_important_feedback": {
                "prompt": "Did we miss anything important?",
                "response": None,
                "captured_at": None,
            },
            "linked_document_ids": list(matter.get("linked_document_ids") or []),
            "timeline_event_ids": [event["event_id"] for event in timeline if event.get("event_id")],
            "obligation_ids": [item["action_id"] for item in obligations if item.get("action_id")],
            "change_signal_ids": [item["change_id"] for item in change_signals if item.get("change_id")],
            "ai_sections": "included" if ai_sections_included else "not_included",
            "step_trace": step_trace,
            "degradation_level": degradation_level,
            "degraded_sections": degraded_sections,
            "degraded_reason": degraded_reason,
            "ai_sections_included": ai_sections_included,
            "model_metadata": {
                "ce_invoked": False,
                "mcp_invoked": False,
                "mode": "bs_deterministic_pre_phase_3",
                "ai_sections_included": ai_sections_included,
                "degradation_level": degradation_level,
                "degraded_reason": degraded_reason,
            },
            "latency_ms": latency_ms,
            "created_at": now,
        }
        created = self.readiness_repository.create(packet)
        self._log_readiness_packet_created(
            packet=created,
            matter=matter,
            timeline=timeline,
            obligations=obligations,
            documents=documents,
            change_signals=change_signals,
            source_snapshot=source_snapshot,
            source_coverage=source_coverage,
            latency_ms=latency_ms,
        )
        return created

    def prepare_readiness_packet_with_ai(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
        ce_available: bool = True,
    ) -> dict[str, Any]:
        """Generate a packet while keeping deterministic fallback as the baseline."""

        if not ce_available:
            return self.prepare_packet(
                business_id,
                matter_id,
                generated_by=generated_by,
                degradation_level="full",
                degraded_sections=["ai_enhancement"],
                degraded_reason="AI enhancement unavailable",
                ai_sections_included=False,
            )
        return self.prepare_packet(
            business_id,
            matter_id,
            generated_by=generated_by,
        )

    def get_latest_packet(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.find_latest(business_id, matter_id)

    def get_packet(self, business_id: str, matter_id: str, packet_id: str) -> dict[str, Any] | None:
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.find_by_id(business_id, matter_id, packet_id)

    def submit_feedback(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
        *,
        missed_important: bool,
        feedback_text: str | None,
        feedback_by: str,
    ) -> dict[str, Any] | None:
        """Persist lawyer feedback for a readiness packet after validating matter ownership."""
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.update_feedback(
            business_id,
            matter_id,
            packet_id,
            missed_important=missed_important,
            feedback_text=feedback_text,
            feedback_by=feedback_by,
        )

    def is_snapshot_expired(self, snapshot: dict[str, Any]) -> bool:
        expires_at = snapshot.get("expires_at")
        if not isinstance(expires_at, datetime):
            return False
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc)

    def _log_readiness_packet_created(
        self,
        *,
        packet: dict[str, Any],
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        change_signals: list[dict[str, Any]],
        source_snapshot: dict[str, Any] | None,
        source_coverage: dict[str, Any],
        latency_ms: int,
    ) -> None:
        """Emit one compact readiness event for production support debugging.

        The packet itself remains the audit artifact. This log is only a
        machine-readable pointer with counts and source-state flags, never raw
        court text, document text, notes, or lawyer-entered descriptions.
        """

        source_hint_fields = [
            field
            for field in ("court_stage", "current_purpose")
            if matter.get(field) not in (None, "", [], {})
        ]
        logger.info(
            "Legal readiness packet created",
            component="LegalReadinessService",
            operation="readiness_packet_created",
            business_id=packet.get("business_id"),
            matter_id=packet.get("matter_id"),
            packet_id=packet.get("packet_id"),
            status=packet.get("status"),
            ai_sections_included=packet.get("ai_sections_included"),
            degradation_level=packet.get("degradation_level"),
            degraded_sections=packet.get("degraded_sections") or [],
            warning_count=len(packet.get("warnings") or []),
            staleness_warning_count=len(packet.get("staleness_warnings") or []),
            source_count=len(packet.get("source_list") or []),
            section_count=len(packet.get("sections") or []),
            timeline_event_count=len(timeline),
            obligation_count=len(obligations),
            document_count=len(documents),
            change_signal_count=len(change_signals),
            source_snapshot_available=source_snapshot is not None,
            source_snapshot_id=(source_snapshot or {}).get("snapshot_id"),
            source_hint_fields=source_hint_fields,
            latest_hearing_missing_source=bool(source_coverage.get("latest_hearing_missing_source")),
            orders_analyzed=source_coverage.get("orders_analyzed"),
            orders_missing_pdf=source_coverage.get("orders_missing_pdf"),
            latency_ms=latency_ms,
        )

    def _trace_step(
        self,
        step_trace: list[dict[str, Any]],
        step: str,
        operation: Callable[[], T],
    ) -> T:
        started_at = perf_counter()
        status = "ok"
        try:
            return operation()
        except Exception:
            status = "failed"
            raise
        finally:
            step_trace.append(
                {
                    "step": step,
                    "duration_ms": int((perf_counter() - started_at) * 1000),
                    "status": status,
                }
            )

    def _with_section_provenance(
        self,
        section: LegalReadinessSection,
        source_list: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        sources_by_ref = {source.get("source_ref"): source for source in source_list if source.get("source_ref")}
        section_sources = [
            sources_by_ref[source_ref] for source_ref in section.source_refs if source_ref in sources_by_ref
        ]
        source_type = (
            "provider_import"
            if any(source.get("provider") in {"ecourts_india", "indian_kanoon"} for source in section_sources)
            else "user_manual"
        )
        confidence = "cannot_determine" if section.trust_state == "cannot_determine" else None
        snapshot_ids = [source.get("snapshot_id") for source in section_sources if source.get("snapshot_id")]
        document_ids = [source.get("document_id") for source in section_sources if source.get("document_id")]
        return section.model_copy(
            update={
                "provenance": ContentProvenance(
                    source_type=source_type,
                    confidence=confidence,
                    source_snapshot_id=snapshot_ids[0] if snapshot_ids else None,
                    source_document_ids=list(dict.fromkeys(document_ids)) or None,
                    source_refs=list(dict.fromkeys(section.source_refs)) or None,
                    extraction_run_id=None,
                    tool_slug=None,
                    source_model=None,
                    prompt_version=None,
                    extracted_at=None,
                    metadata={"section_key": section.section_key},
                ),
            }
        )

    def _get_matter_or_raise(self, business_id: str, matter_id: str) -> dict[str, Any]:
        matter = self.matter_repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )
        return matter

    def _ensure_matter_exists(self, business_id: str, matter_id: str) -> None:
        self._get_matter_or_raise(business_id, matter_id)
