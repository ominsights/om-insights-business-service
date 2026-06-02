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
- `freshness.py` proves post-refresh Case Detail freshness before import/sync
  callers treat a successful GET as current court truth.
- `quality.py` reports source coverage and provider inconsistencies without
  warning on optional absent families.

Problem 2 and 3 risk map:
- Solved: UI/matter truth is the lean `court_record_facts` contract. Broader
  provider data remains raw evidence or source-linked AI evidence, not guessed
  top-line facts.
- Remaining normalization risk: unseen courts, rare tribunals, criminal-family
  fields, odd date formats, and new sidecar blocks may produce sparse facts.
  Sparse is acceptable; wrong confident facts are not.
- Solved for diffing: provider change detection uses canonical raw-source
  views and stable identity keys instead of lossy normalized-matter comparison.
- Remaining diffing risk: an unmapped raw family may be classified as a QA
  candidate instead of a lawyer-visible change until corpus review proves it.
- Corpus can reduce these risks by promoting repeated stable paths into
  `court_record_facts.py`, `date_policy.py`, `payload_view.py`, `evidence.py`,
  `source_view.py`, or `source_view_rules.py`, with tests containing both the
  positive pattern and the counterexample.
- Corpus cannot fix provider outages, async scrape lag, or genuinely missing
  court data. Those belong to provider orchestration or a separately designed
  cause-list/court-status workflow.
"""

from services.verticals.legal.providers.ecourts_india.normalizer import (
    EcourtsIndiaCaseNormalizer,
)
from services.verticals.legal.providers.ecourts_india.provider import (
    EcourtsIndiaCourtDataProvider,
)

__all__ = ["EcourtsIndiaCaseNormalizer", "EcourtsIndiaCourtDataProvider"]
