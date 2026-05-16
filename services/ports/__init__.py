"""Typed service-boundary ports.

Ports are tiny Protocol contracts that document how one bounded area may call
another without importing its concrete service class. They are intentionally
split by direction:

- `inbound/`: contracts a domain exposes for another domain to call.
- `outbound/`: contracts a domain needs from core/platform collaborators.

Keep business logic in services. Keep these files boring and stable.
"""
