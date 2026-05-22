"""CE-backed Legal matter AI summary workflow package.

This package is the Legal service workflow layer for imported-matter AI
summaries. It belongs under `services.verticals.legal.matters` because it makes
Legal product decisions: when a durable summary run is created, when older
summaries become stale, how an imported matter is reduced into a CE-safe brief,
and how CE output is accepted or failed.

Ownership map:
* request_workflow.py records durable intent and decides whether to enqueue.
* queue_dispatch.py converts a durable summary row into an SQS worker message.
* worker_workflow.py validates the worker message, reloads current source data,
  calls CE, and persists terminal status.
* ce_request.py and ce_response.py are the narrow CE boundary for this use case.
* matter_brief.py shapes Legal import data into a compact prompt payload.
* host_contract.py documents the facade attributes and sibling helpers supplied
  by `LegalMatterService`.

Persistence stays in `repositories.verticals.legal.matters.summary`; this
package uses that repository but does not own MongoDB query shapes.
"""
