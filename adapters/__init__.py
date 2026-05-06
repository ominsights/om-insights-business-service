"""Adapters for external services.

Uses shared_layer for common functionality like MongoDB connections.
"""

from .context_engine_adapter import (
	ContextEngineAdapter,
	ContextEngineAdapterError,
	ContextEngineTimeoutError,
	ContextEngineUnavailableError,
)
from .email_adapter import EmailAdapter
from .mcp_server_adapter import McpServerAdapter

__all__=[
	"ContextEngineAdapter",
	"ContextEngineAdapterError",
	"ContextEngineTimeoutError",
	"ContextEngineUnavailableError",
	"EmailAdapter",
	"McpServerAdapter",
]
