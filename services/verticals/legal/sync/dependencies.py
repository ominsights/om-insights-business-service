"""Manual court-data refresh and diffing for legal matters."""
# ruff: noqa: F401

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from adapters.verticals.legal.contracts import LegalCourtDataProvider
from adapters.verticals.legal.exceptions import LegalProviderError
from models.verticals.legal import (
    LegalChangeSignalDraft,
    LegalCourtOrderDraft,
    LegalMatterCheckUpdatesResponse,
    LegalMatterImportDraft,
    LegalObligationCandidateDraft,
    LegalOrderPdfStatus,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalTimelineEventDraft,
    normalize_court_status,
)
from repositories.verticals.legal.repositories import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.policies.court_practitioner_signals import (
    status_text_as_proceeding_stage,
)
from services.verticals.legal.providers.observability import (
    log_provider_failure,
    log_provider_snapshot,
    stable_log_id,
)

# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
