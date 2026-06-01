"""Representation context helpers for imported Legal matters.

Court parties are provider facts. Representation context is lawyer/workspace
truth: who this business represents inside those court-listed parties. Keep
that boundary here so import, refresh, AI packets, readiness, and Ask AI all use
the same source of truth instead of guessing from court-party order.
"""

from services.verticals.legal.matters.representation.builder import (
    build_import_party_selection_options,
    build_representation_context,
)
from services.verticals.legal.matters.representation.reconciliation import (
    reconcile_representation_context_after_refresh,
)
from services.verticals.legal.matters.representation.validator import (
    validate_representation_selection,
)

__all__ = [
    "build_import_party_selection_options",
    "build_representation_context",
    "reconcile_representation_context_after_refresh",
    "validate_representation_selection",
]
