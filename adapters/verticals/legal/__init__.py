"""Legal vertical provider adapters.

This is the Legal integration boundary for court data, legal research, and
provider-specific failures. Services ask for court/research behavior through
contracts; adapters own the external API shape, auth mode, timeout, and response
normalization.

Keep raw provider payload debugging, HTTP details, and provider errors here or
in Legal provider support modules. Matter services should receive normalized,
source-labeled data.
"""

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
