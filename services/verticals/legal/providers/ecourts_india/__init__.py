"""eCourts India provider interpretation owned by Legal services.

The adapter package only speaks to eCourts over HTTP. This package turns raw
eCourts payloads into Legal matter drafts, timelines, orders, warnings, and
snapshots that the rest of the Legal vertical can reason about.

Mental model:
- `provider.py` is the Legal-owned provider implementation.
- `normalizer.py` is the public case-detail assembler.
- `case_fields.py`, `timeline.py`, `orders.py`, and `support.py` hold focused
  provider-interpretation slices.
"""

from services.verticals.legal.providers.ecourts_india.normalizer import (
    EcourtsIndiaCaseNormalizer,
)
from services.verticals.legal.providers.ecourts_india.provider import (
    EcourtsIndiaCourtDataProvider,
)

__all__ = ["EcourtsIndiaCaseNormalizer", "EcourtsIndiaCourtDataProvider"]
