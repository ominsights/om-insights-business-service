"""Data-driven Legal intelligence rules.

Add new behavior in two steps:
1. prove the pattern from real observations/corpus and, if needed, add a fixed
   interpreter template in `interpreter.py`;
2. add reviewed rule parameters in Mongo or conservative seed YAML.

Do not encode broad Indian legal conclusions from court type or case type alone.
Corpus growth can improve source markers and packet coverage; it cannot prove
legal merits or binding-authority strength by itself.
"""

from services.verticals.legal.intelligence.rules.registry import LegalIntelligenceRuleRegistry

__all__ = ["LegalIntelligenceRuleRegistry"]
