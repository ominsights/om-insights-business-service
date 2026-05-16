"""Business Mode MongoDB repositories.

Repository code owns collection names and query semantics; FastAPI routes should
reach this package only through services wired by the main container.

Use this package for subscriptions, plans, grants, usage, rate limits, invoices,
and payment records. Entitlement decisions belong in services; durable lookup
and mutation shapes belong here.
"""
