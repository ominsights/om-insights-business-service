"""Indian Kanoon Legal research provider package.

The raw adapter under ``adapters/`` only returns provider JSON. This package is
where Legal interprets that JSON into authority search results, document models,
citations, warnings, and redacted support snapshots.
"""

from .provider import IndianKanoonLegalResearchProvider

__all__ = ["IndianKanoonLegalResearchProvider"]
