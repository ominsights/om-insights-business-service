"""Internal workflow slices for Legal provider sync.

Sync compares the latest provider view with stored Legal snapshots and produces
safe updates or reviewable deltas. It is not a route layer and not a raw adapter.

Use this package for refresh orchestration, provider-to-model mapping, and
diffing. Provider HTTP/auth details stay in adapters; matter merge/review
actions stay in `matters.court_import`.
"""
