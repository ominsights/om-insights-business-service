"""Safe domain errors for Legal vertical integrations and workflows.

Adapters raise these when a downstream Legal provider cannot satisfy a request.
Routes/services catch them without importing the adapter package, which keeps
provider transport replaceable when Legal later moves behind HTTP/events.
"""

from __future__ import annotations


class LegalProviderError(Exception):
    """Expected safe failure from an external legal data provider."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        provider: str,
        status_code: int = 502,
        retry_after_seconds: int | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.provider = provider
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
