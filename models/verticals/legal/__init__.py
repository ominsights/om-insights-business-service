"""Stable public model namespace for the Legal vertical.

Callers should keep importing from ``models.verticals.legal``. The concrete
modules are split by workflow so future agents can edit matter, import,
timeline, obligation, readiness, or authority contracts without scanning a
single monster schema file.

Mental model:
- `matter`: lawyer-owned matter profile, documents, and check-update response.
- `matter_summary`: AI-generated matter summary records owned by Legal.
- `imports`: court-provider preview/confirm/refresh drafts and snapshots.
- `timeline`: hearing events and timeline document links.
- `obligations`: AI-suggested action items, review, restore, and proof links.
- `change_signals`: provider-detected changes that need lawyer review.
- `readiness`: matter-readiness packet, source limits, AI augmentation, feedback.
- `authority`: legal research/citation result contracts.
- `dashboard`: Legal summary cards for the owner dashboard.
- `enums`, `common`, `providers`, `validators`: shared Legal vocabulary only.

This file is intentionally a re-export surface. External callers should not need
to know the internal model file path; editors should still change the focused
workflow module that owns the contract.
"""

from models.verticals.legal.authority import (
    LegalAuthorityDocument,
    LegalAuthorityFragment,
    LegalAuthoritySearchResult,
    LegalCitationCandidate,
)
from models.verticals.legal.change_signals import (
    LegalChangeSignalResponse,
    ReviewLegalChangeSignalRequest,
)
from models.verticals.legal.common import (
    AIExtractionRun,
    LegalCaseLifecycleSignal,
    LegalSourceCoverage,
)
from models.verticals.legal.dashboard import (
    LegalDashboardCoverageGaps,
    LegalDashboardMatterSummary,
    LegalDashboardObligationSummary,
    LegalDashboardSummaryResponse,
)
from models.verticals.legal.enums import (
    CourtType,
    LegalCaseLifecycleConfidence,
    LegalCaseLifecycleDeadlineStatus,
    LegalCaseLifecycleState,
    LegalCaseLifecycleUrgency,
    LegalConfidenceLabel,
    LegalDispositionKind,
    LegalObligationLifecycleStatus,
    LegalObligationRelevance,
    LegalObligationReviewDecision,
    LegalObligationReviewStatus,
    LegalOrderPdfStatus,
    LegalProofStatus,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalReadinessStatus,
    LegalSourceType,
    LegalTimelineImportance,
    MatterStatus,
    MatterType,
    ReviewState,
    is_disposed_court_status,
    normalize_cnr_number,
    normalize_court_status,
)
from models.verticals.legal.imports import (
    ConfirmLegalMatterImportRequest,
    ImportLegalMatterPreviewRequest,
    LegalChangeSignalDraft,
    LegalCourtImportSnapshot,
    LegalCourtOrderDraft,
    LegalMatterImportConfirmResponse,
    LegalMatterImportDraft,
    LegalMatterImportPreviewResponse,
    LegalMatterImportRefreshResponse,
    LegalMatterSourceSnapshotResponse,
    LegalObligationCandidateDraft,
    LegalTimelineEventDraft,
)
from models.verticals.legal.intelligence import (
    LegalCourtPayloadClassification,
    LegalIntelligenceObservation,
    LegalIntelligenceRule,
    LegalIntelligenceRuleStatus,
    LegalIntelligenceRuleType,
    LegalIntelligenceValidationMode,
    LegalIntelligenceWorkflow,
    LegalSourceCoverageSnapshot,
    LegalSpecificityValidationResult,
    LegalSpecificityViolation,
)
from models.verticals.legal.matter import (
    ClientRole,
    CreateLegalMatterRequest,
    LegalMatterBase,
    LegalMatterCheckUpdatesResponse,
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalMatterResponse,
    LinkLegalMatterDocumentsRequest,
    UpdateLegalMatterRequest,
)
from models.verticals.legal.matter_source import (
    MatterSourceLedgerEntry,
    MatterSourcePacket,
    MatterSourceRef,
    MatterSourceType,
)
from models.verticals.legal.matter_summary import (
    LegalMatterAISummaryGenerationMode,
    LegalMatterAISummaryRecord,
    LegalMatterAISummaryRefreshReason,
    LegalMatterAISummaryStatus,
    LegalMatterIntelligenceAuthority,
    LegalMatterIntelligenceBrief,
    LegalMatterIntelligenceItem,
    LegalMatterIntelligenceResponse,
    LegalMatterIntelligenceRunStatus,
    LegalMatterIntelligenceSource,
    LegalMatterIntelligenceStatus,
)
from models.verticals.legal.matter_summary_enrichment import (
    MatterAISummaryPatch,
    MatterAISummaryPatchOperation,
    MatterAISummaryRefreshStatus,
    SummaryPatchOperation,
    SummaryPatchSection,
)
from models.verticals.legal.obligations import (
    ExtractLegalObligationsRequest,
    LegalActionLedgerItemResponse,
    LegalObligationExtractionRunResponse,
    LinkLegalObligationProofDocumentsRequest,
    ReviewLegalObligationRequest,
)
from models.verticals.legal.providers import LegalProviderWarning
from models.verticals.legal.readiness import (
    READINESS_CHANGE_SIGNAL_LIMIT,
    READINESS_HEARING_NOTE_LIMIT,
    READINESS_LINKED_DOCUMENT_LIMIT,
    READINESS_MISSING_INPUT_LIMIT,
    READINESS_TIMELINE_HIGHLIGHT_LIMIT,
    READINESS_VERIFIED_OBLIGATION_LIMIT,
    AIReadinessAugmentationResult,
    AIReadinessSectionCandidate,
    AIReadinessSectionKey,
    AugmentLegalReadinessRequest,
    LegalReadinessPacketFeedbackRequest,
    LegalReadinessPacketResponse,
    LegalReadinessSection,
    MatterReadinessContext,
)
from models.verticals.legal.timeline import (
    LegalHearingOutcomeResponse,
    LegalTimelineEventResponse,
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
)

__all__ = [
    "MatterType",
    "MatterStatus",
    "CourtType",
    "LegalProviderSource",
    "LegalProviderTrustState",
    "LegalObligationReviewDecision",
    "LegalSourceType",
    "LegalReadinessStatus",
    "LegalOrderPdfStatus",
    "LegalObligationReviewStatus",
    "LegalObligationLifecycleStatus",
    "LegalProofStatus",
    "LegalObligationRelevance",
    "LegalConfidenceLabel",
    "LegalTimelineImportance",
    "ReviewState",
    "LegalCaseLifecycleState",
    "LegalDispositionKind",
    "LegalCaseLifecycleUrgency",
    "LegalCaseLifecycleConfidence",
    "LegalCaseLifecycleDeadlineStatus",
    "is_disposed_court_status",
    "normalize_court_status",
    "normalize_cnr_number",
    "LegalCaseLifecycleSignal",
    "AIExtractionRun",
    "LegalSourceCoverage",
    "LegalProviderWarning",
    "LegalMatterDocumentRole",
    "ClientRole",
    "LegalMatterBase",
    "CreateLegalMatterRequest",
    "UpdateLegalMatterRequest",
    "LegalMatterDocumentLink",
    "LegalMatterResponse",
    "LinkLegalMatterDocumentsRequest",
    "LegalMatterCheckUpdatesResponse",
    "LegalMatterAISummaryRecord",
    "LegalMatterAISummaryStatus",
    "LegalMatterAISummaryGenerationMode",
    "LegalMatterAISummaryRefreshReason",
    "LegalMatterIntelligenceRunStatus",
    "LegalMatterIntelligenceItem",
    "LegalMatterIntelligenceSource",
    "LegalMatterIntelligenceAuthority",
    "LegalMatterIntelligenceBrief",
    "LegalMatterIntelligenceStatus",
    "LegalMatterIntelligenceResponse",
    "MatterSourceLedgerEntry",
    "MatterSourcePacket",
    "MatterSourceRef",
    "MatterSourceType",
    "MatterAISummaryPatch",
    "MatterAISummaryPatchOperation",
    "MatterAISummaryRefreshStatus",
    "SummaryPatchOperation",
    "SummaryPatchSection",
    "LegalDashboardMatterSummary",
    "LegalDashboardObligationSummary",
    "LegalDashboardCoverageGaps",
    "LegalDashboardSummaryResponse",
    "LegalMatterImportDraft",
    "LegalTimelineEventDraft",
    "LegalCourtOrderDraft",
    "LegalObligationCandidateDraft",
    "LegalChangeSignalDraft",
    "LegalCourtImportSnapshot",
    "ImportLegalMatterPreviewRequest",
    "ConfirmLegalMatterImportRequest",
    "LegalMatterImportPreviewResponse",
    "LegalMatterImportRefreshResponse",
    "LegalMatterImportConfirmResponse",
    "LegalMatterSourceSnapshotResponse",
    "LegalCourtPayloadClassification",
    "LegalSourceCoverageSnapshot",
    "LegalSpecificityValidationResult",
    "LegalSpecificityViolation",
    "LegalIntelligenceRule",
    "LegalIntelligenceObservation",
    "LegalIntelligenceRuleType",
    "LegalIntelligenceRuleStatus",
    "LegalIntelligenceValidationMode",
    "LegalIntelligenceWorkflow",
    "LegalAuthoritySearchResult",
    "LegalAuthorityFragment",
    "LegalCitationCandidate",
    "LegalAuthorityDocument",
    "ReviewLegalObligationRequest",
    "ExtractLegalObligationsRequest",
    "LegalObligationExtractionRunResponse",
    "LinkLegalObligationProofDocumentsRequest",
    "LegalActionLedgerItemResponse",
    "ReviewLegalChangeSignalRequest",
    "LegalChangeSignalResponse",
    "LinkLegalTimelineDocumentRequest",
    "LogLegalHearingOutcomeRequest",
    "LegalHearingOutcomeResponse",
    "LegalTimelineEventResponse",
    "MatterReadinessContext",
    "AIReadinessSectionKey",
    "AIReadinessSectionCandidate",
    "AIReadinessAugmentationResult",
    "LegalReadinessPacketFeedbackRequest",
    "AugmentLegalReadinessRequest",
    "LegalReadinessSection",
    "LegalReadinessPacketResponse",
    "READINESS_TIMELINE_HIGHLIGHT_LIMIT",
    "READINESS_HEARING_NOTE_LIMIT",
    "READINESS_VERIFIED_OBLIGATION_LIMIT",
    "READINESS_MISSING_INPUT_LIMIT",
    "READINESS_CHANGE_SIGNAL_LIMIT",
    "READINESS_LINKED_DOCUMENT_LIMIT",
]
