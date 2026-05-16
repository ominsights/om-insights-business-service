"""Source-backed Legal case lifecycle policy.

This package keeps the public import path stable while splitting the policy by
responsibility: builder orchestration, evidence extraction, active court signals,
and terminal disposition classification.

Mental model:
- `builder`: assemble the final lifecycle signal.
- `evidence`: pull lifecycle clues from provider facts and timeline text.
- `active_signals`: identify signs a matter is still moving.
- `disposition`: classify terminal/disposed states.
- `text_utils` and `types`: small pure helpers and typed internal contracts.

Import policy functions from this package when possible. Edit the focused module
when changing the rule itself.
"""

from services.verticals.legal.policies.case_lifecycle.builder import (
    RESTORATION_REVIEW_DAYS,
    build_case_lifecycle_signal,
)
from services.verticals.legal.policies.case_lifecycle.disposition import (
    classify_disposition_kind,
    is_pure_disposition_fact,
)

__all__ = [
    "RESTORATION_REVIEW_DAYS",
    "build_case_lifecycle_signal",
    "classify_disposition_kind",
    "is_pure_disposition_fact",
]
