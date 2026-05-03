"""
API v1 Package.

Organizes routes by domain with clear separation of concerns:
- auth: User authentication and account management
- business: Business CRUD operations (existing)
- admin: Admin-only operations
- user: User profile and settings
"""

__all__=["api_router"]


def __getattr__(name: str):
	if name=="api_router":
		from .router import api_router
		return api_router
	raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
