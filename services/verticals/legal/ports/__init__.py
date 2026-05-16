"""Legal port adapters.

The Legal service remains one bounded context, but core workflows should enter
it through tiny port adapters. This keeps the future extraction path simple:
replace these adapters with HTTP/event clients and leave Legal business logic
unchanged.
"""

from services.verticals.legal.ports.inbound import (
    LegalAttentionCollector,
    LegalMatterRecordScopeResolver,
    build_legal_capacity_handlers,
)

__all__ = [
    "LegalAttentionCollector",
    "LegalMatterRecordScopeResolver",
    "build_legal_capacity_handlers",
]
