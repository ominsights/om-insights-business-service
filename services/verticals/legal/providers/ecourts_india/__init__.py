"""eCourts India provider interpretation owned by Legal services.

The outbound adapter speaks to eCourts over HTTP. This provider package turns
raw eCourts payloads into Legal matter drafts, timelines, orders, evidence
families, quality diagnostics, warnings, and snapshots that the Legal vertical
can reason about.

Current normalization shape:

- `normalizer.py` orchestrates case-detail payloads into the stable Legal
  import contract.
- `timeline.py` merges hearing-history and business-on-date rows.
- `orders.py` deduplicates interim/judgment/file order records.
- `evidence.py` assembles source-linked evidence families.
- `evidence_records.py` captures raw record families such as IAs, processes,
  notices, caveats, linked matters, lower-court context, and provider AI.
- `evidence_hints.py` emits review-priority hints only; it does not create
  legal obligations, due dates, or advice.
- `source_index.py` embeds compact raw-path/excerpt proof in existing import
  snapshots without adding a collection.
- `quality.py` reports source coverage and provider inconsistencies without
  warning on optional absent families.
"""

from services.verticals.legal.providers.ecourts_india.normalizer import (
    EcourtsIndiaCaseNormalizer,
)
from services.verticals.legal.providers.ecourts_india.provider import (
    EcourtsIndiaCourtDataProvider,
)

__all__ = ["EcourtsIndiaCaseNormalizer", "EcourtsIndiaCourtDataProvider"]
