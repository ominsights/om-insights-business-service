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
"""
