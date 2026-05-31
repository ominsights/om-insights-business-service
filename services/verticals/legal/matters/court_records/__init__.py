"""Court-provider import, refresh, and change-signal workflow slices.

This package answers "what did the court provider say, and how do we merge that
into a lawyer-owned matter safely?"

Flow:
1. Preview provider data without mutating the matter.
2. Confirm import to create/update matter-linked snapshots, timeline drafts,
   obligations, and order PDF dispatch.
3. Refresh later provider data and produce reviewable change signals.

Provider transport stays in adapters. These slices own Legal merge rules,
source snapshots, and user-reviewable deltas.

Problem 1 risk map:
- Solved: import preview and confirm must be backed by refreshed Case Detail,
  never by provider cached Case Detail or search results.
- Remaining risk: a provider refresh can still be stale at the provider/court
  scrape layer, can timeout, or can return partial data. The honest product
  claim is "freshly checked with the provider", not "guaranteed current court
  truth".
- Corpus can help detect repeated stale/partial payload patterns and provider
  shape changes. It cannot solve provider rate limits, scrape lag, or refresh
  job orchestration.
- If production imports show high timeout, 429, credit, or stale-suspicion
  rates, add Legal-owned refresh job/status/rate-limit orchestration here. Do
  not restore cache-first import or normalize search candidates into matters.
"""
