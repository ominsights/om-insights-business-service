"""Timeline and obligation workflow slices for Legal matters.

This package owns the lawyer-facing history and action ledger for a matter:
timeline events, hearing outcomes, obligation review/restore, and proof
document links.

Use it when the feature changes "what happened or what must be done next" for a
matter. Court import may draft events; this package manages reviewed matter
timeline state.
"""
