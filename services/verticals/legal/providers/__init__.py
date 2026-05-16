"""Provider-facing helpers shared by Legal provider workflows.

This package holds support code that is not one workflow's business logic, such
as sanitized observability for provider snapshots and warnings. Raw HTTP/auth
behavior stays in `adapters.verticals.legal`.

Use this when multiple Legal workflows need the same provider-facing diagnostic
or normalization helper.
"""
