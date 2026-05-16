"""Outbound adapter package.

Adapters are the wall sockets of Business Service: services plug into them when
they need Context Engine, MCP Server, email, storage, queues, payments, or a
provider API. They own HTTP/SDK details, timeouts, transport exceptions, and
correlation forwarding.

Services should depend on adapter contracts and typed errors, not raw clients or
URLs. Provider-specific adapters live in subpackages such as `payments` or
`verticals.legal`.
"""

from .context_engine_adapter import (
    ContextEngineAdapter,
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from .email_adapter import EmailAdapter
from .mcp_server_adapter import McpServerAdapter

__all__ = [
    "ContextEngineAdapter",
    "ContextEngineAdapterError",
    "ContextEngineTimeoutError",
    "ContextEngineUnavailableError",
    "EmailAdapter",
    "McpServerAdapter",
]
