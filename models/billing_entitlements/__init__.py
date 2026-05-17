"""Billing Entitlements domain models and enums.

These models are deliberately outside `api/v1` so billing, entitlement, and
vertical services can share the same contracts without importing route modules.

Use this package for plan, subscription, grant, usage, payment, invoice, and
rate-limit contracts. Keep domain-specific resource meaning opaque: Legal may
consume an entitlement, but Billing Entitlements should not learn Legal workflow fields.
"""
