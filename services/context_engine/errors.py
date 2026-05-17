"""Safe errors raised by AI capability adapters."""


class ContextEngineAdapterError(Exception):
    """Base error for safe Context Engine adapter failures."""


class ContextEngineTimeoutError(ContextEngineAdapterError):
    """Raised when a critical Context Engine call times out."""


class ContextEngineUnavailableError(ContextEngineAdapterError):
    """Raised when Context Engine cannot be reached."""
