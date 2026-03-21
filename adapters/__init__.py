"""Adapters for external services.

Uses shared_layer for common functionality like MongoDB connections.
"""

from .email_adapter import EmailAdapter

__all__ = ["EmailAdapter"]
