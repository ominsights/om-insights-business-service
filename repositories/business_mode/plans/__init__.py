"""Plan catalog repositories.

This package owns persisted plan definitions and should stay free of usage,
payment, or subscription lifecycle concerns.
"""

from repositories.business_mode.plans.plan_config_repository import PlanConfigRepository

__all__ = ["PlanConfigRepository"]
