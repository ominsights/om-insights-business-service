"""Business Service repository helpers that encode local persistence rules.

Use this package for tiny, explicit helpers that prevent tenant-scope mistakes
inside Business Service repositories. Domain-neutral MongoDB mechanics belong
in `shared_layer.repositories`; product-specific active/deleted conventions
stay here so shared code does not learn Business Service policy.
"""

from repositories.common.filters import (
    active_tenant_filter,
    include_deleted_tenant_filter,
    legal_active_tenant_filter,
    tenant_filter,
)
from repositories.common.soft_delete import soft_delete_update

__all__ = [
    "active_tenant_filter",
    "include_deleted_tenant_filter",
    "legal_active_tenant_filter",
    "soft_delete_update",
    "tenant_filter",
]
