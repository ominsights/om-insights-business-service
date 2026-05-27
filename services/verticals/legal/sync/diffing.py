"""Legal provider sync diffing methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from collections import Counter, defaultdict

from services.verticals.legal.policies.change_signal_evaluator import evaluate_change_signal
from services.verticals.legal.sync.dependencies import *
from services.verticals.legal.sync.evidence_diff import evidence_change_signal_drafts


PROVIDER_PLACEHOLDER_ALNUM_VALUES = {
    "NA",
    "NIL",
    "NONE",
    "NULL",
    "UNKNOWN",
    "NOTAVAILABLE",
    "NOTAPPLICABLE",
    "NOTKNOWN",
    "UNAVAILABLE",
}


class LegalMatterSyncDiffingMixin:
    """Internal workflow slice mixed into LegalMatterSyncService."""

    def _new_timeline_docs(
        self,
        existing_timeline: list[dict[str, Any]],
        timeline_events: list[LegalTimelineEventDraft],
    ) -> list[dict[str, Any]]:
        existing_by_ref: dict[str, list[dict[str, Any]]] = defaultdict(list)
        existing_by_identity: dict[str, list[dict[str, Any]]] = defaultdict(list)
        existing_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for event in existing_timeline:
            if event.get("source_ref"):
                self._append_unique_timeline_candidate(existing_by_ref, str(event["source_ref"]), event)
            for identity_key in self._timeline_identity_candidates(event):
                self._append_unique_timeline_candidate(existing_by_identity, identity_key, event)
            if event.get("event_date"):
                existing_by_date[self._timeline_event_date_key(event)].append(event)

        fresh_identity_counts = Counter(
            identity_key
            for event in timeline_events
            for identity_key in self._timeline_identity_candidates(self._timeline_doc(event))
        )
        fresh_date_counts = Counter(
            self._timeline_event_date_key(self._timeline_doc(event))
            for event in timeline_events
            if self._timeline_event_date_key(self._timeline_doc(event))
        )

        docs: list[dict[str, Any]] = []
        for event in timeline_events:
            event_doc = self._timeline_doc(event)
            existing_event = self._matching_existing_timeline_event(
                event_doc,
                existing_by_ref=existing_by_ref,
                existing_by_identity=existing_by_identity,
                existing_by_date=existing_by_date,
                fresh_identity_counts=fresh_identity_counts,
                fresh_date_counts=fresh_date_counts,
            )
            if existing_event:
                if self._should_enrich_timeline_entry(existing_event, event_doc):
                    enriched = self._enrich_existing_timeline_entry(existing_event, event_doc)
                    if enriched:
                        if enriched.get("source_ref"):
                            self._append_unique_timeline_candidate(
                                existing_by_ref,
                                str(enriched["source_ref"]),
                                enriched,
                            )
                        for enriched_identity_key in self._timeline_identity_candidates(enriched):
                            self._append_unique_timeline_candidate(
                                existing_by_identity,
                                enriched_identity_key,
                                enriched,
                            )
                        if enriched.get("event_date"):
                            date_key = self._timeline_event_date_key(enriched)
                            if enriched not in existing_by_date[date_key]:
                                existing_by_date[date_key].append(enriched)
                continue
            if event_doc.get("source_ref"):
                self._append_unique_timeline_candidate(existing_by_ref, str(event_doc["source_ref"]), event_doc)
            for identity_key in self._timeline_identity_candidates(event_doc):
                self._append_unique_timeline_candidate(existing_by_identity, identity_key, event_doc)
            if event_doc.get("event_date"):
                existing_by_date[self._timeline_event_date_key(event_doc)].append(event_doc)
            docs.append(event_doc)
        return docs

    def _append_unique_timeline_candidate(
        self,
        index: dict[str, list[dict[str, Any]]],
        key: str,
        event: dict[str, Any],
    ) -> None:
        if not key:
            return
        event_id = event.get("event_id")
        for existing in index[key]:
            if event_id and existing.get("event_id") == event_id:
                return
            if not event_id and existing is event:
                return
        index[key].append(event)

    def _matching_existing_timeline_event(
        self,
        event_doc: dict[str, Any],
        *,
        existing_by_ref: dict[str, list[dict[str, Any]]],
        existing_by_identity: dict[str, list[dict[str, Any]]],
        existing_by_date: dict[str, list[dict[str, Any]]],
        fresh_identity_counts: Counter,
        fresh_date_counts: Counter,
    ) -> dict[str, Any] | None:
        source_ref = str(event_doc.get("source_ref") or "")
        if source_ref and len(existing_by_ref.get(source_ref) or []) == 1:
            return existing_by_ref[source_ref][0]
        for identity_key in self._timeline_identity_candidates(event_doc):
            existing_matches = existing_by_identity.get(identity_key) or []
            if len(existing_matches) == 1 and fresh_identity_counts.get(identity_key) == 1:
                return existing_matches[0]
        date_key = self._timeline_event_date_key(event_doc)
        # Date fallback is intentionally narrow. Many Indian court rows share a
        # date, so we only use it for the common compact-to-rich hearing
        # enrichment case, and only when there is exactly one row on both sides.
        existing_date_matches = existing_by_date.get(date_key) or []
        if date_key and fresh_date_counts.get(date_key) == 1 and len(existing_date_matches) == 1:
            existing_event = existing_date_matches[0]
            if self._timeline_date_fallback_allowed(existing_event, event_doc):
                return existing_event
        return None

    def _timeline_date_fallback_allowed(self, existing: dict[str, Any], fresh: dict[str, Any]) -> bool:
        return self._timeline_fallback_kind(existing) == self._timeline_fallback_kind(fresh) == "hearing"

    def _timeline_fallback_kind(self, event: dict[str, Any]) -> str:
        event_type = self._timeline_event_type_identity(event.get("event_type"))
        if event_type:
            return event_type
        title = self._timeline_title_identity(event.get("title"))
        return title if title == "hearing" else ""

    def _should_enrich_timeline_entry(self, existing: dict[str, Any], fresh: dict[str, Any]) -> bool:
        """Check if the existing timeline entry should be updated with richer data."""
        existing_desc = str(existing.get("description") or "").strip()
        fresh_desc = str(fresh.get("description") or "").strip()
        existing_title = str(existing.get("title") or "").strip().lower()
        fresh_title = str(fresh.get("title") or "").strip().lower()
        if fresh_desc and len(fresh_desc) > len(existing_desc) and fresh_desc != existing_desc:
            return True
        if fresh.get("next_hearing_date") and not existing.get("next_hearing_date"):
            return True
        if fresh_title and fresh_title != "court hearing" and existing_title in {"", "court hearing"}:
            return True
        if self._timeline_provider_field_changed(existing, fresh):
            return True
        return False

    def _enrich_existing_timeline_entry(self, existing: dict[str, Any], fresh: dict[str, Any]) -> dict[str, Any] | None:
        """Update an existing timeline entry with richer description from fresh data."""
        event_id = existing.get("event_id")
        business_id = existing.get("business_id")
        matter_id = existing.get("matter_id")
        if not event_id or not business_id or not matter_id:
            return None
        updates: dict[str, Any] = {}
        if fresh.get("description") and len(str(fresh["description"])) > len(str(existing.get("description") or "")):
            updates["description"] = fresh["description"]
        if fresh.get("next_hearing_date") and not existing.get("next_hearing_date"):
            updates["next_hearing_date"] = fresh["next_hearing_date"]
        if fresh.get("title") and fresh["title"] != "Court hearing" and existing.get("title") == "Court hearing":
            updates["title"] = fresh["title"]
        if fresh.get("source_ref") and self._is_compact_hearing_source_ref(existing.get("source_ref")):
            updates["source_ref"] = fresh["source_ref"]
        for field in (
            "business_text",
            "court_officer",
            "next_purpose",
            "source_raw_path",
            "source_raw_paths",
            "source_raw_keys",
            "source_value_excerpt",
            "importance",
            "context_reasons",
            "trust_state",
        ):
            if self._should_update_timeline_provider_field(existing, fresh, field):
                updates[field] = fresh[field]
        if self._should_update_timeline_confidence(existing, fresh):
            updates["confidence"] = fresh["confidence"]
        if not updates:
            return None
        return self.timeline_repository.update_event_fields(
            business_id=business_id,
            matter_id=matter_id,
            event_id=event_id,
            updates=updates,
        )

    def _is_compact_hearing_source_ref(self, source_ref: Any) -> bool:
        value = str(source_ref or "")
        return value.startswith("hearing_history[") or "historyOfCaseHearings" in value

    def _timeline_provider_field_changed(self, existing: dict[str, Any], fresh: dict[str, Any]) -> bool:
        for field in (
            "business_text",
            "court_officer",
            "next_purpose",
            "source_raw_path",
            "source_raw_paths",
            "source_raw_keys",
            "source_value_excerpt",
            "importance",
            "context_reasons",
            "trust_state",
        ):
            if self._should_update_timeline_provider_field(existing, fresh, field):
                return True
        return self._should_update_timeline_confidence(existing, fresh)

    def _should_update_timeline_provider_field(
        self,
        existing: dict[str, Any],
        fresh: dict[str, Any],
        field: str,
    ) -> bool:
        if field not in fresh:
            return False
        fresh_value = fresh.get(field)
        if fresh_value in (None, "", []):
            return False
        return self._timeline_provider_value_key(existing.get(field)) != self._timeline_provider_value_key(fresh_value)

    def _should_update_timeline_confidence(self, existing: dict[str, Any], fresh: dict[str, Any]) -> bool:
        if "confidence" not in fresh or fresh.get("confidence") is None:
            return False
        try:
            fresh_confidence = float(fresh.get("confidence"))
        except (TypeError, ValueError):
            return False
        try:
            existing_confidence = float(existing.get("confidence") or 0)
        except (TypeError, ValueError):
            existing_confidence = 0
        return fresh_confidence > existing_confidence

    def _timeline_provider_value_key(self, value: Any) -> Any:
        if isinstance(value, list):
            return tuple(self._timeline_provider_value_key(item) for item in value)
        if isinstance(value, dict):
            return tuple(
                (str(key), self._timeline_provider_value_key(value[key]))
                for key in sorted(value)
            )
        if isinstance(value, str):
            return " ".join(value.split())
        return value

    def _new_obligation_docs(
        self,
        existing_obligations: list[dict[str, Any]],
        candidates: list[LegalObligationCandidateDraft],
    ) -> list[dict[str, Any]]:
        existing_order_keys = {
            obligation.get("source_order_id") or obligation.get("source_ref") for obligation in existing_obligations
        }
        docs: list[dict[str, Any]] = []
        for candidate in candidates:
            key = candidate.source_order_id or candidate.source_ref
            if key and key in existing_order_keys:
                continue
            if key:
                existing_order_keys.add(key)
            docs.append(self._action_doc_from_obligation(candidate))
        return docs

    def _change_signal_docs(
        self,
        *,
        matter: dict[str, Any],
        fresh_matter: LegalMatterImportDraft,
        provider_status: str | None,
        created_timeline_count: int,
        created_obligation_count: int,
        warnings: list[LegalProviderWarning],
        snapshot_id: str,
        existing_signals: list[dict[str, Any]],
        new_pdf_available_count: int = 0,
        created_timeline_refs: list[str] | None = None,
        created_obligation_refs: list[str] | None = None,
        new_pdf_available_refs: list[str] | None = None,
        previous_normalized_payload: dict[str, Any] | None = None,
        fresh_normalized_payload: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        detected_at = datetime.now(timezone.utc)
        candidates: list[LegalChangeSignalDraft] = []
        fresh_status = provider_status or self._matter_status_from_import(fresh_matter.status)
        fresh_stage = self._fresh_court_stage(fresh_matter)
        fresh_purpose = self._fresh_current_purpose(fresh_matter)
        provider_next_date = self._safe_date(fresh_matter.next_date)
        # Don't compare court lifecycle facts against local workspace lifecycle
        # states; that creates trust-breaking "status changed" signals.
        stored_status = matter.get("status")
        should_compare_status = stored_status != "inactive_over_limit"
        comparable_stored_status = (
            self._canonical_stored_status(stored_status) if should_compare_status else stored_status
        )
        self._append_field_change(
            candidates,
            change_kind="next_date_changed",
            title="Listed date changed",
            field_label="listed date",
            previous_value=matter.get("next_date"),
            new_value=provider_next_date,
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:next_date",
        )
        if not provider_next_date and matter.get("next_date"):
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="next_date_cleared",
                    title="Listed date not reported",
                    description=(
                        "Provider no longer reports a listed date. "
                        "Refresh again before relying on preparation facts."
                    ),
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:next_date",
                    previous_value=matter.get("next_date"),
                    new_value=None,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )
        if should_compare_status:
            self._append_field_change(
                candidates,
                change_kind="status_changed",
                title="Case status changed",
                field_label="case status",
                previous_value=comparable_stored_status,
                new_value=fresh_status,
                detected_at=detected_at,
                source_ref=f"refresh:{snapshot_id}:status",
            )
        self._append_field_change(
            candidates,
            change_kind="stage_changed",
            title="Case stage changed",
            field_label="case stage",
            previous_value=matter.get("court_stage"),
            new_value=fresh_stage,
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:stage",
        )
        if self._normalized_text(fresh_purpose) != self._normalized_text(fresh_stage):
            self._append_field_change(
                candidates,
                change_kind="purpose_changed",
                title="Hearing purpose changed",
                field_label="hearing purpose",
                previous_value=matter.get("current_purpose"),
                new_value=fresh_purpose,
                detected_at=detected_at,
                source_ref=f"refresh:{snapshot_id}:purpose",
            )
        self._append_field_change(
            candidates,
            change_kind="last_hearing_changed",
            title="Last hearing updated",
            field_label="last hearing date",
            previous_value=matter.get("last_hearing_date"),
            new_value=self._safe_date(fresh_matter.last_hearing_date),
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:last-hearing",
        )
        self._append_field_change(
            candidates,
            change_kind="last_business_changed",
            title="Court business updated",
            field_label="latest court business",
            previous_value=matter.get("last_business_text"),
            new_value=fresh_matter.last_business_text,
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:last-business",
        )
        if self._list_changed(matter.get("judges"), fresh_matter.judges):
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="bench_changed",
                    title="Bench changed",
                    description="Provider now reports a different judge or bench.",
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:bench",
                    previous_value=matter.get("judges") or [],
                    new_value=fresh_matter.judges,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )

        if created_timeline_count:
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="new_timeline_events",
                    title="New hearing history found",
                    description=f"{created_timeline_count} new timeline event(s) were found in court data.",
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:timeline",
                    source_refs=created_timeline_refs or [],
                    previous_value=0,
                    new_value=created_timeline_count,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )
        if created_obligation_count:
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="new_order_records",
                    title="New order records found",
                    description=f"{created_obligation_count} new order review candidate(s) were created.",
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:orders",
                    source_refs=created_obligation_refs or [],
                    previous_value=0,
                    new_value=created_obligation_count,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )
        if new_pdf_available_count:
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="new_order_pdf_available",
                    title="New order PDF available",
                    description=(
                        f"{new_pdf_available_count} existing order PDF link(s) are now available from court data."
                    ),
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:order-pdfs",
                    source_refs=new_pdf_available_refs or [],
                    previous_value=0,
                    new_value=new_pdf_available_count,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )
        if fresh_normalized_payload:
            candidates.extend(
                evidence_change_signal_drafts(
                    previous_payload=previous_normalized_payload,
                    fresh_payload=fresh_normalized_payload,
                    detected_at=detected_at,
                )
            )

        existing_keys = {
            signal.get("resolution_key")
            or self._signal_duplicate_key(signal.get("change_kind"), signal.get("new_value"))
            for signal in existing_signals
            if signal.get("is_new_since_last_review")
        }
        docs: list[dict[str, Any]] = []
        for signal in candidates:
            evaluated_signal = evaluate_change_signal(signal, matter=matter)
            key = evaluated_signal.resolution_key or self._signal_duplicate_key(
                evaluated_signal.change_kind,
                evaluated_signal.new_value,
            )
            if key in existing_keys:
                continue
            existing_keys.add(key)
            docs.append(self._change_doc(evaluated_signal))
        return docs

    def _provider_state_update(
        self,
        fresh_matter: LegalMatterImportDraft,
        *,
        provider_status: str | None = None,
    ) -> dict[str, Any]:
        status = provider_status or self._matter_status_from_import(fresh_matter.status)
        updates: dict[str, Any] = {}
        if status:
            updates["status"] = status
        provider_next_date = self._safe_date(fresh_matter.next_date)
        if provider_next_date or fresh_matter.next_date is None:
            updates["next_date"] = provider_next_date
            updates["next_date_source"] = LegalProviderSource.ecourts_india.value
        fresh_stage = self._fresh_court_stage(fresh_matter)
        fresh_purpose = self._fresh_current_purpose(fresh_matter)
        optional_fields = {
            "court_type": fresh_matter.court_type,
            "court_name": fresh_matter.court_name,
            "case_type": fresh_matter.case_type,
            "case_type_full": fresh_matter.case_type_full,
            "case_number": fresh_matter.case_number,
            "filing_number": fresh_matter.filing_number,
            "registration_number": fresh_matter.registration_number,
            "court_stage": fresh_stage,
            "current_purpose": fresh_purpose,
            "last_hearing_date": self._safe_date(fresh_matter.last_hearing_date),
            "last_business_text": fresh_matter.last_business_text,
            "provider_data_modified_at": fresh_matter.provider_data_modified_at,
            "registration_date": self._safe_date(fresh_matter.registration_date),
            "decision_date": self._safe_date(fresh_matter.decision_date),
            "first_hearing_date": self._safe_date(fresh_matter.first_hearing_date),
            "case_duration_days": fresh_matter.case_duration_days,
            "hearing_count": fresh_matter.hearing_count,
            "order_count": fresh_matter.order_count,
            "district": fresh_matter.district,
            "state": fresh_matter.state,
            "petitioners": fresh_matter.petitioners,
            "respondents": fresh_matter.respondents,
            "judges": fresh_matter.judges,
            "advocates": fresh_matter.advocates,
            "respondent_advocates": fresh_matter.respondent_advocates,
            "acts_sections": fresh_matter.acts_sections,
        }
        for key, value in optional_fields.items():
            if value not in (None, "", []):
                updates[key] = value
        return updates

    def _clear_stale_provider_placeholders(
        self,
        matter: dict[str, Any],
        provider_state: dict[str, Any],
        fresh_matter: LegalMatterImportDraft,
    ) -> dict[str, Any]:
        """Clear old placeholder-only provider fields after normalization drops them."""
        cleaned = dict(provider_state)
        for key in ("advocates", "respondent_advocates"):
            if key in cleaned:
                continue
            fresh_values = getattr(fresh_matter, key, None)
            if fresh_values == [] and self._provider_placeholder_sequence(matter.get(key)):
                cleaned[key] = []
        return cleaned

    def _fresh_court_stage(self, fresh_matter: LegalMatterImportDraft) -> str | None:
        return fresh_matter.stage or status_text_as_proceeding_stage(fresh_matter.status)

    def _fresh_current_purpose(self, fresh_matter: LegalMatterImportDraft) -> str | None:
        return fresh_matter.current_purpose or self._fresh_court_stage(fresh_matter)

    def _matter_state_changed(self, matter: dict[str, Any], provider_state: dict[str, Any]) -> bool:
        if "status" in provider_state:
            stored_status = matter.get("status")
            if stored_status != "inactive_over_limit":
                if self._canonical_stored_status(stored_status) != str(provider_state.get("status") or ""):
                    return True
        if "next_date" in provider_state and str(matter.get("next_date") or "") != str(
            provider_state.get("next_date") or ""
        ):
            return True
        for key in (
            "court_type",
            "court_name",
            "case_type",
            "case_type_full",
            "case_number",
            "filing_number",
            "registration_number",
            "court_stage",
            "current_purpose",
            "last_hearing_date",
            "last_business_text",
        ):
            if key in provider_state and self._normalized_text(matter.get(key)) != self._normalized_text(
                provider_state.get(key)
            ):
                return True
        for key in ("petitioners", "respondents", "judges", "advocates", "respondent_advocates"):
            if key in provider_state and self._list_changed(matter.get(key), provider_state.get(key)):
                return True
        return False

    def _material_matter_state_changed(self, matter: dict[str, Any], provider_state: dict[str, Any]) -> bool:
        """Return whether provider state changed the court story, not just display labels.

        Sync may legitimately self-heal provider-owned display fields such as a
        full court name or missing filing number. Those should update the matter
        row quietly, but they should not tell a lawyer that new court activity
        was found.
        """

        if "status" in provider_state:
            stored_status = matter.get("status")
            if stored_status != "inactive_over_limit":
                if self._canonical_stored_status(stored_status) != str(provider_state.get("status") or ""):
                    return True
        if "next_date" in provider_state and str(matter.get("next_date") or "") != str(
            provider_state.get("next_date") or ""
        ):
            return True
        for key in ("court_stage", "current_purpose", "last_hearing_date", "last_business_text"):
            if key in provider_state and self._normalized_text(matter.get(key)) != self._normalized_text(
                provider_state.get(key)
            ):
                return True
        if "judges" in provider_state and self._list_changed(matter.get("judges"), provider_state.get("judges")):
            return True
        return False

    def _protect_lawyer_owned_party_fields(
        self,
        matter: dict[str, Any],
        provider_state: dict[str, Any],
        previous_normalized_payload: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Skip provider party updates after a lawyer has edited party names."""
        protected_state = dict(provider_state)
        previous_matter = (previous_normalized_payload or {}).get("matter")
        if not isinstance(previous_matter, dict):
            previous_matter = {}

        for key in ("petitioners", "respondents"):
            if key not in protected_state:
                continue
            previous_provider_value = previous_matter.get(key)
            if self._lawyer_owned_party_sequence(matter.get(key)) != self._lawyer_owned_party_sequence(
                previous_provider_value
            ):
                protected_state.pop(key, None)
        return protected_state

    def _canonical_stored_status(self, status: Any) -> str:
        value = str(status or "").strip()
        if not value:
            return ""
        return normalize_court_status(value)

    def _append_field_change(
        self,
        candidates: list[LegalChangeSignalDraft],
        *,
        change_kind: str,
        title: str,
        field_label: str,
        previous_value: Any,
        new_value: Any,
        detected_at: datetime,
        source_ref: str,
    ) -> None:
        if not new_value or self._normalized_text(previous_value) == self._normalized_text(new_value):
            return
        candidates.append(
            LegalChangeSignalDraft(
                provider=LegalProviderSource.ecourts_india,
                change_kind=change_kind,
                title=title,
                description=(
                    f"Provider now reports {field_label} as {new_value}. "
                    "Review before relying on refreshed matter facts."
                ),
                detected_at=detected_at,
                source_type="provider",
                source_ref=source_ref,
                previous_value=previous_value,
                new_value=new_value,
                trust_state=LegalProviderTrustState.provider_verified,
            )
        )

    def _normalized_text(self, value: Any) -> str:
        if isinstance(value, datetime):
            return value.astimezone(timezone.utc).isoformat()
        return " ".join(str(value or "").strip().split())

    def _list_changed(self, previous_value: Any, new_value: Any) -> bool:
        previous = self._normalized_string_set(previous_value)
        new = self._normalized_string_set(new_value)
        return bool(new) and previous != new

    def _normalized_string_set(self, value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            values = [value]
        elif isinstance(value, list):
            values = value
        else:
            values = [value]
        return tuple(
            sorted({" ".join(str(item or "").strip().lower().split()) for item in values if str(item or "").strip()})
        )

    def _provider_placeholder_sequence(self, value: Any) -> tuple[str, ...]:
        values = self._raw_string_sequence(value)
        if not values:
            return ()
        placeholders = tuple(item for item in values if self._is_provider_placeholder_value(item))
        return placeholders if len(placeholders) == len(values) else ()

    def _raw_string_sequence(self, value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            values = [value]
        elif isinstance(value, list):
            values = value
        else:
            values = [value]
        return tuple(str(item or "").strip() for item in values if str(item or "").strip())

    def _is_provider_placeholder_value(self, value: Any) -> bool:
        normalized = " ".join(str(value or "").strip().upper().replace("_", " ").split())
        if not normalized or not any(char.isalnum() for char in normalized):
            return True
        compact = "".join(char for char in normalized if char.isalnum())
        return compact in PROVIDER_PLACEHOLDER_ALNUM_VALUES

    def _lawyer_owned_party_sequence(self, value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            values = [value]
        elif isinstance(value, list):
            values = value
        else:
            values = [value]
        return tuple(" ".join(str(item or "").strip().split()) for item in values if str(item or "").strip())
