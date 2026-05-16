"""Legal matter change signals workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterChangeSignalsMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def list_change_signals(
        self, business_id: str, matter_id: str
    ) -> list[dict[str, Any]]:
        matter = self._get_matter_or_raise(business_id, matter_id)
        return reviewable_change_signals_for_matter(
            matter,
            self.change_signal_repository.list_by_matter(
                business_id=business_id, matter_id=matter_id
            ),
        )

    def review_change_signal(
        self,
        business_id: str,
        matter_id: str,
        change_id: str,
        payload: ReviewLegalChangeSignalRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        signal = self.change_signal_repository.review_signal(
            business_id=business_id,
            matter_id=matter_id,
            change_id=change_id,
            reviewed=payload.reviewed,
            reviewed_by=reviewed_by,
            review_note=payload.review_note,
        )
        if not signal:
            raise LegalProviderError(
                code="LEGAL_CHANGE_SIGNAL_NOT_FOUND",
                message="Legal change signal was not found",
                provider="legal",
                status_code=404,
            )
        return signal

    def _with_change_signal_counts(
        self,
        business_id: str,
        matters: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        counts = self.change_signal_repository.unreviewed_counts_by_matter(
            business_id=business_id,
            matter_ids=[matter["matter_id"] for matter in matters],
        )
        enriched = []
        for matter in matters:
            change_summary = counts.get(matter["matter_id"], {})
            if change_summary.get("unreviewed_change_signal_count"):
                reviewable_signals = reviewable_change_signals_for_matter(
                    matter,
                    self.change_signal_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=matter["matter_id"],
                    ),
                )
                unreviewed_signals = [
                    signal
                    for signal in reviewable_signals
                    if signal.get("is_new_since_last_review") is True
                ]
                change_summary = {
                    "unreviewed_change_signal_count": len(unreviewed_signals),
                    "latest_change_signal_at": max(
                        (
                            signal.get("detected_at")
                            for signal in unreviewed_signals
                            if signal.get("detected_at")
                        ),
                        default=None,
                    ),
                }
            enriched.append(
                {
                    **matter,
                    "unreviewed_change_signal_count": change_summary.get(
                        "unreviewed_change_signal_count", 0
                    ),
                    "latest_change_signal_at": change_summary.get(
                        "latest_change_signal_at"
                    ),
                }
            )
        return sorted(
            enriched,
            key=lambda matter: (
                0 if matter.get("unreviewed_change_signal_count", 0) else 1,
                matter.get("next_date") or "9999-12-31",
            ),
        )

    def _with_case_lifecycle_signals(
        self,
        business_id: str,
        matters: list[dict[str, Any]],
        *,
        include_matter_graph: bool,
    ) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for matter in matters:
            timeline: list[dict[str, Any]] = []
            obligations: list[dict[str, Any]] = []
            if include_matter_graph:
                matter_id = matter.get("matter_id")
                if matter_id:
                    timeline = self.timeline_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=str(matter_id),
                    )
                    obligations = self.action_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=str(matter_id),
                    )
            lifecycle = build_case_lifecycle_signal(
                matter,
                timeline=timeline,
                obligations=obligations,
            )
            enriched.append(
                {
                    **matter,
                    "case_lifecycle": lifecycle.model_dump(mode="json"),
                }
            )
        return enriched
