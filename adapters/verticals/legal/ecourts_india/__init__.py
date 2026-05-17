"""eCourts India raw transport adapter package.

The adapter only owns provider communication: HTTP paths, auth, timeout, status
mapping, and JSON parsing. Legal-owned provider interpretation lives under
``services.verticals.legal.providers.ecourts_india``.
"""

from .adapter import EcourtsIndiaCourtDataAdapter

__all__ = ["EcourtsIndiaCourtDataAdapter"]
