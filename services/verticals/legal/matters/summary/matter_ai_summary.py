"""Legal matter AI summary workflow facade.

`LegalMatterService` imports only `LegalMatterAISummaryMixin` from this file.
The mixin is intentionally empty: it composes the smaller workflow slices below
and preserves the route-facing service contract while keeping each slice
readable on its own.
"""

from __future__ import annotations

from services.verticals.legal.matters.summary.ce.request import LegalMatterAISummaryCERequestMixin
from services.verticals.legal.matters.summary.ce.response import LegalMatterAISummaryCEResponseMixin
from services.verticals.legal.matters.summary.constants import (
    LEGAL_INTELLIGENCE_JUDGE_ACTION,
    MATTER_AI_SUMMARY_ACTION,
    MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
    MATTER_AI_SUMMARY_TOOL,
)
from services.verticals.legal.matters.summary.display.latest import LegalMatterAISummaryDisplayMixin
from services.verticals.legal.matters.summary.intelligence_packet import LegalMatterIntelligencePacketMixin
from services.verticals.legal.matters.summary.request.workflow import LegalMatterAISummaryRequestWorkflowMixin
from services.verticals.legal.matters.summary.worker.queue_dispatch import LegalMatterAISummaryQueueDispatchMixin
from services.verticals.legal.matters.summary.worker.workflow import LegalMatterAISummaryWorkerWorkflowMixin


class LegalMatterAISummaryMixin(
    LegalMatterAISummaryDisplayMixin,
    LegalMatterAISummaryRequestWorkflowMixin,
    LegalMatterAISummaryWorkerWorkflowMixin,
    LegalMatterAISummaryQueueDispatchMixin,
    LegalMatterAISummaryCERequestMixin,
    LegalMatterIntelligencePacketMixin,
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
    "LEGAL_INTELLIGENCE_JUDGE_ACTION",
    "MATTER_AI_SUMMARY_ACTION",
    "MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION",
    "MATTER_AI_SUMMARY_TOOL",
]
