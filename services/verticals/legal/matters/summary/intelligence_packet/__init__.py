"""Legal matter intelligence packet builders.

The public import stays `summary.intelligence_packet.LegalMatterIntelligencePacketMixin`,
but the implementation is split by responsibility so packet shaping does not
become a second hidden normalizer.

Risk boundary:
this packet is intentionally broader than UI facts and narrower than raw
provider JSON. If real CNRs prove a new provider family is useful for brief
quality, add it as curated source-linked evidence in the narrow module that
owns it. Do not pass raw Case Detail through to CE as a shortcut; noisy raw
data can make a legal brief confidently wrong.
"""

from services.verticals.legal.matters.summary.intelligence_packet.builder import (
    LegalMatterIntelligencePacketMixin,
)

__all__ = ["LegalMatterIntelligencePacketMixin"]
