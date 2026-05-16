"""Business profile repositories.

Business profile persistence stores the tenant's core account record: domain,
status, contact, and operational profile fields. Billing/plan state belongs in
`repositories.business_mode`, not here.
"""

from repositories.business_profile.business_repository import BusinessRepository

__all__ = ["BusinessRepository"]
