"""Adapters for external services.

Uses shared_layer for common functionality like MongoDB connections.
"""

from .gupshup_adapter import GupshupAdapter

__all__ = ["GupshupAdapter"]
