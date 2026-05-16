"""Business Service vertical API route modules.

Keep this package HTTP-only. Domain services live under `services/verticals`,
repositories under `repositories/verticals`, schemas under `models/verticals`,
and provider adapters under `adapters/verticals`.

This is the side door for domain-specific depth. The agnostic core mounts one
vertical aggregator, and each domain package owns its own HTTP shell under
`api.verticals.{domain}`. If a new domain needs routes, add a sibling package
such as `legal`, `ca`, or `medical` and mount it through the vertical router.
"""
