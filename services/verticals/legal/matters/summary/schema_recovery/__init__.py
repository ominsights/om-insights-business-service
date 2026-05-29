"""Shape recovery for Legal intelligence brief CE responses.

This package exists for product smoothness, not legal analysis. It can repair a
useful brief that came back in the wrong JSON envelope, but it must never add
facts, dates, issues, risks, authorities, or source references. If recovery
becomes common, fix the MCP prompt/tool schema instead of increasing retries.
"""

from services.verticals.legal.matters.summary.schema_recovery.workflow import (
    LegalMatterAISummarySchemaRecoveryMixin,
)

__all__ = ["LegalMatterAISummarySchemaRecoveryMixin"]
