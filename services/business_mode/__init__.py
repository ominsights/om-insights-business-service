"""Billing and entitlement services.

The package path is still `business_mode` for compatibility with existing
imports and MongoDB collection names, but the bounded area should be read as:
plans, entitlements, subscriptions, metering/resource counts, and payments.

New code should talk to this area through the owner-local container, ports, or
route dependencies. Do not add Legal, KB, document, or MCP workflow knowledge
here; owning domains push resource counts and this area enforces generic plan
rules.
"""
