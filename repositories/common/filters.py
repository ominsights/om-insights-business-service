"""Tenant-scope filters for Business Service-owned MongoDB collections."""

from __future__ import annotations

from typing import Any


def tenant_filter(business_id: str, **extra: Any) -> dict[str, Any]:
    """Return the minimal tenant filter; use only when deleted rows are valid."""

    return {"business_id": business_id, **extra}


def active_tenant_filter(business_id: str, **extra: Any) -> dict[str, Any]:
    """Return the core active-row tenant filter used by most BS collections."""

    return {"business_id": business_id, **extra, "is_active": True}


def legal_active_tenant_filter(business_id: str, **extra: Any) -> dict[str, Any]:
    """Return Legal's legacy-compatible active filter.

    Early legal documents did not always write `is_active=True`, so Legal reads
    treat anything not explicitly false as active. Keep this separate from the
    core helper so new generic repositories do not inherit the legacy pattern.
    """

    return {"business_id": business_id, **extra, "is_active": {"$ne": False}}


def include_deleted_tenant_filter(business_id: str, **extra: Any) -> dict[str, Any]:
    """Make intentional include-deleted/admin reads obvious at the call site."""

    return tenant_filter(business_id, **extra)
