"""Legal vertical raw transport adapters.

Adapters in this package only speak to external systems: provider URLs, auth
headers, timeouts, retries, HTTP status mapping, and JSON/binary parsing. Legal
meaning, normalization, trust labels, and snapshots belong to
``services.verticals.legal.providers``.
"""

from .ecourts_india import EcourtsIndiaCourtDataAdapter
from .indian_kanoon_adapter import IndianKanoonLegalResearchAdapter
from .order_pdf_adapter import LegalOrderPdfTransportAdapter, LegalOrderPdfTransportError

__all__ = [
    "EcourtsIndiaCourtDataAdapter",
    "IndianKanoonLegalResearchAdapter",
    "LegalOrderPdfTransportAdapter",
    "LegalOrderPdfTransportError",
]
