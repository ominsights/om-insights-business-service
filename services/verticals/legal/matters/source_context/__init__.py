"""Reusable Legal matter source context builders.

Problem 4 risk map:
- Solved: the AI brief source ledger tracks meaningful source changes rather
  than every display hash change. Notes, uploaded documents, document processing
  enrichment, hearing outcomes, document context, and court snapshots are
  first-class source signals.
- Problem 12 rule: source movement and brief-update eligibility are separate.
  Court/provider changes remain factual timeline/case-at-glance signals. The
  `brief_update_policy` module is the only local owner allowed to decide whether
  the lawyer should see `Update brief`.
- Remaining risk: future Legal workflows may create new brief-relevant source
  types such as emails, client instructions, WhatsApp evidence, scanned-order
  OCR upgrades, or manually curated issue packs. If they affect what the brief
  should know, add a source type here instead of hiding it in UI state.
- Corpus and usage data can reduce false positives by showing which changes
  lawyers ignore or refresh without useful output. Add deterministic
  fingerprint normalization in `fingerprint.py`, not UI heuristics.
- Corpus cannot know every lawyer's strategic intent. When in doubt, keep the
  source status neutral and do not create a brief-update call to action.
"""

from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder
from services.verticals.legal.matters.source_context.source_ref_resolver import MatterSourceRefResolver

__all__ = ["MatterSourcePacketBuilder", "MatterSourceRefResolver"]
