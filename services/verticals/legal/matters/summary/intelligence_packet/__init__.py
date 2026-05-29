"""Legal matter intelligence packet builders.

The public import stays `summary.intelligence_packet.LegalMatterIntelligencePacketMixin`,
but the implementation is split by responsibility so packet shaping does not
become a second hidden normalizer.
"""

from services.verticals.legal.matters.summary.intelligence_packet.builder import (
    LegalMatterIntelligencePacketMixin,
)

__all__ = ["LegalMatterIntelligencePacketMixin"]
