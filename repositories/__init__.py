"""Repository layer for data access.

Repositories are the only code that should know Mongo collection names, query
shapes, indexes, pagination, and tenant filters. Services tell the business
story; repositories make the database answer safely.

Do not import repositories from routes or handlers. Wire them through
`container.py` or a vertical-local container and keep every tenant-owned query
scoped by `business_id`.
"""

from .business_repository import BusinessRepository

__all__ = [
    "BusinessRepository",
]
