"""Billing and Business Mode API package.

This package is the HTTP doorway for plan, checkout, webhook, usage, and
entitlement surfaces. The route files should read like a receipt counter: parse
the request, authenticate the business/user, call Business Mode services, and
return the established response envelope.

Business rules live in `services.business_mode`, persistence in
`repositories.business_mode`, models in `models.business_mode`, and Razorpay or
other provider transport in `adapters.payments`.
"""
