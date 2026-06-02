"""Manual court-data refresh and diffing for legal matters."""
# ruff: noqa: F401

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from models.verticals.legal import (
    LegalChangeSignalDraft,
    LegalCourtOrderDraft,
    LegalCourtRecordFacts,
    LegalMatterCheckUpdatesResponse,
    LegalObligationCandidateDraft,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalTimelineEventDraft,
    normalize_court_status,
)
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtSnapshotRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.matters.representation import reconcile_representation_context_after_refresh
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.ports.outbound import LegalCourtDataProvider
from services.verticals.legal.providers.ecourts_india.source_view import EcourtsIndiaSourceViewBuilder
from services.verticals.legal.providers.observability import (
    log_provider_failure,
    log_provider_freshness,
    log_provider_snapshot,
    stable_log_id,
)
from services.verticals.legal.sync.refresh_summary import build_refresh_summary
from services.verticals.legal.sync.source_diff import (
    change_signal_drafts_from_source_deltas,
    diff_source_views,
    source_diff_summary,
)

# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
