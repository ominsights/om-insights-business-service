"""Plan catalog repositories.

This package owns persisted plan definitions and should stay free of usage,
payment, or subscription lifecycle concerns.
"""

from repositories.billing_entitlements.plans.plan_config_repository import PlanConfigRepository

__all__ = ["PlanConfigRepository"]
