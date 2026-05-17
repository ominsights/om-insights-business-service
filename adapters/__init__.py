"""Outbound adapter package.

Adapters are the wall sockets of Business Service: services plug into them when
they need Context Engine, MCP Server, email, storage, queues, payments, or a
provider API. They own HTTP/SDK details, timeouts, transport exceptions, and
correlation forwarding, not product meaning.

Services should depend on adapter contracts and typed errors, not raw clients or
URLs. Provider-specific adapters live in subpackages such as `payments` or
`verticals.legal`.

Async is reserved for user-facing hot paths that already run async, such as the
CE Ask AI proxy. Best-effort background adapters may stay sync when their callers
are sync and their timeout/retry windows are deliberately tiny.
"""

from .context_engine_adapter import (
    ContextEngineAdapter,
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from .document_storage_adapter import DocumentStorageAdapter, DocumentStorageAdapterError
from .email_adapter import EmailAdapter
from .file_processing_adapter import (
    DocumentProcessingMessage,
    FileProcessingAdapter,
    FileProcessingAdapterError,
)
from .mcp_server_adapter import McpServerAdapter

__all__ = [
    "ContextEngineAdapter",
    "ContextEngineAdapterError",
    "ContextEngineTimeoutError",
    "ContextEngineUnavailableError",
    "DocumentProcessingMessage",
    "DocumentStorageAdapter",
    "DocumentStorageAdapterError",
    "EmailAdapter",
    "FileProcessingAdapter",
    "FileProcessingAdapterError",
    "McpServerAdapter",
]
