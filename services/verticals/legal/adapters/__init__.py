"""Legal adapters for generic service dispatchers.

The Legal service remains one bounded context, but core workflows should enter
it through tiny adapters. This keeps the future extraction path simple: replace
these adapters with HTTP/event clients and leave Legal business logic unchanged.
"""

from services.verticals.legal.adapters.dispatch import (
    LegalAttentionCollector,
    LegalMatterRecordScopeResolver,
    build_legal_capacity_handlers,
    build_legal_dispatch_registration,
)

__all__ = [
    "LegalAttentionCollector",
    "LegalMatterRecordScopeResolver",
    "build_legal_dispatch_registration",
    "build_legal_capacity_handlers",
]
