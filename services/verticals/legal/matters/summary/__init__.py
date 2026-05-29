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

Problem 5 risk map:
- Solved: the brief is generated on initial import and refreshed later only by
  user intent. Court refresh marks source status; it does not auto-spend LLM
  tokens or silently rewrite the lawyer's brief.
- Solved: refresh is delta-aware but returns a complete brief. The prior summary
  remains the mental-model anchor, source-ledger deltas explain why anything
  should change, and research is reused unless explicitly refreshed.
- Remaining risk: the LLM can still over-rewrite stable sections, underreact to
  major deltas, or produce weak `brief_change_summary` metadata.
- Corpus can help build golden evals: previous summary plus source delta plus
  expected refreshed behavior. Use those evals to tune the MCP tool prompt,
  packet evidence selection, and source-ledger classification.
- Corpus cannot fully remove LLM judgment risk. Keep outputs source-checkable,
  preserve manual verification copy, and fail runs rather than storing partial
  research as a completed brief.
"""
