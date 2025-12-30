"""
API v1 Package.

Organizes routes by domain with clear separation of concerns:
- auth: User authentication and account management
- business: Business CRUD operations (existing)
- admin: Admin-only operations
- user: User profile and settings
"""

from .router import api_router

__all__ = ["api_router"]
