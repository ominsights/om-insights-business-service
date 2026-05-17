"""Outbound Legal ports.

These protocols are the service-owned contracts for external collaborators such
as court-data providers. Concrete HTTP/SQS/SDK adapters live outside this
package and implement these contracts through composition.
"""

from services.verticals.legal.ports.outbound.order_pdfs import LegalOrderPdfTransportPort
from services.verticals.legal.ports.outbound.providers import (
    EcourtsIndiaRawClientPort,
    LegalCourtDataProvider,
    LegalResearchProvider,
)

__all__ = [
    "EcourtsIndiaRawClientPort",
    "LegalCourtDataProvider",
    "LegalOrderPdfTransportPort",
    "LegalResearchProvider",
]
