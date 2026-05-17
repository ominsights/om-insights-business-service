"""Business Service repository helpers that encode local persistence rules.

Use this package for tiny, explicit helpers that prevent tenant-scope mistakes
inside Business Service repositories. Domain-neutral MongoDB mechanics belong
in `shared_layer.repositories`; product-specific active/deleted conventions
stay here so shared code does not learn Business Service policy.

`OutboxEventRepository` also lives here because it is a platform persistence
mechanic, not a product workflow. It records cross-boundary facts now; a later
relay can publish them to AWS/EventBridge/SQS when we split runtimes.
"""

from repositories.common.filters import (
    active_tenant_filter,
    include_deleted_tenant_filter,
    legal_active_tenant_filter,
    tenant_filter,
)
from repositories.common.outbox_repository import OutboxEventRepository
from repositories.common.soft_delete import soft_delete_update

__all__ = [
    "OutboxEventRepository",
    "active_tenant_filter",
    "include_deleted_tenant_filter",
    "legal_active_tenant_filter",
    "soft_delete_update",
    "tenant_filter",
]
