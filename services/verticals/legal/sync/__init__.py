"""Internal workflow slices for Legal provider sync.

Sync compares the latest provider view with stored Legal snapshots and produces
safe updates or reviewable deltas. It is not a route layer and not a raw adapter.

Use this package for refresh orchestration, provider-to-model mapping, and
diffing. Provider HTTP/auth details stay in adapters; matter merge/review
actions stay in `matters.court_records`.

Problem 3 risk map:
- Solved: "Check for Updates" diffs canonical raw-source views, then updates
  trusted matter fields from fresh `court_record_facts`.
- Remaining risk: deterministic diffing can still miss a legally important
  provider family if that family has not been mapped into the canonical source
  view. It can also over-signal if an identity key is too unstable.
- Corpus can reduce this by measuring QA candidate families, repeated false
  positives, identity collisions, and ignored/repeated signals, then adding
  stable source-view identity rules and materiality rules with regression tests.
- Corpus cannot decide every legal significance question. When materiality
  depends on legal strategy, keep the backend neutral and surface reviewable
  evidence instead of making a legal conclusion.
"""
