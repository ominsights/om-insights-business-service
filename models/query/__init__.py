"""Public models for the Business Service Ask AI proxy contract.

These models say what the browser may ask Business Service to proxy. They should
not describe CE's private prompt assembly, tool plan, or retrieval internals.
"""

from models.query.schemas import QueryProxyRequest, RecordScopeSelector

__all__ = ["QueryProxyRequest", "RecordScopeSelector"]
