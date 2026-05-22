"""Legal matter import confirmation and snapshot normalization methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *
from services.verticals.legal.providers.ecourts_india.evidence_shared import (
    NORMALIZED_EVIDENCE_KEYS,
)


class LegalMatterImportConfirmMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def confirm_import_from_snapshot(
        self,
        business_id: str,
        payload: ConfirmLegalMatterImportRequest,
        *,
        generated_by: str | None = None,
    ) -> LegalMatterImportConfirmResponse:
        existing = self.repository.find_by_import_snapshot(business_id, payload.snapshot_id)
        if existing:
            project_id = self._ensure_matter_project(
                business_id=business_id,
                matter=existing,
            )
            if project_id and existing.get("linked_project_id") != project_id:
                existing = self.repository.find_by_id(business_id, existing["matter_id"]) or existing
            self._dispatch_order_pdf_downloads_from_snapshot(
                business_id=business_id,
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                project_id=project_id or existing.get("linked_project_id"),
            )
            self._request_matter_ai_summary_from_snapshot(
                business_id=business_id,
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                generated_by=generated_by,
            )
            existing = self._enrich_matter_for_detail(business_id, existing["matter_id"]) or existing
            return LegalMatterImportConfirmResponse(
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                matter=existing,
                timeline_count=len(
                    self.timeline_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
                obligation_count=len(
                    self.action_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
                change_signal_count=len(
                    self.change_signal_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
            )

        snapshot = self.import_repository.find_by_id(business_id, payload.snapshot_id)
        if not snapshot:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="The import preview was not found or has expired",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=404,
            )

        self._ensure_import_snapshot_is_fresh(snapshot)
        normalized = self._normalized_payload_from_snapshot(snapshot)
        matter_draft = LegalMatterImportDraft.model_validate(normalized.get("matter") or {})
        matter_payload = payload.matter or self._matter_payload_from_import(matter_draft)
        if payload.client_role and not payload.matter:
            matter_payload = matter_payload.model_copy(update={"client_role": payload.client_role})
        if matter_payload.cnr_number:
            duplicate = self.repository.find_active_by_cnr(business_id, matter_payload.cnr_number)
            if duplicate:
                return self._confirm_existing_matter_for_snapshot(
                    business_id=business_id,
                    matter=duplicate,
                    snapshot_id=payload.snapshot_id,
                    generated_by=generated_by,
                )

            # Check if this CNR was recently deleted — warn but allow re-import
            tombstone = self.repository.find_deleted_by_cnr(business_id, matter_payload.cnr_number)
            if tombstone:
                logger.info(
                    "Re-importing previously deleted CNR",
                    component="LegalMatterService",
                    operation="confirm_import",
                    business_id=business_id,
                    cnr_number=matter_payload.cnr_number,
                    deleted_at=tombstone.get("deleted_at"),
                )

        matter = self.repository.create_from_import(
            business_id,
            matter_payload.model_dump(mode="json"),
            snapshot_id=payload.snapshot_id,
            provider=snapshot["provider"],
        )
        matter_id = matter["matter_id"]
        project_id = self._ensure_matter_project(
            business_id=business_id,
            matter=matter,
        )
        if project_id:
            matter = self.repository.find_by_id(business_id, matter_id) or matter
        if self._counts_against_active_matter_limit(matter.get("status")):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter_id,
                delta=1,
                source="vertical_legal_matter_import",
            )
        self.import_repository.mark_confirmed(business_id, payload.snapshot_id, matter_id)
        timeline = self.timeline_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            events=normalized.get("timeline_events") or [],
        )
        obligations = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            actions=normalized.get("obligation_candidates") or [],
        )
        change_signals = self.change_signal_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            changes=normalized.get("change_signals") or [],
        )
        self._dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=matter.get("linked_project_id") or project_id,
            orders=normalized.get("orders") or [],
        )
        self._request_matter_ai_summary_generation_safe(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            normalized_payload=normalized,
            generated_by=generated_by,
        )
        matter = self._enrich_matter_for_detail(business_id, matter_id) or matter
        return LegalMatterImportConfirmResponse(
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            matter=matter,
            timeline_count=len(timeline),
            obligation_count=len(obligations),
            change_signal_count=len(change_signals),
        )

    def _confirm_existing_matter_for_snapshot(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        snapshot_id: str,
        generated_by: str | None = None,
    ) -> LegalMatterImportConfirmResponse:
        project_id = self._ensure_matter_project(business_id=business_id, matter=matter)
        if project_id and matter.get("linked_project_id") != project_id:
            matter = self.repository.find_by_id(business_id, matter["matter_id"]) or matter
        self.import_repository.mark_confirmed(business_id, snapshot_id, matter["matter_id"])
        self._dispatch_order_pdf_downloads_from_snapshot(
            business_id=business_id,
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            project_id=project_id or matter.get("linked_project_id"),
        )
        self._request_matter_ai_summary_from_snapshot(
            business_id=business_id,
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            generated_by=generated_by,
        )
        matter = self._enrich_matter_for_detail(business_id, matter["matter_id"]) or matter
        return LegalMatterImportConfirmResponse(
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            matter=matter,
            timeline_count=len(
                self.timeline_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
            obligation_count=len(
                self.action_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
            change_signal_count=len(
                self.change_signal_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
        )

    def get_source_snapshot(
        self,
        business_id: str,
        matter_id: str,
    ) -> LegalMatterSourceSnapshotResponse:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )

        snapshot_id = matter.get("import_snapshot_id")
        if not snapshot_id:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="No provider snapshot is linked to this matter",
                provider="legal",
                status_code=404,
            )

        snapshot = self.import_repository.find_by_id(business_id, snapshot_id, include_expired=True)
        if not snapshot or snapshot.get("matter_id") not in {None, matter_id}:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="The provider snapshot was not found or has expired",
                provider="legal",
                status_code=404,
            )

        expired = self.readiness_service.is_snapshot_expired(snapshot)
        safe_snapshot = {
            **snapshot,
            "raw_snapshot_id": snapshot.get("snapshot_id"),
            "retained_until": snapshot.get("expires_at"),
            "source_refs": self.readiness_service.source_refs_from_snapshot(snapshot, matter),
            "source_index": self._redact_snapshot_value(
                snapshot.get("source_index") or (snapshot.get("normalized_payload") or {}).get("source_index") or {}
            ),
            "raw_payload": (None if expired else self._redact_snapshot_value(snapshot.get("raw_payload"))),
            "normalized_payload": (
                {} if expired else self._redact_snapshot_value(snapshot.get("normalized_payload")) or {}
            ),
        }
        if expired:
            safe_snapshot["warnings"] = [
                *(safe_snapshot.get("warnings") or []),
                {
                    "code": "LEGAL_SOURCE_SNAPSHOT_EXPIRED",
                    "message": "Raw provider payload retention has expired; normalized matter state remains available.",
                    "field": "raw_payload",
                    "trust_state": LegalProviderTrustState.cannot_determine.value,
                },
            ]
        return LegalMatterSourceSnapshotResponse.model_validate(safe_snapshot)

    def _dispatch_order_pdf_downloads_from_snapshot(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        project_id: str | None,
    ) -> None:
        if not project_id:
            return
        snapshot = self.import_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        normalized = self._normalized_payload_from_snapshot(snapshot or {})
        self._dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            orders=normalized.get("orders") or [],
        )

    def _dispatch_order_pdf_downloads(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str | None,
        orders: list[dict[str, Any]],
    ) -> None:
        if not self.order_pdf_service or not project_id or not orders:
            return
        self.order_pdf_service.dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            orders=orders,
        )

    def _request_matter_ai_summary_from_snapshot(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        generated_by: str | None,
    ) -> None:
        snapshot = self.import_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        if not snapshot:
            return
        normalized = self._normalized_payload_from_snapshot(snapshot)
        self._request_matter_ai_summary_generation_safe(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            normalized_payload=normalized,
            generated_by=generated_by,
        )

    def _request_matter_ai_summary_generation_safe(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
    ) -> None:
        try:
            self.request_matter_ai_summary_generation(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                normalized_payload=normalized_payload,
                generated_by=generated_by,
            )
        except Exception as exc:  # noqa: BLE001 - AI summary must not fail import confirmation.
            logger.warning(
                "Legal matter AI summary request failed after import confirmation",
                component="LegalMatterService",
                operation="request_matter_ai_summary_generation",
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                error_type=exc.__class__.__name__,
            )

    def _normalized_import_payload(
        self,
        result: dict[str, Any],
        obligations: list[LegalObligationCandidateDraft],
    ) -> dict[str, Any]:
        payload = {
            "matter": result["matter"].model_dump(mode="json"),
            "timeline_events": [
                self._drop_provider_only_fields(event.model_dump(mode="json"))
                for event in result.get("timeline_events") or []
            ],
            "orders": [order.model_dump(mode="json") for order in result.get("orders") or []],
            "obligation_candidates": [self._action_doc_from_obligation(obligation) for obligation in obligations],
            "change_signals": [
                self._drop_provider_only_fields(signal.model_dump(mode="json"))
                for signal in result.get("change_signals") or []
            ],
        }
        for key in NORMALIZED_EVIDENCE_KEYS:
            value = result.get(key)
            if value not in (None, [], {}):
                payload[key] = value
        return payload

    def _ensure_import_snapshot_is_fresh(self, snapshot: dict[str, Any]) -> None:
        """Allow only refreshed, importable Case Detail previews to become matters.

        Preview can be called in poll/check mode without triggering a new
        provider refresh, and refresh-request snapshots can exist before Case
        Detail is available. Those records are useful UI state, but they are not
        trustworthy enough to become the first imported court record.
        """
        if snapshot.get("request_kind") != "import_cnr_preview":
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_READY",
                message="Use a refreshed import preview before confirming this matter.",
                provider=snapshot.get("provider") or LegalProviderSource.ecourts_india.value,
                status_code=409,
            )
        normalized_payload = snapshot.get("normalized_payload") or {}
        if not isinstance(normalized_payload.get("matter"), dict):
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_READY",
                message="Use a refreshed import preview before confirming this matter.",
                provider=snapshot.get("provider") or LegalProviderSource.ecourts_india.value,
                status_code=409,
            )
        provider_transport = normalized_payload.get("provider_transport")
        import_freshness = provider_transport.get("import_freshness") if isinstance(provider_transport, dict) else None
        if import_freshness != "cached_case_detail":
            return
        raise LegalProviderError(
            code="LEGAL_IMPORT_REFRESH_REQUIRED",
            message="Refresh court data before importing this matter.",
            provider=snapshot.get("provider") or LegalProviderSource.ecourts_india.value,
            status_code=409,
        )

    def _normalized_payload_from_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        """Apply the current normalizer to retained raw provider payloads.

        This keeps stored previews useful after normalization fixes without
        spending another provider call, and prevents stale normalized snapshots
        from becoming the source of truth during confirm/replay.
        """
        raw_payload = snapshot.get("raw_payload")
        normalizer = getattr(self.court_data_provider, "normalize_cached_case_detail", None)
        if isinstance(raw_payload, dict) and callable(normalizer):
            try:
                result = normalizer(
                    raw_payload,
                    request_kind=str(snapshot.get("request_kind") or "cached_case_detail"),
                )
                obligations = self._candidate_obligations_for_orders(result.get("orders") or [])
                return self._normalized_import_payload(result, obligations)
            except Exception as exc:
                logger.warning(
                    "Stored legal import snapshot re-normalization failed; using stored normalized payload",
                    component="LegalMatterService",
                    operation="renormalize_import_snapshot",
                    business_id=snapshot.get("business_id"),
                    snapshot_id=snapshot.get("snapshot_id"),
                    error=str(exc),
                )
        return snapshot.get("normalized_payload") or {}

    def _matter_payload_from_import(self, draft: LegalMatterImportDraft) -> CreateLegalMatterRequest:
        petitioner = draft.petitioners[0] if draft.petitioners else "Client"
        respondent = draft.respondents[0] if draft.respondents else None
        status = self._matter_status_from_import(draft.status)
        status_stage = status_text_as_proceeding_stage(draft.status)
        court_stage = draft.stage or status_stage
        current_purpose = draft.current_purpose or draft.stage or status_stage
        return CreateLegalMatterRequest(
            title=self._clip(draft.title or self._fallback_title(draft), 240),
            matter_type="litigation",
            status=status,
            court_type=draft.court_type,
            court_name=self._clip(draft.court_name or "Court not available", 240),
            case_type=draft.case_type,
            case_type_full=draft.case_type_full,
            case_number=draft.case_number or draft.registration_number,
            cnr_number=draft.cnr_number,
            filing_number=draft.filing_number,
            registration_number=draft.registration_number,
            court_stage=court_stage,
            current_purpose=current_purpose,
            client_name=self._clip(petitioner, 200),
            client_role="petitioner",
            opponent_name=self._clip(respondent, 200) if respondent else None,
            petitioners=draft.petitioners,
            respondents=draft.respondents,
            advocates=draft.advocates,
            respondent_advocates=draft.respondent_advocates,
            acts_sections=draft.acts_sections,
            next_date=self._safe_date(draft.next_date),
            filing_date=self._safe_date(draft.filing_date),
            registration_date=self._safe_date(draft.registration_date),
            decision_date=self._safe_date(draft.decision_date),
            first_hearing_date=self._safe_date(draft.first_hearing_date),
            last_hearing_date=self._safe_date(draft.last_hearing_date),
            last_business_text=draft.last_business_text,
            provider_data_modified_at=draft.provider_data_modified_at,
            limitation_date=None,
            linked_project_id=None,
            linked_document_ids=[],
            practice_area=draft.case_type,
            notes="Imported from court data. Review all imported fields before relying on them.",
            tags=["imported", "ecourts"],
            case_duration_days=draft.case_duration_days,
            hearing_count=draft.hearing_count,
            order_count=draft.order_count,
            district=draft.district,
            state=draft.state,
            judges=draft.judges,
        )

    def _matter_status_from_import(self, status: str | None) -> str:
        return normalize_court_status(status)

    def _fallback_title(self, draft: LegalMatterImportDraft) -> str:
        if draft.petitioners and draft.respondents:
            return f"{draft.petitioners[0]} vs {draft.respondents[0]}"
        if draft.cnr_number:
            return f"Matter {draft.cnr_number}"
        return "Imported legal matter"

    def _safe_date(self, value: str | None) -> str | None:
        if not value:
            return None
        text = value.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return text
        for date_format in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(text, date_format).date().isoformat()
            except ValueError:
                continue
        return None

    def _bounded_retry_after(self, value: Any) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS
        return min(max(parsed, 1), 60)

    def _redact_snapshot_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, item in value.items():
                key_lower = str(key).lower()
                if any(secret in key_lower for secret in SNAPSHOT_SECRET_KEY_PARTS):
                    continue
                else:
                    redacted[key] = self._redact_snapshot_value(item)
            return redacted
        if isinstance(value, list):
            return [self._redact_snapshot_value(item) for item in value]
        return value

    def _request_id(self, business_id: str, operation: str = "proof") -> str:
        return f"legal-{operation}-{business_id}-{uuid4()}"

    def _drop_provider_only_fields(self, value: dict[str, Any]) -> dict[str, Any]:
        next_value = dict(value)
        next_value.pop("provider", None)
        next_value.pop("source_warnings", None)
        return next_value
