"""Legal matter AI summary workflow facade."""

from __future__ import annotations

from services.verticals.legal.matters.summary.ce_request import LegalMatterAISummaryCERequestMixin
from services.verticals.legal.matters.summary.ce_response import LegalMatterAISummaryCEResponseMixin
from services.verticals.legal.matters.summary.constants import (
    MATTER_AI_SUMMARY_ACTION,
    MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
    MATTER_AI_SUMMARY_TOOL,
)
from services.verticals.legal.matters.summary.matter_brief import LegalMatterAISummaryBriefMixin
from services.verticals.legal.matters.summary.queue_dispatch import LegalMatterAISummaryQueueDispatchMixin
from services.verticals.legal.matters.summary.request_workflow import LegalMatterAISummaryRequestWorkflowMixin
from services.verticals.legal.matters.summary.worker_workflow import LegalMatterAISummaryWorkerWorkflowMixin


class LegalMatterAISummaryMixin(
    LegalMatterAISummaryRequestWorkflowMixin,
    LegalMatterAISummaryWorkerWorkflowMixin,
    LegalMatterAISummaryQueueDispatchMixin,
    LegalMatterAISummaryCERequestMixin,
    LegalMatterAISummaryBriefMixin,
    LegalMatterAISummaryCEResponseMixin,
):
    """Internal Legal matter summary slice mixed into the route-facing facade."""


__all__ = [
    "LegalMatterAISummaryMixin",
    "MATTER_AI_SUMMARY_ACTION",
    "MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION",
    "MATTER_AI_SUMMARY_TOOL",
]
