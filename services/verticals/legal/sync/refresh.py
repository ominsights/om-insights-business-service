"""Legal provider sync refresh methods.

Existing matter refresh is stricter than first import settling: the saved matter
and last active source snapshot are the baseline truth. A pending refresh may
record provider observations, but those observations must not outrank the saved
baseline or turn a later stale response into "fresh". Only proven Case Detail can
produce `no_changes` or source deltas.

Reference:
`ominsights-docs/verticals/legal/LEGAL_ECOURTS_REFRESH_FRESHNESS_PROOF_2026_06_02.md`.
"""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from models.verticals.legal.fingerprints import (
    stable_hash,
)
from services.verticals.legal.matters.source_context.court_signal_summary import (
    highest_signal_severity,
    summary_relevant_court_signals,
)
from services.verticals.legal.matters.source_context.models import LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION
from services.verticals.legal.providers.ecourts_india.freshness import merge_provider_freshness
from services.verticals.legal.sync.dependencies import *

LEGAL_REFRESH_MAX_WAIT_SECONDS = 300


class LegalMatterSyncRefreshMixin:
    """Internal workflow slice mixed into LegalMatterSyncService."""

    async def check_for_updates(
        self,
        *,
        business_id: str,
        matter_id: str,
        request_id: str,
    ) -> LegalMatterCheckUpdatesResponse:
        matter = self.matter_repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )

        cnr_number = matter.get("cnr_number")
        if not cnr_number:
            updated_matter = self.matter_repository.mark_checked(
                business_id,
                matter_id,
                sync_status="no_cnr",
                successful=False,
            )
            return self._empty_response(
                status="no_cnr",
                message="A CNR is required to check court updates.",
                matter=updated_matter or matter,
            )
        if not self.court_data_provider:
            updated_matter = self.matter_repository.mark_checked(
                business_id,
                matter_id,
                sync_status="provider_unavailable",
                successful=False,
            )
            return self._empty_response(
                status="provider_unavailable",
                message="Court data provider is not configured.",
                matter=updated_matter or matter,
                warning=LegalProviderWarning(
                    code="LEGAL_PROVIDER_NOT_CONFIGURED",
                    message="Court data provider is not configured",
                    field="provider",
                    trust_state=LegalProviderTrustState.cannot_determine,
                ),
            )

        baseline_snapshot = self._diff_base_snapshot(
            business_id=business_id,
            matter=matter,
        )
        pending_refresh_snapshot = self._pending_refresh_request_snapshot(
            business_id=business_id,
            matter=matter,
        )
        try:
            if pending_refresh_snapshot:
                result = await self._continue_pending_refresh_case_detail(
                    business_id=business_id,
                    matter_id=matter_id,
                    matter=matter,
                    cnr_number=str(cnr_number),
                    request_id=request_id,
                    pending_snapshot=pending_refresh_snapshot,
                    baseline_snapshot=baseline_snapshot,
                )
            else:
                result = await self._refresh_case_detail(
                    str(cnr_number),
                    request_id=request_id,
                    freshness_baseline=self._refresh_freshness_baseline(
                        matter=matter,
                        baseline_snapshot=baseline_snapshot,
                    ),
                )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_refresh_provider_failed",
                business_id=business_id,
                matter_id=matter_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="case_refresh",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            if exc.code == "LEGAL_PROVIDER_NOT_FOUND":
                return await self._request_missing_case_refresh(
                    business_id=business_id,
                    matter_id=matter_id,
                    matter=matter,
                    cnr_number=str(cnr_number),
                    request_id=request_id,
                    warning=exc,
                )
            updated_matter = self.matter_repository.mark_checked(
                business_id,
                matter_id,
                sync_status="provider_unavailable",
                successful=False,
            )
            return self._empty_response(
                status="provider_unavailable",
                message=exc.message,
                matter=updated_matter or matter,
                warning=LegalProviderWarning(
                    code=exc.code,
                    message=exc.message,
                    field="provider",
                    trust_state=LegalProviderTrustState.cannot_determine,
                ),
            )

        if result.get("court_record_facts") is None:
            if pending_refresh_snapshot:
                return self._record_unproven_refresh_result(
                    business_id=business_id,
                    matter_id=matter_id,
                    matter=matter,
                    snapshot=pending_refresh_snapshot,
                    provider_freshness=result.get("refresh_freshness")
                    if isinstance(result.get("refresh_freshness"), dict)
                    else None,
                    status=str(result.get("status") or "refresh_requested"),
                )
            return await self._store_refresh_request_result(
                business_id=business_id,
                matter_id=matter_id,
                matter=matter,
                cnr_number=str(cnr_number),
                request_id=request_id,
                refresh_result=result,
            )

        freshness = result.get("refresh_freshness")
        if isinstance(freshness, dict) and freshness.get("decision") != "freshness_proven":
            if pending_refresh_snapshot is None:
                return await self._store_refresh_request_result(
                    business_id=business_id,
                    matter_id=matter_id,
                    matter=matter,
                    cnr_number=str(cnr_number),
                    request_id=request_id,
                    refresh_result=result,
                )
            return self._record_unproven_refresh_result(
                business_id=business_id,
                matter_id=matter_id,
                matter=matter,
                snapshot=pending_refresh_snapshot,
                provider_freshness=freshness,
            )
        if isinstance(freshness, dict):
            log_provider_freshness(
                operation="legal_provider_refresh_freshness_proven",
                business_id=business_id,
                matter_id=matter_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="case_refresh",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                provider_freshness=freshness,
            )

        fresh_facts = result["court_record_facts"]
        warnings = result.get("warnings") or []
        orders = result.get("orders") or []
        timeline_events = result.get("timeline_events") or []
        obligation_candidates = self._candidate_obligations_for_orders(orders)
        baseline_normalized_payload = (baseline_snapshot or {}).get("normalized_payload")
        if not isinstance(baseline_normalized_payload, dict):
            baseline_normalized_payload = {}
        normalized_payload = {
            "court_record_facts": self._dump_model(fresh_facts),
            "timeline_events": [self._timeline_doc(event) for event in timeline_events],
            "orders": [self._dump_model(order) for order in orders],
            "obligation_candidates": [
                self._action_doc_from_obligation(candidate) for candidate in obligation_candidates
            ],
            "change_signals": [],
        }

        snapshot_model = result["snapshot"]
        raw_payload = self._snapshot_value(snapshot_model, "raw_payload")
        source_view_builder = EcourtsIndiaSourceViewBuilder()
        fresh_raw_payload_hash = source_view_builder.raw_payload_hash(raw_payload)
        # Problem 3 trust rule: review signals come from raw-source deltas,
        # not fresh normalized fields compared with the stored matter row. If
        # the raw baseline is missing, reset the baseline quietly and do not
        # pretend we know what changed.
        diff_base_snapshot_id = (baseline_snapshot or {}).get("snapshot_id")
        baseline_raw_payload = (baseline_snapshot or {}).get("raw_payload") if baseline_snapshot else None
        baseline_reset = baseline_raw_payload is None
        source_deltas = []
        source_view_version = source_view_builder.view_version
        baseline_source_view_hash = (baseline_snapshot or {}).get("source_view_hash")
        baseline_source_view_version = (baseline_snapshot or {}).get("source_view_version")
        raw_payload_unchanged = (
            baseline_raw_payload is not None
            and bool(fresh_raw_payload_hash)
            and fresh_raw_payload_hash == (baseline_snapshot or {}).get("raw_payload_hash")
            and baseline_source_view_version == source_view_version
            and bool(baseline_source_view_hash)
        )
        if raw_payload_unchanged:
            fresh_source_view_hash = baseline_source_view_hash
        else:
            fresh_source_view = source_view_builder.build(raw_payload)
            fresh_source_view_hash = fresh_source_view["source_view_hash"]
            source_view_version = fresh_source_view["view_version"]
        if baseline_raw_payload is not None and not raw_payload_unchanged:
            baseline_source_view = source_view_builder.build(baseline_raw_payload)
            if baseline_source_view.get("source_view_hash") != fresh_source_view_hash:
                source_deltas = diff_source_views(baseline_source_view, fresh_source_view)
        fresh_snapshot_id = str(uuid4())
        diff_summary = source_diff_summary(
            source_deltas,
            baseline_reset=baseline_reset,
            diff_base_snapshot_id=diff_base_snapshot_id,
            fresh_snapshot_id=fresh_snapshot_id,
        )
        snapshot = self.snapshot_repository.create_snapshot(
            business_id=business_id,
            matter_id=matter_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="case_refresh",
            provider_request_id=self._snapshot_value(snapshot_model, "provider_request_id"),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=raw_payload,
            normalized_payload=normalized_payload,
            provider_transport=result.get("provider_transport") or {},
            quality=result.get("quality") or {},
            source_index=result.get("source_index") or {},
            raw_payload_hash=fresh_raw_payload_hash,
            source_view_version=source_view_version,
            source_view_hash=fresh_source_view_hash,
            source_diff_summary=diff_summary,
            retention_state=self.snapshot_repository.RETENTION_ACTIVE_SOURCE,
            snapshot_id=fresh_snapshot_id,
            warnings=[self._dump_model(warning) for warning in warnings],
        )
        snapshot_id = snapshot["snapshot_id"]

        existing_timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        existing_obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        existing_signals = self.change_signal_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        new_timeline_docs = self._new_timeline_docs(existing_timeline, timeline_events)
        created_timeline = self.timeline_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            events=new_timeline_docs,
        )

        new_obligation_docs = self._new_obligation_docs(existing_obligations, obligation_candidates)
        created_obligations = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            actions=new_obligation_docs,
        )
        fresh_status = self._matter_status_from_import(fresh_facts.case_status)
        lifecycle_matter = {
            **matter,
            "status": fresh_status or matter.get("status"),
            "next_date": self._safe_date(fresh_facts.next_date),
        }
        lifecycle = build_case_lifecycle_signal(
            lifecycle_matter,
            timeline=[*existing_timeline, *created_timeline],
            obligations=[*existing_obligations, *created_obligations],
        )

        change_docs = self._change_signal_docs(
            matter=matter,
            snapshot_id=snapshot_id,
            existing_signals=existing_signals,
            source_deltas=source_deltas,
        )
        created_signals = self.change_signal_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            changes=change_docs,
        )

        provider_state = self._provider_state_update(
            fresh_facts,
            provider_status=fresh_status,
        )
        provider_state = self._protect_lawyer_owned_party_fields(
            matter,
            provider_state,
            baseline_normalized_payload,
        )
        provider_state = self._clear_stale_provider_placeholders(
            matter,
            provider_state,
            fresh_facts,
        )
        reconciled_representation = reconcile_representation_context_after_refresh(
            matter.get("representation_context"),
            fresh_facts,
        )
        if reconciled_representation:
            provider_state["representation_context"] = reconciled_representation
        matter_state_changed = self._matter_state_changed(matter, provider_state)
        material_matter_state_changed = self._material_matter_state_changed(matter, provider_state)
        changed = bool(created_signals)
        summary_relevant_signals = summary_relevant_court_signals(created_signals)
        brief_refresh_eligible = bool(material_matter_state_changed or summary_relevant_signals)
        self._record_refresh_source_ledger(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            source_view_hash=fresh_source_view_hash,
            source_diff_summary=diff_summary,
            summary_relevant_signals=summary_relevant_signals,
            refresh_changed=changed,
            matter_state_changed=matter_state_changed,
            brief_refresh_eligible=brief_refresh_eligible,
        )

        updated_matter = self.matter_repository.mark_checked(
            business_id,
            matter_id,
            sync_status="changes_found" if changed else "no_changes",
            snapshot_id=snapshot_id,
            provider_state=provider_state,
            diff_base_snapshot_id=diff_base_snapshot_id,
            source_diff_count=diff_summary["source_diff_count"],
            material_source_diff_count=diff_summary["material_source_diff_count"],
        )
        if updated_matter:
            updated_matter["case_lifecycle"] = lifecycle.model_dump(mode="json")
        if changed and summary_relevant_signals:
            self.matter_repository.mark_brief_source_delta(
                business_id,
                matter_id,
                pending_count=max(
                    int((updated_matter or matter).get("pending_brief_source_delta_count") or 0),
                    len(summary_relevant_signals),
                ),
                status="refresh_required",
            )
        checked_at = datetime.now(timezone.utc)
        refresh_summary = build_refresh_summary(
            deltas=source_deltas,
            last_checked=matter.get("last_synced_at") if isinstance(matter.get("last_synced_at"), datetime) else None,
            fresh_as_of=checked_at,
            diff_base_snapshot_id=diff_base_snapshot_id,
            fresh_snapshot_id=snapshot_id,
            baseline_reset=baseline_reset,
        )
        self.snapshot_repository.compact_active_matter_snapshots(
            business_id=business_id,
            matter_id=matter_id,
            # Keep the fresh baseline and the previous diff base as the only
            # full raw payloads needed for the next refresh story. Older court
            # snapshots keep hashes/summaries/signals, not bulky raw blobs.
            keep_snapshot_ids={snapshot_id, str(diff_base_snapshot_id or "")},
            keep_latest_full=2,
        )
        log_provider_snapshot(
            operation="legal_refresh_snapshot_stored",
            business_id=business_id,
            matter_id=matter_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="case_refresh",
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "timeline_event_count": len(timeline_events),
                "order_count": len(orders),
                "obligation_candidate_count": len(obligation_candidates),
                "created_timeline_count": len(created_timeline),
                "created_obligation_count": len(created_obligations),
                "created_change_signal_count": len(created_signals),
                "source_diff_count": diff_summary["source_diff_count"],
                "material_source_diff_count": diff_summary["material_source_diff_count"],
                "changed": changed,
            },
        )

        return LegalMatterCheckUpdatesResponse(
            status="changes_found" if changed else "no_changes",
            message=refresh_summary.headline,
            checked_at=checked_at,
            matter=updated_matter or matter,
            snapshot_id=snapshot_id,
            created_timeline_count=len(created_timeline),
            created_obligation_count=len(created_obligations),
            created_change_signal_count=len(created_signals),
            changed=changed,
            source_diff_count=diff_summary["source_diff_count"],
            material_source_diff_count=diff_summary["material_source_diff_count"],
            quiet_source_diff_count=diff_summary["quiet_source_diff_count"],
            noise_filtered_count=diff_summary["noise_filtered_count"],
            diff_base_snapshot_id=diff_base_snapshot_id,
            refresh_summary=refresh_summary,
            warnings=warnings,
        )

    def _record_refresh_source_ledger(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        source_view_hash: str | None,
        source_diff_summary: dict[str, Any],
        summary_relevant_signals: list[dict[str, Any]],
        refresh_changed: bool,
        matter_state_changed: bool,
        brief_refresh_eligible: bool,
    ) -> None:
        if not getattr(self, "matter_source_ledger_repository", None):
            return
        source_delta = {
            "court_snapshot_changes": [
                {
                    "snapshot_id": snapshot_id,
                    "change_signals": summary_relevant_signals,
                }
            ]
        }
        metadata = {
            "refresh_reason": "court_refresh",
            "provider": LegalProviderSource.ecourts_india.value,
            "summary_relevant_signals": summary_relevant_signals,
            "summary_relevant_signal_count": len(summary_relevant_signals),
            "highest_signal_severity": highest_signal_severity(source_delta),
            "refresh_changed": bool(refresh_changed),
            "matter_state_changed": bool(matter_state_changed),
            "brief_refresh_eligible": bool(brief_refresh_eligible),
            **source_diff_summary,
        }
        signal_keys = sorted(
            {
                str(signal.get("resolution_key") or signal.get("change_id"))
                for signal in summary_relevant_signals
                if signal.get("resolution_key") or signal.get("change_id")
            }
        )
        source_hash = (
            source_view_hash
            if not signal_keys
            else stable_hash(
                {
                    "source_view_hash": source_view_hash,
                    "summary_relevant_signal_keys": signal_keys,
                }
            )
        )
        self.matter_source_ledger_repository.upsert_entry(
            business_id=business_id,
            matter_id=matter_id,
            source_type="court_snapshot",
            source_id=snapshot_id,
            source_hash=source_hash,
            change_relevant_hash=source_hash,
            fingerprint_version=LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
            title="Court refresh snapshot",
            metadata=metadata,
        )
        if hasattr(self.matter_source_ledger_repository, "mark_missing_sources_deleted"):
            self.matter_source_ledger_repository.mark_missing_sources_deleted(
                business_id=business_id,
                matter_id=matter_id,
                source_type="court_snapshot",
                active_source_ids=[snapshot_id],
            )

    def _diff_base_snapshot(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
    ) -> dict[str, Any] | None:
        for snapshot_key in ("last_diffed_court_snapshot_id", "last_refresh_snapshot_id", "import_snapshot_id"):
            snapshot_id = matter.get(snapshot_key)
            if not snapshot_id:
                continue
            snapshot = self.snapshot_repository.find_by_id(
                business_id,
                str(snapshot_id),
                include_expired=True,
            )
            if snapshot:
                return snapshot
        return None

    def _pending_refresh_request_snapshot(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
    ) -> dict[str, Any] | None:
        snapshot_id = matter.get("last_refresh_snapshot_id")
        if not snapshot_id:
            return None
        snapshot = self.snapshot_repository.find_by_id(
            business_id,
            str(snapshot_id),
            include_expired=True,
        )
        if not snapshot or snapshot.get("request_kind") != "case_refresh_request":
            return None
        if self._refresh_snapshot_elapsed_seconds(snapshot) >= LEGAL_REFRESH_MAX_WAIT_SECONDS:
            return None
        return snapshot

    async def _continue_pending_refresh_case_detail(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any],
        cnr_number: str,
        request_id: str,
        pending_snapshot: dict[str, Any],
        baseline_snapshot: dict[str, Any] | None,
    ) -> dict[str, Any]:
        fetch_after_refresh = getattr(
            self.court_data_provider,
            "fetch_case_detail_after_refresh",
            None,
        )
        if not callable(fetch_after_refresh):
            return await self._refresh_case_detail(
                cnr_number,
                request_id=request_id,
                freshness_baseline=self._refresh_freshness_baseline(
                    matter=matter,
                    baseline_snapshot=baseline_snapshot,
                    pending_snapshot=pending_snapshot,
                ),
            )
        try:
            return await fetch_after_refresh(
                cnr_number,
                request_id=request_id,
                include_raw=True,
                freshness_baseline=self._refresh_freshness_baseline(
                    matter=matter,
                    baseline_snapshot=baseline_snapshot,
                    pending_snapshot=pending_snapshot,
                ),
            )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_refresh_pending_detail_failed",
                business_id=business_id,
                matter_id=matter_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="case_refresh_check",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            if exc.code == "LEGAL_PROVIDER_NOT_FOUND":
                status = (
                    "refresh_timeout"
                    if self._refresh_snapshot_elapsed_seconds(pending_snapshot) >= LEGAL_REFRESH_MAX_WAIT_SECONDS
                    else "refresh_requested"
                )
                return {
                    "court_record_facts": None,
                    "status": status,
                    "warnings": [
                        LegalProviderWarning(
                            code=exc.code,
                            message=exc.message,
                            field="provider",
                            trust_state=LegalProviderTrustState.cannot_determine,
                        )
                    ],
                }
            if exc.code in {
                "LEGAL_PROVIDER_RATE_LIMITED",
                "LEGAL_PROVIDER_TIMEOUT",
                "LEGAL_PROVIDER_UNAVAILABLE",
            }:
                status = (
                    "refresh_timeout"
                    if self._refresh_snapshot_elapsed_seconds(pending_snapshot) >= LEGAL_REFRESH_MAX_WAIT_SECONDS
                    else "refresh_requested"
                )
                return {
                    "court_record_facts": None,
                    "status": status,
                    "warnings": [
                        LegalProviderWarning(
                            code=exc.code,
                            message=exc.message,
                            field="provider",
                            trust_state=LegalProviderTrustState.cannot_determine,
                        )
                    ],
                }
            raise

    async def _refresh_case_detail(
        self,
        cnr_number: str,
        *,
        request_id: str,
        freshness_baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        refresh_case_detail = getattr(
            self.court_data_provider,
            "refresh_case_detail",
            None,
        )
        if callable(refresh_case_detail):
            return await refresh_case_detail(
                cnr_number,
                request_id=request_id,
                include_raw=True,
                freshness_baseline=freshness_baseline,
            )
        return await self.court_data_provider.refresh_case(
            cnr_number,
            request_id=request_id,
            include_raw=True,
        )

    async def _request_missing_case_refresh(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any],
        cnr_number: str,
        request_id: str,
        warning: LegalProviderError,
    ) -> LegalMatterCheckUpdatesResponse:
        refresh_result = await self.court_data_provider.request_case_refresh(
            cnr_number,
            request_id=f"{request_id}-missing-refresh",
            include_raw=True,
            freshness_baseline=self._refresh_freshness_baseline(
                matter=matter,
                baseline_snapshot=None,
            ),
        )
        return await self._store_refresh_request_result(
            business_id=business_id,
            matter_id=matter_id,
            matter=matter,
            cnr_number=cnr_number,
            request_id=f"{request_id}-missing-refresh",
            refresh_result=refresh_result,
            warning=warning,
        )

    def _record_unproven_refresh_result(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any],
        snapshot: dict[str, Any] | None,
        provider_freshness: dict[str, Any] | None = None,
        status: str | None = None,
    ) -> LegalMatterCheckUpdatesResponse:
        snapshot_id = str(snapshot.get("snapshot_id")) if snapshot and snapshot.get("snapshot_id") else None
        if snapshot_id and provider_freshness:
            provider_transport = snapshot.get("provider_transport") or {}
            existing = (
                provider_transport.get("provider_freshness")
                if isinstance(provider_transport, dict)
                else {}
            )
            merged = merge_provider_freshness(
                existing if isinstance(existing, dict) else {},
                provider_freshness,
            )
            self.snapshot_repository.update_provider_freshness(
                business_id,
                snapshot_id,
                merged,
            )
            log_provider_freshness(
                operation=(
                    "legal_provider_refresh_timeout"
                    if merged.get("decision") == "refresh_timeout"
                    else "legal_provider_refresh_still_pending"
                ),
                business_id=business_id,
                matter_id=matter_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="case_refresh_check",
                snapshot_id=snapshot_id,
                provider_freshness=merged,
            )
        decision = provider_freshness.get("decision") if isinstance(provider_freshness, dict) else None
        sync_status = (
            "refresh_timeout"
            if decision == "refresh_timeout" or status == "refresh_timeout"
            else "refresh_requested"
        )
        updated_matter = self.matter_repository.mark_checked(
            business_id,
            matter_id,
            sync_status=sync_status,
            snapshot_id=snapshot_id,
            successful=False,
        )
        message = (
            "Court record is still updating. The saved court record is still shown."
            if sync_status == "refresh_requested"
            else "Court record is still updating. Try again later."
        )
        return self._empty_response(
            status=sync_status,
            message=message,
            matter=updated_matter or matter,
            snapshot_id=snapshot_id,
        )

    def _refresh_freshness_baseline(
        self,
        *,
        matter: dict[str, Any],
        baseline_snapshot: dict[str, Any] | None,
        pending_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        provider_freshness = self._snapshot_provider_freshness(pending_snapshot)
        baseline: dict[str, Any] = {
            "baseline_provider_data_modified_at": (
                provider_freshness.get("baseline_provider_data_modified_at")
                or matter.get("provider_data_modified_at")
                or self._snapshot_provider_modified_at(baseline_snapshot)
                or provider_freshness.get("latest_observed_provider_data_modified_at")
            ),
            "baseline_raw_payload_hash": (
                provider_freshness.get("baseline_raw_payload_hash")
                or (baseline_snapshot or {}).get("raw_payload_hash")
                or provider_freshness.get("observed_raw_payload_hash")
            ),
            "baseline_source_view_hash": (
                provider_freshness.get("baseline_source_view_hash")
                or (baseline_snapshot or {}).get("source_view_hash")
                or provider_freshness.get("observed_source_view_hash")
            ),
            "max_wait_seconds": LEGAL_REFRESH_MAX_WAIT_SECONDS,
        }
        refresh_requested_at = (
            provider_freshness.get("refresh_requested_at")
            or (pending_snapshot or {}).get("created_at")
        )
        if refresh_requested_at:
            baseline["refresh_requested_at"] = refresh_requested_at
        return baseline

    @staticmethod
    def _snapshot_provider_freshness(snapshot: dict[str, Any] | None) -> dict[str, Any]:
        provider_transport = (snapshot or {}).get("provider_transport")
        provider_freshness = (
            provider_transport.get("provider_freshness")
            if isinstance(provider_transport, dict)
            else None
        )
        return provider_freshness if isinstance(provider_freshness, dict) else {}

    def _snapshot_provider_modified_at(self, snapshot: dict[str, Any] | None) -> datetime | None:
        if not snapshot:
            return None
        normalized = snapshot.get("normalized_payload") if isinstance(snapshot.get("normalized_payload"), dict) else {}
        facts = normalized.get("court_record_facts") if isinstance(normalized, dict) else {}
        if isinstance(facts, dict):
            modified_at = self._datetime_value(facts.get("provider_data_modified_at"))
            if modified_at:
                return modified_at
        raw_payload = snapshot.get("raw_payload")
        data = (
            raw_payload.get("data")
            if isinstance(raw_payload, dict) and isinstance(raw_payload.get("data"), dict)
            else raw_payload
        )
        entity_info = data.get("entityInfo") if isinstance(data, dict) else None
        if isinstance(entity_info, dict):
            return self._datetime_value(entity_info.get("dateModified") or entity_info.get("date_modified"))
        return None

    @staticmethod
    def _datetime_value(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        if value in (None, ""):
            return None
        text = str(value).replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _refresh_snapshot_elapsed_seconds(snapshot: dict[str, Any]) -> int:
        created_at = snapshot.get("created_at")
        if not isinstance(created_at, datetime):
            return LEGAL_REFRESH_MAX_WAIT_SECONDS
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - created_at).total_seconds()))

    async def _store_refresh_request_result(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any],
        cnr_number: str,
        request_id: str,
        refresh_result: dict[str, Any],
        warning: LegalProviderError | None = None,
    ) -> LegalMatterCheckUpdatesResponse:
        snapshot_model = refresh_result.get("snapshot")
        status = str(refresh_result.get("status") or "refresh_requested")
        retry_after_seconds = refresh_result.get("retry_after_seconds") or 10
        normalized_payload = {
            "status": status,
            "cnr_number": cnr_number.strip().upper(),
            "retry_after_seconds": retry_after_seconds,
        }
        provider_transport = refresh_result.get("provider_transport")
        refresh_warnings = [self._dump_model(item) for item in refresh_result.get("warnings") or []]
        if warning:
            refresh_warnings.append(
                {
                    "code": warning.code,
                    "message": warning.message,
                    "field": "provider",
                    "trust_state": LegalProviderTrustState.cannot_determine.value,
                }
            )
        request_kind = "case_refresh_not_found" if status == "not_found_after_refresh" else "case_refresh_request"
        raw_payload = self._snapshot_value(snapshot_model, "raw_payload")
        source_view_builder = EcourtsIndiaSourceViewBuilder()
        source_view = source_view_builder.build(raw_payload)
        snapshot = self.snapshot_repository.create_snapshot(
            business_id=business_id,
            matter_id=matter_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind=request_kind,
            provider_request_id=self._snapshot_value(snapshot_model, "provider_request_id"),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=raw_payload,
            normalized_payload=normalized_payload,
            provider_transport=provider_transport if isinstance(provider_transport, dict) else {},
            raw_payload_hash=source_view_builder.raw_payload_hash(raw_payload),
            source_view_version=source_view["view_version"],
            source_view_hash=source_view["source_view_hash"],
            retention_state=self.snapshot_repository.RETENTION_ACTIVE_SOURCE,
            warnings=refresh_warnings,
            status=status,
        )
        log_provider_snapshot(
            operation="legal_refresh_request_snapshot_stored",
            business_id=business_id,
            matter_id=matter_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind=request_kind,
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "refresh_requested": True,
                "retry_after_seconds": retry_after_seconds,
            },
        )
        log_provider_freshness(
            operation=(
                "legal_provider_refresh_timeout"
                if status == "refresh_timeout"
                else "legal_provider_refresh_requested"
            ),
            business_id=business_id,
            matter_id=matter_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind=request_kind,
            request_id=request_id,
            snapshot_id=snapshot["snapshot_id"],
            cnr_hash=stable_log_id(cnr_number),
            provider_freshness=(provider_transport or {}).get("provider_freshness")
            if isinstance(provider_transport, dict)
            else {},
        )
        updated_matter = self.matter_repository.mark_checked(
            business_id,
            matter_id,
            sync_status=status,
            snapshot_id=snapshot["snapshot_id"],
            successful=False,
        )
        if status == "not_found_after_refresh":
            message = "Court record is still updating. The saved court record is still shown."
        elif status == "refresh_timeout":
            message = "Court record is still updating. Try again later."
        else:
            message = "Court record is still updating. The saved court record is still shown."
        response_warning: LegalProviderWarning | None
        if warning:
            response_warning = LegalProviderWarning(
                code=warning.code,
                message=warning.message,
                field="provider",
                trust_state=LegalProviderTrustState.cannot_determine,
            )
        else:
            first_warning = (refresh_result.get("warnings") or [None])[0]
            response_warning = (
                first_warning
                if isinstance(first_warning, LegalProviderWarning)
                else (LegalProviderWarning.model_validate(first_warning) if isinstance(first_warning, dict) else None)
            )
        return self._empty_response(
            status=status,
            message=message,
            matter=updated_matter or matter,
            snapshot_id=snapshot["snapshot_id"],
            warning=response_warning,
        )

    def _empty_response(
        self,
        *,
        status: str,
        message: str,
        matter: dict[str, Any],
        snapshot_id: str | None = None,
        warning: LegalProviderWarning | None = None,
    ) -> LegalMatterCheckUpdatesResponse:
        checked_at = matter.get("last_synced_at")
        if not isinstance(checked_at, datetime):
            checked_at = datetime.now(timezone.utc)
        return LegalMatterCheckUpdatesResponse(
            status=status,
            message=message,
            checked_at=checked_at,
            matter=matter,
            snapshot_id=snapshot_id,
            changed=False,
            warnings=[warning] if warning else [],
        )
