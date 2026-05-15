"""Legal vertical provider adapters."""

from .contracts import LegalCourtDataProvider, LegalResearchProvider
from .ecourts_india_adapter import EcourtsIndiaCourtDataAdapter
from .exceptions import LegalProviderError
from .indian_kanoon_adapter import IndianKanoonLegalResearchAdapter

__all__ = [
    "EcourtsIndiaCourtDataAdapter",
    "IndianKanoonLegalResearchAdapter",
    "LegalCourtDataProvider",
    "LegalProviderError",
    "LegalResearchProvider",
]
