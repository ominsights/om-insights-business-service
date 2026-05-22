"""Legal vertical public service package.

Keep this package root to public facades and vertical wiring only:
`container.py`, `config.py`, and `*_service.py`. Matter internals, policies,
readiness builders, sync helpers, and order-PDF helpers live in subpackages so
future Legal work has an obvious home without growing the facade files.

Public mental model:
- `container.py`: builds Legal repositories, adapters, settings, and services.
- `config.py`: Legal-only provider/worker settings and secret resolution.
- `matter_service.py`: facade for matter CRUD, imports, timeline, obligations,
  dashboard, readiness context, and AI summary dispatch.
- `readiness_service.py`: facade for source-backed readiness packet assembly.
- `sync_service.py`: facade for provider refresh/diff workflows.
- `order_pdf_service.py`: facade for order PDF queue/download workflows.
- `adapters/`: entry adapters that expose Legal to generic core dispatchers.

Everything else belongs in a focused subpackage. External callers should use the
facades or container, not deep workflow modules.
"""
