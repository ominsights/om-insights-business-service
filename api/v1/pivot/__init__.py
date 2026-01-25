"""
Pivot API Package.

New endpoints for Professional Intelligence Tools pivot:
- Document management (upload, list, delete)
- Tool catalog (list available tools)
- Query endpoint (calls Context Engine)
"""

from .routes import router

__all__ = ["router"]
