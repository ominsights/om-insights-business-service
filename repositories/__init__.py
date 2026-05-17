"""Repository layer for data access.

Repositories are the only code that should know Mongo collection names, query
shapes, indexes, pagination, and tenant filters. Services tell the business
story; repositories make the database answer safely.

Do not import concrete repositories from this root. Import from the owning
package (`repositories.documents`, `repositories.billing_entitlements`, etc.) and wire
instances through `container.py` or a vertical-local container.

`repositories.ownership` is the collection ownership register. Keep it updated
with every persistent collection so future Identity, Payments, Business Profile,
Documents, Tools, and Vertical services can split by ownership instead of by
guesswork.
"""

__all__: list[str] = []
