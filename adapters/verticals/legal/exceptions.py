"""Safe provider errors for legal integrations."""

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
