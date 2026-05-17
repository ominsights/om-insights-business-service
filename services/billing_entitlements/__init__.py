"""Billing and entitlement services.

This bounded area owns plans, entitlement decisions, subscriptions,
metering/resource counts, and payment workflows. The name is deliberately
longer than "billing" so future agents do not hide entitlement or quota logic
inside unrelated business-profile code.

New code should talk to this area through the owner-local container, ports, or
route dependencies. Do not add Legal, KB, document, or MCP workflow knowledge
here; owning domains push resource counts and this area enforces generic plan
rules.
"""
