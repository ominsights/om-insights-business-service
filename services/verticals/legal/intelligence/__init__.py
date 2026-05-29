"""Legal-owned observe-first intelligence around AI workflows.

This package is a QA and pattern-learning loop. It must not block lawyer access
to completed briefs in v1, and it must not mutate trusted facts automatically.

Future corpus learning map:
* missing or wrong court facts -> Legal provider normalizer/source-view code;
* repeated brief overstatement -> rules/interpreter.py or MCP prompt fixtures;
* semantic drift discovery -> judges/ and observations/, then human review;
* source coverage gaps -> summary/intelligence_packet, not raw JSON dumping.
"""

from services.verticals.legal.intelligence.reference_clarity import LegalCourtReferenceClarityBuilder
from services.verticals.legal.intelligence.service import LegalCourtIntelligenceService

__all__ = ["LegalCourtIntelligenceService", "LegalCourtReferenceClarityBuilder"]
