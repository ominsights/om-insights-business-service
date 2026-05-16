"""Vertical outbound adapter packages.

Provider APIs that only make sense for one domain live under
`adapters.verticals.{domain}`. Core services should not import these directly;
vertical containers wire them into vertical services.
"""
