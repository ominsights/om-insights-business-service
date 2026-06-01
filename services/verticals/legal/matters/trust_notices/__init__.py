"""Legal lawyer-facing trust notice boundary.

This package converts internal diagnostics into product-safe notices. Raw
schema, Context Engine, MCP, File Processing, and parser details stay in logs,
repository rows, and metadata. Anything returned from here is safe to show to a
lawyer in the Legal UI.
"""

from services.verticals.legal.matters.trust_notices.mapper import (
    legal_public_notice_from_failure,
    legal_public_notice_from_warning,
    legal_public_readiness_warning,
)

__all__ = [
    "legal_public_notice_from_failure",
    "legal_public_notice_from_warning",
    "legal_public_readiness_warning",
]
