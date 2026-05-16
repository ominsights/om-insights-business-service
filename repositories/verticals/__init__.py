"""Vertical repository packages.

Domain-specific Mongo collections live under `repositories.verticals.{domain}`.
The core repository package stays generic; Legal matter data, future CA filings,
or Medical records should not leak into core repositories.
"""
