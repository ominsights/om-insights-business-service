"""
Enrichment API Routes.

Endpoints for business enrichment:
- Get enrichment status and data
- Submit verified data
- Go live
"""

from .routes import router

__all__ = ["router"]
