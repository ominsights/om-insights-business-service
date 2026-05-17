"""eCourts India provider interpretation owned by Legal services.

The adapter package only speaks to eCourts over HTTP. This package turns raw
eCourts payloads into Legal matter drafts, timelines, orders, warnings, and
snapshots that the rest of the Legal vertical can reason about.
"""

from services.verticals.legal.providers.ecourts_india.normalizer import (
    EcourtsIndiaCaseNormalizer,
)
from services.verticals.legal.providers.ecourts_india.provider import (
    EcourtsIndiaCourtDataProvider,
)

__all__ = ["EcourtsIndiaCaseNormalizer", "EcourtsIndiaCourtDataProvider"]
