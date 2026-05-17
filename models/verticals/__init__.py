"""Vertical Pydantic model packages.

Domain-specific API and persistence contracts live under
`models.verticals.{domain}`. The agnostic model packages stay generic, so adding
CA, Medical, or another domain should add a sibling package instead of leaking
new fields into `models.business_profile` or `models.core`.
"""
