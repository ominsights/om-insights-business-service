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
"""
