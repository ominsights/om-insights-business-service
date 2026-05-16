"""Business Mode services.

This package owns billing, entitlement, usage, rate-limit, and subscription
business rules. Keep HTTP concerns in `api/v1/billing` and persistence concerns
in `repositories/business_mode`.

Think of it as the plan ledger and gatekeeper. It can answer "is this action
allowed and should usage be recorded?" but it should not learn Legal matter
workflow details or UI route names.
"""
