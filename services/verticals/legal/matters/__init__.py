"""Internal workflow slices for the Legal matter facade.

New matter-specific product behavior belongs in a focused module here instead
of expanding `services.verticals.legal.matter_service`.

This folder is intentionally deeper than the rest of the codebase because it
replaced a 4000-line matter god file. The tradeoff is worth it only because this
file gives the map:
- `support`: typed dependency bundles for the facade and mixins.
- `lifecycle`: matter CRUD, archive/delete, scope/detail, and dashboard summary.
- `court_records`: provider preview, confirm, refresh, and change-signal review.
- `timeline`: hearing outcomes, timeline events, obligations, and proof links.
- `ai_extraction`: CE-backed obligation extraction, prompts, candidates, run
  state, and validation.
- `summary`: CE-backed matter AI summary request, worker processing, and durable
  Legal-owned summary storage.
- `readiness_context`: deterministic matter context handed to readiness packets.

Callers should still enter through `LegalMatterService`. These modules are
internal editing homes, not new public service APIs.
"""
