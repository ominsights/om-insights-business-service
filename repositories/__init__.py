"""Repository layer for data access.

Repositories are the only code that should know Mongo collection names, query
shapes, indexes, pagination, and tenant filters. Services tell the business
story; repositories make the database answer safely.

Do not import concrete repositories from this root. Import from the owning
package (`repositories.documents`, `repositories.business_mode`, etc.) and wire
instances through `container.py` or a vertical-local container.
"""

__all__: list[str] = []
