"""Billing and Billing Entitlements API package.

This package is the HTTP doorway for plan, checkout, webhook, usage, and
entitlement surfaces. The route files should read like a receipt counter: parse
the request, authenticate the business/user, call Billing Entitlements services, and
return the established response envelope.

Business rules live in `services.billing_entitlements`, persistence in
`repositories.billing_entitlements`, models in `models.billing_entitlements`, and Razorpay or
other provider transport in `adapters.payments`.
"""
