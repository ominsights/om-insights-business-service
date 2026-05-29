"""CE-backed Legal matter AI summary workflow package.

This package is the Legal service workflow layer for imported-matter AI
summaries. It belongs under `services.verticals.legal.matters` because it makes
Legal product decisions: when a durable summary run is created, when older
summaries become stale, how an imported matter is reduced into a CE-safe brief,
and how CE output is accepted or failed.

Ownership map:
* request/ records durable intent and request-side status/research policies.
* worker/ validates worker messages, reloads sources, calls CE, and persists
  terminal status.
* ce/ is the narrow Context Engine boundary for this use case.
* display/ projects the latest durable brief and refresh status for the API.
* intelligence_packet/ shapes Legal sources into a compact CE payload.
* host_contract.py documents the facade attributes and sibling helpers supplied
  by `LegalMatterService`.

Persistence stays in `repositories.verticals.legal.matters.summary`; this
package uses that repository but does not own MongoDB query shapes.
"""
