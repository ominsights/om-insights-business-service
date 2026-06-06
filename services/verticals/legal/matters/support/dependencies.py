"""Business logic for legal matters."""
# ruff: noqa: F401

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from time import perf_counter
from typing import Any
from uuid import uuid4

from shared_layer.logging import StructuredLogger

from models.billing_entitlements.enums import PlanCode
from models.verticals.legal import (
    AIReadinessAugmentationResult,
    AIReadinessSectionCandidate,
    AugmentLegalReadinessRequest,
    ConfirmLegalMatterImportRequest,
    CourtType,
    CreateLegalMatterRequest,
    ImportLegalMatterPreviewRequest,
    LegalChangeSignalDraft,
    LegalConfidenceLabel,
    LegalCourtOrderDraft,
    LegalCourtRecordFacts,
    LegalDashboardCoverageGaps,
    LegalDashboardMatterSummary,
    LegalDashboardObligationSummary,
    LegalDashboardSummaryResponse,
    LegalHearingOutcomeResponse,
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalMatterImportCandidate,
    LegalMatterImportConfirmResponse,
    LegalMatterImportPreviewResponse,
    LegalMatterImportRefreshResponse,
    LegalMatterSourceSnapshotResponse,
    LegalObligationCandidateDraft,
    LegalObligationRelevance,
    LegalObligationReviewRunResponse,
    LegalObligationReviewStatus,
    LegalProofStatus,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalReadinessPacketFeedbackRequest,
    LegalSourceCoverage,
    LegalTimelineEventDraft,
    LinkLegalMatterDocumentsRequest,
    LinkLegalObligationProofDocumentsRequest,
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
    RequestLegalObligationReviewRunRequest,
    ReviewLegalChangeSignalRequest,
    ReviewLegalObligationRequest,
    UpdateLegalMatterRequest,
    normalize_court_status,
)
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtSnapshotRepository,
    LegalMatterRepository,
    LegalReadinessPacketRepository,
    LegalTimelineRepository,
)
from services.common.plan_tiers import ce_tier_for_plan
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.matters.ai_extraction.validator import (
    LegalAIExtractionValidator,
    ValidationOutcome,
)
from services.verticals.legal.matters.representation import (
    build_import_party_selection_options,
    build_representation_context,
    reconcile_representation_context_after_refresh,
)
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.policies.change_signal_policy import (
    reviewable_change_signals_for_matter,
)
from services.verticals.legal.policies.matter_detail_display import (
    build_matter_detail_primary_action,
    build_matter_detail_summary_line,
)
from services.verticals.legal.policies.matter_status_policy import (
    counts_against_active_matter_limit,
)
from services.verticals.legal.ports import LegalDocumentMetadataPort, LegalProjectMetadataPort
from services.verticals.legal.ports.outbound import LegalCourtDataProvider
from services.verticals.legal.providers.ecourts_india.source_view import EcourtsIndiaSourceViewBuilder
from services.verticals.legal.providers.observability import (
    log_provider_failure,
    log_provider_freshness,
    log_provider_snapshot,
    stable_log_id,
)
from services.verticals.legal.readiness_service import LegalReadinessService
from services.verticals.legal.sync_service import LegalMatterSyncService

SNAPSHOT_SECRET_KEY_PARTS = (
    "token",
    "authorization",
    "api_key",
    "apikey",
    "password",
    "secret",
    "credential",
)

LEGAL_AI_TOKEN_BUDGETS: dict[str, dict[str, int]] = {
    # Matter summaries return a complete brief, including delta-aware refreshes.
    # Keep this high enough for legal quality; spend is controlled by explicit
    # user-triggered refreshes, not by starving the output budget.
    "free": {"readiness_augmentation": 4000, "obligation_extraction": 2000, "matter_ai_summary": 24000},
    "starter": {"readiness_augmentation": 8000, "obligation_extraction": 4000, "matter_ai_summary": 28000},
    "professional": {"readiness_augmentation": 16000, "obligation_extraction": 8000, "matter_ai_summary": 36000},
    "chambers": {"readiness_augmentation": 32000, "obligation_extraction": 16000, "matter_ai_summary": 48000},
    "enterprise": {"readiness_augmentation": -1, "obligation_extraction": -1, "matter_ai_summary": -1},
}

CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS = 10
CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS = 600
CNR_IMPORT_STABLE_OBSERVATION_SECONDS = 30

logger = StructuredLogger.get_logger("business-service")

# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
