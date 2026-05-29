"""Initial Legal intelligence retry helpers.

The first brief is allowed to be generated from import confirmation. If that
initial CE run fails, later lawyer-triggered refresh actions need a clean path
to retry from the same source-backed court snapshot.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryInitialRetryMixin(LegalMatterAISummaryHostContract):
    """Retry a failed initial brief from the import or latest refresh snapshot."""

    def _request_initial_summary_retry(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        generated_by: str | None,
    ) -> dict[str, Any]:
        matter_id = matter["matter_id"]
        latest_run = self.matter_ai_summary_repository.find_latest(
            business_id=business_id,
            matter_id=matter_id,
            include_stale=False,
        )
        snapshot_id = self._initial_summary_retry_snapshot_id(matter=matter, latest_run=latest_run)
        snapshot = (
            self.snapshot_repository.find_by_id(business_id, snapshot_id, include_expired=True) if snapshot_id else None
        )
        normalized_payload = self._normalized_payload_from_snapshot(snapshot or {})
        if not snapshot_id or not normalized_payload:
            raise ValueError("No source-backed court snapshot is available to retry matter intelligence")
        if latest_run and latest_run.get("status") not in {"failed", "pending"}:
            raise ValueError("No completed Legal matter intelligence brief exists to refresh")

        summary = self.request_matter_ai_summary_generation(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            normalized_payload=normalized_payload,
            generated_by=generated_by,
            generation_mode="initial",
            refresh_reason="manual_initial_retry",
        )
        if summary:
            summary = (
                self.matter_ai_summary_repository.find_by_id(
                    business_id=business_id,
                    summary_id=summary["summary_id"],
                )
                or summary
            )
        refresh_status = "pending"
        if summary and summary.get("queued_at"):
            refresh_status = "queued"
        elif summary:
            refresh_status = str(summary.get("status") or "pending")
        return self._empty_refresh_status(
            refresh_status=refresh_status,
            summary_id=(summary or latest_run or {}).get("summary_id"),
            can_refresh=bool(summary and refresh_status == "failed"),
            refresh_mode="initial_retry_required",
            generation_mode="initial",
            research_policy="bounded_research",
            source_delta_count=1,
            source_change_types=["court_snapshot"],
        )

    def _can_retry_initial_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        latest_run: dict[str, Any] | None,
    ) -> bool:
        if not latest_run or latest_run.get("status") != "failed":
            return False
        snapshot_id = self._initial_summary_retry_snapshot_id(matter=matter, latest_run=latest_run)
        if not snapshot_id:
            return False
        snapshot = self.snapshot_repository.find_by_id(business_id, snapshot_id, include_expired=True)
        return bool(self._normalized_payload_from_snapshot(snapshot or {}))

    def _initial_summary_retry_snapshot_id(
        self,
        *,
        matter: dict[str, Any],
        latest_run: dict[str, Any] | None,
    ) -> str | None:
        if latest_run and latest_run.get("source_snapshot_id"):
            return str(latest_run["source_snapshot_id"])
        return matter.get("last_refresh_snapshot_id") or matter.get("import_snapshot_id")
