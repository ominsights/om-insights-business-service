"""Internal workflow slices for Legal readiness packets.

Readiness answers the lawyer's practical question: "what should I know and do
before the next hearing?" It is source-backed, conservative, and designed to be
auditable.

Folder map:
- `context`: normalized packet input context.
- `sources` and `source_refs`: source coverage and citation references.
- `sections` and `document_sections`: deterministic packet section builders.
- `ai_merge`: optional AI augmentation merge with guardrails.
- `warnings`: missing-input and trust-state warnings.
- `assembly`: final packet orchestration.

Matter CRUD/import logic belongs in `matters`; this package only builds the
readiness output from already-scoped matter context.

Production support map:
- The readiness packet document is the audit artifact; the
  `readiness_packet_created` structured log is the live support breadcrumb.
- Source-backed court state hints such as `court_stage` and `current_purpose`
  may influence warnings when present, but they are not promoted into UI facts
  unless the trusted facts contract deliberately adds them.
- If lawyers report missed preparation risk, first inspect packet warnings,
  source coverage, source refs, and the readiness structured log. Then add a
  narrow source-backed rule or corpus fixture here. Do not infer new readiness
  warnings from generic status text alone.
"""
