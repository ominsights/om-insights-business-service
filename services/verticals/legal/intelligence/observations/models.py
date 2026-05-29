"""Internal DTO aliases for Legal intelligence observations.

Public persistence/API models live in `models.verticals.legal.intelligence`.
Keep this file thin so future observation-review UI work does not scatter
internal dataclasses across writer and candidate-generation modules.
"""

from models.verticals.legal import LegalIntelligenceObservation

__all__ = ["LegalIntelligenceObservation"]
