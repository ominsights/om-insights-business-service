"""Legal matter AI summary workflow facade.

`LegalMatterService` imports only `LegalMatterAISummaryMixin` from this file.
The mixin is intentionally empty: it composes the smaller workflow slices below
and preserves the route-facing service contract while keeping each slice
readable on its own.
"""

from __future__ import annotations

from services.verticals.legal.matters.summary.ce_request import LegalMatterAISummaryCERequestMixin
from services.verticals.legal.matters.summary.ce_response import LegalMatterAISummaryCEResponseMixin
from services.verticals.legal.matters.summary.constants import (
    MATTER_AI_SUMMARY_ACTION,
    MATTER_AI_SUMMARY_ENRICHMENT_ACTION,
    MATTER_AI_SUMMARY_ENRICHMENT_TOOL,
    MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
    MATTER_AI_SUMMARY_TOOL,
)
from services.verticals.legal.matters.summary.display import LegalMatterAISummaryDisplayMixin
from services.verticals.legal.matters.summary.enrichment.request_workflow import (
    LegalMatterAISummaryEnrichmentRequestWorkflowMixin,
)
from services.verticals.legal.matters.summary.enrichment.worker_workflow import (
    LegalMatterAISummaryEnrichmentWorkerWorkflowMixin,
)
from services.verticals.legal.matters.summary.matter_brief import LegalMatterAISummaryBriefMixin
from services.verticals.legal.matters.summary.queue_dispatch import LegalMatterAISummaryQueueDispatchMixin
from services.verticals.legal.matters.summary.request_workflow import LegalMatterAISummaryRequestWorkflowMixin
from services.verticals.legal.matters.summary.worker_workflow import LegalMatterAISummaryWorkerWorkflowMixin


class LegalMatterAISummaryMixin(
    LegalMatterAISummaryDisplayMixin,
    LegalMatterAISummaryEnrichmentRequestWorkflowMixin,
    LegalMatterAISummaryEnrichmentWorkerWorkflowMixin,
    LegalMatterAISummaryRequestWorkflowMixin,
    LegalMatterAISummaryWorkerWorkflowMixin,
    LegalMatterAISummaryQueueDispatchMixin,
    LegalMatterAISummaryCERequestMixin,
    LegalMatterAISummaryBriefMixin,
    LegalMatterAISummaryCEResponseMixin,
):
    """Compose the complete matter-summary workflow for `LegalMatterService`.

    The inheritance order is part of the contract. Concrete workflow slices come
    before `LegalMatterAISummaryHostContract` in the MRO, so host-contract
    guard methods are never used at runtime. They exist only to make split-file
    dependencies explicit to IDEs, type checkers, and future agents.
    """


__all__ = [
    "LegalMatterAISummaryMixin",
    "MATTER_AI_SUMMARY_ACTION",
    "MATTER_AI_SUMMARY_ENRICHMENT_ACTION",
    "MATTER_AI_SUMMARY_ENRICHMENT_TOOL",
    "MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION",
    "MATTER_AI_SUMMARY_TOOL",
]
