# India Legal Vertical Matter Readiness Implementation Plan

Version: 2.0
Last updated: 2026-05-03
Status: Pre-beta build plan. Phase 0 provider/import scaffolding is partially implemented; the next work is cross-service beta readiness.
Audience: OmInsights product, engineering, and beta execution
Primary repo anchor: `om-insights-business-service`
Cross-service scope: UI, Business Service, Context Engine, MCP Server, File Processing

## 1. What This Plan Is

This is the implementation plan for the first India Legal vertical product that should be shown to lawyers:

> Paste a CNR. Link key documents. See what changed, what is pending, what is untrusted, and what must be reviewed before the next hearing.

The goal is not to build a broad legal operating system before validation. The goal is to build a narrow, high-trust matter readiness product for litigation-heavy solo advocates and small chambers.

This plan replaces the older backend-only Phase 0 plan. The old provider-proof work remains useful, but it is no longer sufficient. The product only becomes defensible when provider data, uploaded documents, AI extraction, lawyer review, and matter history compound into a verified matter readiness graph.

## 2. Source Anchors

Internal sources already reviewed:

- `Om_docs/LEGAL_VERTICAL_MATTER_READINESS_STRATEGY.md`
- `.ai-playbooks/bs-playbook.md`
- `.ai-playbooks/bs-vertical-depth-lld.md`
- `.ai-playbooks/ui-playbook.md`
- `.ai-playbooks/ui-vertical-depth-lld.md`
- `.kiro/steering/context-engine.md`
- Context Engine README
- MCP Server README
- File Processing README

External anchors checked on 2026-05-03:

- eCourts/NJDG is the official public court data backbone for pending and disposed Indian case data: `https://ecommitteesci.gov.in/service/national-judicial-data-grid/`
- Department of Justice NJDG overview: `https://www.doj.gov.in/the-national-judicial-data-grid-njdg`
- Indian Kanoon API exposes search, document, original document, document fragment, and metadata endpoints: `https://api.indiankanoon.org/documentation/`
- Indian Kanoon API pricing is usage based, including search, document, document fragment, and metadata calls: `https://api.indiankanoon.org/pricing/`
- Legal AI cannot rely on RAG alone; even legal AI research systems can hallucinate or misground answers. This supports our source-linked, review-first design: `https://hai.stanford.edu/news/ai-trial-legal-models-hallucinate-1-out-6-or-more-benchmarking-queries`

## 3. Current Reality

### Already Real

Business Service:

- Legal vertical route boundary exists under `api/verticals/legal/`.
- Matter CRUD exists through `/v1/businesses/me/verticals/legal/matters`.
- eCourtsIndia and Indian Kanoon adapter package exists under `api/verticals/legal/adapters/`.
- Provider proof endpoints exist for eCourtsIndia and Indian Kanoon.
- CNR preview and confirm flow exists.
- Import snapshots exist.
- Imported timeline events, candidate obligations, and change signals are persisted.
- Provider credentials are configured through settings, not committed source.

Admin Portal UI:

- Legal vertical list and detail screens exist.
- CNR import preview and confirm flow exists.
- Matter detail loads timeline, obligations, and change signals.
- Matter document linking exists through existing project/document data.

Platform:

- File Processing parses, chunks, embeds, and persists uploaded documents.
- Context Engine owns memory, prompt assembly, tool orchestration, KB application, and post-LLM persistence.
- MCP Server owns tool definitions and tool execution, including native and template tools.
- Business Service already proxies AI query paths and owns vertical data.

### Not Beta-Ready Yet

The current implementation is still closer to a good technical proof than a must-use lawyer workflow. Before beta, we still need:

- Source inspection for raw provider snapshots and normalized fields.
- Review workflows for obligations and change signals.
- A source-linked "Prepare for next hearing" readiness packet.
- Matter-scoped Ask AI that uses matter data, linked documents, and optionally authorities.
- File Processing/document search paths scoped to linked matter documents.
- Per-lawyer beta capture instrumentation.
- Explicit beta data deletion and retention behavior.
- Performance budgets for import and readiness generation.
- Tenant isolation and no-context-bleed verification.

## 4. Product Thesis And Moat

### The Commodity Layer

These are useful but not a moat:

- CNR import by itself.
- Case timeline display by itself.
- Raw legal research search by itself.
- Generic document chat by itself.
- AI summaries without source inspection and review.

Any LegalTech product can add these if it has provider access and enough engineering time.

### The Defensible Layer

The moat we are trying to create is a private, reviewed, matter-level intelligence graph:

- Court events from eCourtsIndia.
- Orders and provider snapshots.
- Lawyer-uploaded pleadings, notices, evidence, correspondence, and notes.
- Candidate obligations extracted by AI but reviewed by the lawyer.
- Change signals between refreshes.
- Readiness packets generated repeatedly for real hearings.
- Lawyer corrections, dismissals, and confirmations.
- Matter-scoped memory and firm-specific playbooks over time.

The defensible behavior is not "ask AI about law." It is:

> OmInsights remembers what happened in my matters, what I already reviewed, what changed since last time, and what I should not trust yet.

If we build this correctly, switching away becomes painful because the product holds the reviewed operational memory of the lawyer's active litigation practice.

## 5. Service Ownership Rules

These are implementation laws for this vertical.

| Service | Owns | Must Not Own |
| --- | --- | --- |
| Admin Portal UI | Legal user flows, matter screens, source drawers, review controls, readiness packet display | Direct CE/MCP calls, provider tokens, duplicated backend rules |
| Business Service | Legal vertical APIs, auth, tenant scope, provider adapters, matter/timeline/obligation/change/readiness persistence, beta capture | Prompt assembly, LLM orchestration, document parsing |
| Context Engine | Legal reasoning workflows, source-grounded synthesis, tool selection, KB/memory use, typed AI result envelopes | Provider API credentials, legal data persistence, UI contracts |
| MCP Server | Tool definitions and execution for document search, matter context lookup, legal authority search, and analysis tools | Long-lived legal state mutation, direct UI contracts |
| File Processing | Parse/chunk/embed uploaded documents and persist searchable chunks | Legal reasoning, obligation decisions, matter workflow state |

## 6. Target Beta User Flow

The first lawyer experience must be this tight:

1. Register and select the Legal domain.
2. See "Import from CNR" as the first prominent action.
3. Paste one CNR.
4. See a preview in normal provider latency, target under 10 seconds.
5. Inspect the provider source and warnings before confirming.
6. Confirm import and land on a populated matter detail page.
7. Link key uploaded documents to the matter.
8. Review imported timeline, candidate obligations, and change signals.
9. Click "Prepare for next hearing."
10. See useful deterministic matter facts within 5 seconds and the full packet target under 15 seconds for normal beta-size matters.
11. Copy/export the packet and inspect every source-backed AI claim.

If the lawyer cannot reach a useful populated matter detail page in under 5 minutes, onboarding is too slow.

## 7. Beta Scope

### Must Include Before Lawyer Demos

- CNR import preview and confirm.
- Matter detail page with canonical fields.
- Provider source inspection and stale-data warnings.
- Timeline generated from imported court data.
- Candidate obligation ledger with explicit unreviewed state.
- Review, verify, dismiss, and edit obligation actions.
- Change signal list after import or refresh.
- Linked document selection from existing project documents.
- Matter-scoped readiness packet.
- Copy/export readiness packet.
- Per-lawyer beta capture.
- Delete beta matter data on request.

### Must Not Include Before Beta

- Full legal OS.
- Billing and invoicing.
- Client portal.
- WhatsApp automation.
- Autonomous background refresh at scale.
- Drafting marketplace.
- Mobile app.
- All-practice templates.
- Unreviewed AI actions presented as lawyer-approved.

## 8. Phase 0: Provider Proof And Current Scaffolding

Status: Partially implemented.

Purpose:

- Keep eCourtsIndia and Indian Kanoon separated.
- Preserve provider-neutral contracts.
- Validate real provider payloads before expanding UX.

Business Service files:

```text
api/verticals/legal/
  adapters/
    contracts.py
    exceptions.py
    ecourts_india_adapter.py
    indian_kanoon_adapter.py
  dependencies.py
  models.py
  repository.py
  router.py
  service.py
config/settings.py
tests/verticals/legal/
```

Existing provider split:

- `LegalCourtDataProvider` for eCourtsIndia.
- `LegalResearchProvider` for Indian Kanoon.
- eCourtsIndia supports matter import, court lifecycle, orders, cause-list-oriented data, and refresh.
- Indian Kanoon supports authority search, document retrieval, fragments, and citation-like metadata.

Remaining Phase 0 work:

- Build a small provider validation suite with representative CNRs:
  - active district matter
  - disposed district matter
  - high court matter
  - invalid CNR
  - matter with orders
  - matter with missing/partial fields
- Capture normalized payload diffs for each provider response.
- Confirm provider error mapping:
  - invalid CNR
  - provider timeout
  - rate limit
  - provider schema drift
  - missing order text
- Keep proof endpoints gated by environment flag.
- Do not expose raw provider payloads to normal users without source-inspection controls.

Exit criteria:

- Provider adapters return stable normalized models for the validation suite.
- No provider token is committed or logged.
- Proof endpoints fail safely with typed provider errors.
- Import preview and confirm are usable with real CNRs.

## 9. Phase 1: Matter Data Backbone And Trust Surface

Purpose:

Turn provider import into a trustworthy legal matter record.

### Business Service

Add or finish these persistence boundaries:

```text
vertical_legal_matters
vertical_legal_court_imports
vertical_legal_matter_timeline
vertical_legal_action_ledger
vertical_legal_change_signals
vertical_legal_readiness_packets
vertical_legal_beta_events
```

Required endpoint set:

```text
GET    /v1/businesses/me/verticals/legal/matters
POST   /v1/businesses/me/verticals/legal/matters
GET    /v1/businesses/me/verticals/legal/matters/{matter_id}
PATCH  /v1/businesses/me/verticals/legal/matters/{matter_id}
DELETE /v1/businesses/me/verticals/legal/matters/{matter_id}

POST   /v1/businesses/me/verticals/legal/matters/import-cnr/preview
POST   /v1/businesses/me/verticals/legal/matters/import-cnr/confirm

GET    /v1/businesses/me/verticals/legal/matters/{matter_id}/timeline
GET    /v1/businesses/me/verticals/legal/matters/{matter_id}/obligations
GET    /v1/businesses/me/verticals/legal/matters/{matter_id}/change-signals
GET    /v1/businesses/me/verticals/legal/matters/{matter_id}/source-snapshot
POST   /v1/businesses/me/verticals/legal/matters/{matter_id}/documents/link
```

Data rules:

- Every legal record must include `business_id`.
- Every provider-derived record must keep `provider`, `source_ref`, `trust_state`, and `raw_snapshot_id` when available.
- Raw snapshots expire after the configured retention window, default 90 days.
- Normalized matter/timeline/action/change state remains after raw snapshot expiry.
- Raw snapshot reads require the matter to belong to the current business.
- Provider schema drift must create warnings, not silent field loss.

### Admin Portal UI

Build the trust surface:

- CNR import remains the first prominent legal action.
- Preview screen shows:
  - matter title
  - court
  - status
  - parties
  - next date
  - timeline count
  - order count
  - warnings
  - source snapshot availability
- Matter detail shows trust state badges:
  - provider_verified
  - user_verified
  - ai_inferred
  - unreviewed
  - cannot_determine
  - stale
- Add source drawer:
  - normalized field
  - provider source
  - raw provider excerpt when retained
  - import timestamp
  - warning list

### File Processing

Do not duplicate document chunks for matter linking.

The matter link should live in Business Service as `linked_document_ids`. When CE/MCP need matter-scoped retrieval, BS should pass the linked document IDs or a scoped matter context. FP continues to parse, chunk, embed, and store documents through the existing document flow.

Add only metadata support that is truly needed:

- document role selected in the UI, such as pleading, order, evidence, correspondence, note
- matter link metadata exposed through BS, not copied into chunks unless current retrieval filters require it
- document processing readiness status shown in the matter UI

### Exit Criteria

- Imported matters can be inspected against source snapshots.
- Linked documents are visible with processing state.
- No legal data can be read across businesses.
- Deleting/archive behavior is explicit and tested.
- Onboarding can be completed in under 5 minutes.

## 10. Phase 2: Obligation Ledger And Change Intelligence

Purpose:

Build the first real workflow lock-in: a lawyer-reviewed ledger of what must be done.

### Business Service

Add endpoints:

```text
PATCH /v1/businesses/me/verticals/legal/matters/{matter_id}/obligations/{obligation_id}
PATCH /v1/businesses/me/verticals/legal/matters/{matter_id}/change-signals/{change_id}
POST  /v1/businesses/me/verticals/legal/matters/{matter_id}/obligations/extract
```

Obligation record fields:

```text
obligation_id
business_id
matter_id
description
responsible_party
due_date
status
priority
source_event_id
source_order_id
source_document_id
source_ref
proof_required
proof_document_ids
confidence
trust_state
review_status
reviewed_by
reviewed_at
review_note
created_at
updated_at
```

Review states:

- `unreviewed`
- `verified`
- `edited`
- `dismissed`
- `cannot_determine`

Persistence rule:

- BS persists candidate obligations as unreviewed.
- BS persists lawyer edits and review decisions.
- BS never marks an AI-generated obligation as verified without a user action.

### Context Engine

Add a structured CE workflow for obligation extraction:

```text
legal_order_obligation_extraction
```

Input from BS:

- matter summary
- source order text or normalized order excerpt
- existing timeline events
- existing obligations
- extraction policy

Output to BS:

```json
{
  "success": true,
  "result_type": "legal_obligation_candidates",
  "candidates": [
    {
      "description": "string",
      "responsible_party": "string|null",
      "due_date": "YYYY-MM-DD|null",
      "proof_required": "string|null",
      "source_ref": "string",
      "confidence": 0.0,
      "trust_state": "ai_inferred|cannot_determine",
      "reasoning_summary": "short source-grounded reason"
    }
  ],
  "warnings": []
}
```

CE rules:

- Prefer fewer, higher-confidence obligations.
- Use `cannot_determine` aggressively when text is ambiguous.
- Return structured output only.
- Include source refs for every candidate.
- Do not write legal state directly.

Quality budget:

- At least 70 percent of extracted obligations should be accepted by the lawyer after review.
- If acceptance drops below 50 percent, reduce extraction aggressiveness.
- It is better to show three correct obligations plus ambiguity warnings than eight noisy obligations.

### MCP Server

Support CE with read-only tools:

```text
legal_matter_context
document_search
legal_document_excerpt
```

Rules:

- Legal MCP tools must require `business_id`.
- Matter tools should be read-only for beta.
- No MCP tool should mutate obligation or matter state.
- Tool definitions must be seeded with legal vertical metadata so the WorkBench catalog can display them correctly.

### Admin Portal UI

Build obligation review UX:

- Obligations tab defaults to unreviewed/open items first.
- Each obligation shows source, confidence, trust state, and review controls.
- The lawyer can verify, edit, dismiss, or mark cannot determine.
- Dismissed obligations stay auditable.
- Edited obligations preserve original AI/provider candidate in audit metadata.

### Exit Criteria

- Lawyers can review every obligation candidate.
- Review actions persist.
- The system can report acceptance rate per lawyer and per provider/order source.
- Unreviewed obligations are visually impossible to confuse with verified obligations.

## 11. Phase 3: Prepare For Next Hearing Packet

Purpose:

Create the "aha" workflow: a matter readiness packet generated from court data, linked documents, reviewed obligations, and change signals.

### Business Service

Add endpoints:

```text
POST /v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/prepare
GET  /v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/latest
GET  /v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/{packet_id}
```

BS responsibilities:

- Authorize the matter.
- Load deterministic matter data:
  - matter fields
  - linked documents
  - timeline
  - obligations
  - change signals
  - source snapshot metadata
- Return deterministic sections immediately when possible.
- Call CE for AI-generated sections.
- Persist packet result in `vertical_legal_readiness_packets`.
- Store packet source map and generation metadata.

Readiness packet data shape:

```text
packet_id
business_id
matter_id
generated_at
generated_by
status
sections[]
source_map[]
warnings[]
linked_document_ids[]
timeline_event_ids[]
obligation_ids[]
change_signal_ids[]
model_metadata
latency_ms
```

Required packet sections:

- matter facts
- next hearing status
- recent timeline changes
- open obligations
- missing proof/documents
- document readiness
- AI-generated hearing brief
- cannot-determine warnings
- source list

### Context Engine

Add a dedicated readiness workflow:

```text
legal_matter_readiness_packet
```

CE receives a scoped request from BS. It does not fetch provider data directly. It can call MCP for linked-document retrieval and optional legal authority lookup.

CE output must be structured:

```json
{
  "success": true,
  "result_type": "legal_readiness_packet",
  "sections": [
    {
      "section_key": "hearing_brief",
      "title": "Hearing brief",
      "content": "string",
      "source_refs": ["string"],
      "trust_state": "ai_inferred|cannot_determine"
    }
  ],
  "warnings": [],
  "source_map": []
}
```

CE rules:

- Use two-pass retrieval for linked documents where useful.
- Use existing rolling summaries only for conversational continuity, not as authority.
- Every substantive claim must map to a source ref or be marked as cannot determine.
- Never present an unreviewed obligation as complete.
- Never infer procedural deadlines without source text.

Generation time budget:

- Full packet target: under 15 seconds for a matter with fewer than 50 timeline events and fewer than 10 linked documents.
- Useful content target: matter facts and open obligations visible within 5 seconds.
- If full generation exceeds 15 seconds, UI must show progressive sections:
  - deterministic matter facts
  - timeline summary
  - obligations
  - AI-generated brief
  - source map
- Stable deterministic sections should be precomputed or assembled in BS when matter data changes.

### MCP Server

Add or harden tools:

```text
document_search
legal_matter_context
legal_linked_document_search
legal_authority_search
```

Tool behavior:

- `legal_linked_document_search` searches only linked matter documents.
- `legal_authority_search` uses Indian Kanoon through the approved provider path.
- If Indian Kanoon is unavailable, CE should produce a warning and still create the matter-readiness packet from private matter data.
- Authority search results are source suggestions, not legal advice.

### Admin Portal UI

Build the readiness packet screen:

- Primary action: "Prepare for next hearing."
- Show progressive loading sections.
- Show source badges and source drawer on every AI-generated section.
- Mark unreviewed items clearly.
- Support copy/export.
- Show missing document and stale data warnings before the lawyer relies on the packet.

### Exit Criteria

- A lawyer can generate a useful packet from one imported matter and linked documents.
- Packet makes unreviewed, stale, and cannot-determine information obvious.
- Packet source inspection works.
- Full generation meets latency budget for beta-sized matters or degrades progressively.

## 12. Phase 4: Matter-Scoped Ask AI And Legal Research

Purpose:

Turn the existing AI WorkBench into a matter-aware legal assistant without becoming a generic legal chatbot.

### Admin Portal UI

Add matter-scoped Ask AI entry point:

- Button on matter detail: "Ask about this matter."
- Query context is visibly scoped to the current matter.
- User can choose:
  - matter data only
  - linked documents
  - linked documents plus legal authorities
- UI must show source categories:
  - court data
  - uploaded document
  - reviewed obligation
  - Indian Kanoon authority
  - memory/summary

### Business Service

BS should call CE through the existing query/proxy path or a narrow internal query adapter.

Request envelope:

```json
{
  "business_id": "string",
  "domain": "legal",
  "matter_id": "string",
  "linked_document_ids": ["string"],
  "query": "string",
  "mode": "matter_ask_ai",
  "allowed_sources": ["matter", "documents", "authorities"],
  "trust_policy": {
    "require_source_refs": true,
    "allow_unreviewed": true,
    "mark_unreviewed": true
  }
}
```

### Context Engine

CE owns:

- prompt assembly
- tool selection
- KB application
- memory loading
- source-grounded answer generation
- response trace

CE must not hardcode legal vertical behavior in generic prompt paths. Legal behavior should be selected through domain metadata, tool metadata, and request mode.

### MCP Server

Tooling:

- Use existing `document_search` for linked documents where possible.
- Add `legal_authority_search` only after Indian Kanoon proof is stable.
- Add tool metadata for jurisdiction, source type, citation metadata, and confidence.

### Exit Criteria

- Matter Ask AI uses only the selected matter scope.
- Answers cite source refs.
- If no source supports the answer, the assistant says it cannot determine.
- Authority search is optional and degrades safely.

## 13. Phase 5: Beta Hardening, Isolation, And Observability

Purpose:

Make the product safe enough for real lawyer data.

### Data Isolation

Rules:

- Beta matter data is stored in production-shaped MongoDB collections scoped by `business_id`.
- No beta matter content is used for model training or fine-tuning.
- Document embeddings are stored in the standard document chunk store and scoped by business/document ownership.
- Deleting a beta business must delete:
  - matters
  - import snapshots
  - timeline events
  - obligations
  - change signals
  - readiness packets
  - beta capture events
  - linked uploaded documents when requested by the user
- CE session memory and summaries follow normal Redis TTL and MongoDB retention rules.
- Provider raw snapshots follow the 90-day TTL rule unless the user requests earlier deletion.

### Security And Trust Tests

Required checks:

- No cross-business matter read.
- No cross-business document retrieval.
- No cross-business CE session contamination.
- No raw provider payload leak to another user.
- No provider token in logs.
- No silent vector fallback for matter readiness.
- No truncated JSON accepted as a valid packet.
- Invalid CNR flow is understandable and recoverable.

### Observability

Log events:

- import preview started/completed/failed
- import confirmed
- source snapshot opened
- obligation extracted
- obligation reviewed
- change signal reviewed
- readiness packet requested
- readiness packet completed/failed
- packet copied/exported
- matter Ask AI query

Track:

- provider latency
- CE latency
- MCP tool latency
- packet generation latency
- token cost
- Indian Kanoon/eCourtsIndia API cost
- obligation acceptance rate
- packet repeat usage
- CNR import success rate

### Per-Lawyer Beta Capture

Capture for each beta lawyer:

- practice area
- court types
- active matter count
- current tools
- CNRs provided
- import success rate
- documents uploaded per matter
- readiness packets generated
- time saved per hearing, self-reported
- missed actions caught, with specific examples
- trust objections
- feature requests
- willingness to pay and conditions
- peer recommendation answer: yes, no, or conditional

### Exit Criteria

- Beta data can be deleted on request.
- Product logs can explain every failed readiness packet.
- Product metrics can distinguish curiosity from retained workflow use.
- No high-risk tenant isolation issue remains open.

## 14. Phase 6: Beta Launch Gate

Only go to lawyers when this checklist passes.

### Product Gate

- One CNR import can be completed in under 5 minutes end to end.
- Imported court data can be inspected against source.
- Timeline is useful and ordered.
- Obligations are explicitly unreviewed until reviewed.
- Readiness packet can be generated, inspected, copied/exported.
- Missing data is visible, not hidden.
- Linked documents are searched only within the matter scope.
- The system can say cannot determine without sounding broken.

### Engineering Gate

- BS legal tests pass.
- UI production build passes after UI changes.
- CE structured output tests pass for legal readiness and obligation extraction.
- MCP legal tool tests pass.
- FP document readiness is visible in legal matter UI.
- Provider fallback/error states are tested.
- No known context bleed.

### Beta Gate

- 5 lawyers import at least 10 matters each.
- At least 70 percent of imported fields are accepted without manual correction.
- At least 70 percent of extracted obligations are accepted, edited, or considered useful after review.
- At least 10 hearing packet tests are completed.
- In at least 5 hearing packet tests, the lawyer reports 20+ minutes saved or one real risk caught.
- At least 3 lawyers return 3+ times in a week.
- At least 2 lawyers give a conditional or explicit willingness-to-pay signal.

## 15. Service-by-Service Build Order

### Milestone A: Finish Provider And Source Trust

Business Service:

- Finish source snapshot endpoint.
- Add snapshot redaction/safe raw excerpt behavior.
- Add indexes for `business_id`, `matter_id`, `cnr_number`, `raw_snapshot_id`, and TTL expiration.
- Add provider validation tests.

UI:

- Add source drawer and warning display.
- Tighten CNR preview UX.
- Make trust badges visible on list and detail.

MCP/CE/FP:

- No major change yet.

### Milestone B: Obligation Review Loop

Business Service:

- Add obligation update/review endpoints.
- Add review audit metadata.
- Add acceptance-rate beta events.

CE:

- Add structured obligation extraction workflow.

MCP:

- Add read-only matter/document tools needed by CE.

UI:

- Build obligation review controls.
- Show unreviewed, edited, dismissed, and verified states.

### Milestone C: Readiness Packet

Business Service:

- Add packet generation endpoints.
- Assemble deterministic packet sections.
- Persist packets and source maps.
- Call CE for AI sections.

CE:

- Add `legal_matter_readiness_packet` workflow.
- Enforce source refs and cannot-determine output.

MCP:

- Harden linked-document search.
- Add authority search only if provider proof is stable.

UI:

- Add "Prepare for next hearing."
- Add progressive packet screen.
- Add source inspection and copy/export.

FP:

- Surface document processing readiness in the legal matter detail.

### Milestone D: Matter Ask AI

Business Service:

- Add matter-scoped query envelope.
- Pass allowed sources and linked document IDs to CE.

CE:

- Route matter-scoped Ask AI through metadata, not hardcoded legal branches.
- Include source category in response trace.

MCP:

- Seed legal tool metadata.
- Add `legal_authority_search` if ready.

UI:

- Add matter-scoped Ask AI entry point and source filters.

### Milestone E: Beta Ops And Learning

Business Service:

- Add beta capture endpoint/events.
- Add beta deletion flow.
- Add provider cost tracking.

UI:

- Add low-friction beta feedback capture.
- Add trust objection capture after readiness packet.

CE/MCP/FP:

- Add observability fields to traces and execution logs.
- Make failures visible to BS/UI.

## 16. Technical Contracts

### Provider Trust State

Allowed values:

```text
provider_verified
user_verified
ai_inferred
unreviewed
cannot_determine
stale
```

Rules:

- Provider-derived facts start as `provider_verified` only when source data is clear.
- AI-created obligations start as `unreviewed` or `ai_inferred`.
- User edits can create `user_verified`.
- Ambiguous fields must use `cannot_determine`.
- Old provider data after a refresh gap must use `stale`.

### Readiness Section Contract

```json
{
  "section_key": "open_obligations",
  "title": "Open obligations",
  "content": "string",
  "items": [],
  "source_refs": [],
  "trust_state": "provider_verified|user_verified|ai_inferred|unreviewed|cannot_determine|stale",
  "warnings": []
}
```

### Source Map Contract

```json
{
  "source_ref": "ecourts:order:123",
  "source_type": "court_order|timeline_event|uploaded_document|obligation|authority",
  "provider": "ecourts_india|indian_kanoon|ominsights",
  "title": "string",
  "document_id": "string|null",
  "snapshot_id": "string|null",
  "retained_until": "datetime|null",
  "excerpt": "string|null"
}
```

### Beta Event Contract

```json
{
  "event_type": "readiness_packet_generated",
  "business_id": "string",
  "user_id": "string",
  "matter_id": "string|null",
  "metadata": {},
  "created_at": "datetime"
}
```

## 17. Failure And Degradation Behavior

Provider unavailable:

- Import preview fails with typed provider error.
- Existing matter remains usable.
- Readiness packet can still use stored matter data and linked documents.

Indian Kanoon unavailable:

- Matter readiness still works.
- Authority section is skipped with a warning.
- Ask AI says authority lookup is unavailable.

Linked documents not processed:

- UI shows document status.
- CE should not pretend the document was considered.
- Readiness packet includes missing/processing document warning.

No source support:

- CE returns cannot determine.
- UI shows the answer as not source-supported.

Long generation:

- UI displays deterministic sections first.
- CE AI sections can arrive later.
- Packet stores partial failure state if needed.

Provider schema drift:

- Adapter maps known fields.
- Unknown or missing fields create warnings.
- BS never silently overwrites verified user data with partial provider data.

## 18. What Creates Moat Before Lawyers See It

Build these before broad demos:

1. Source inspection.
   If a lawyer cannot see where a field came from, they will not trust the product.

2. Review ledger.
   Lawyer review decisions are the beginning of workflow lock-in.

3. Matter-scoped retrieval.
   Generic document chat is weak. Matter-bounded answers are useful.

4. Change intelligence.
   "What changed since I last looked?" is more habit-forming than "summarize this."

5. Readiness packets.
   Repeated pre-hearing preparation is the weekly workflow wedge.

6. Trust-state language.
   The product should be comfortable saying unreviewed, stale, or cannot determine.

7. Beta learning instrumentation.
   Every pilot lawyer should generate structured product evidence, not vague feedback.

Do not try to create moat through UI polish, generic AI branding, or a larger provider list. The moat is reviewed matter memory plus source-grounded workflow.

## 19. Validation Metrics

Track these as first-order product signals:

- CNR import success rate.
- Time from first login to populated matter.
- Percentage of imported fields edited.
- Number of linked documents per matter.
- Obligation acceptance rate.
- Readiness packets per active lawyer per week.
- Packet copy/export rate.
- Matter Ask AI repeat usage.
- Trust objections per packet.
- Provider/API cost per active lawyer.
- Lawyers returning 3+ sessions per week.
- Willingness-to-pay signal by segment.

Weak signal:

- Lawyer says the demo is impressive.
- Lawyer asks for many features but does not import real matters.
- Lawyer uploads documents once and does not return.

Strong signal:

- Lawyer imports active matters.
- Lawyer reviews obligations.
- Lawyer generates readiness packets before hearings.
- Lawyer catches a missed action or saves real preparation time.
- Lawyer asks to keep using it after beta.
- Lawyer is willing to pay for matter readiness, not just AI chat.

## 20. Verification Commands

Business Service:

```bash
cd /Users/yaswanthmuppala/Om_Projects/om-insights-business-service
python -m compileall api/verticals/legal
python -m pytest tests/verticals/legal -q
```

Admin Portal UI, required after UI changes:

```bash
cd /Users/yaswanthmuppala/Om_Projects/om-insights-admin-portal-ui/admin-portal
npm run build -- --configuration=production
```

Context Engine:

```bash
cd /Users/yaswanthmuppala/Om_Projects/om-insights-context-engine
python -m pytest tests -q
```

MCP Server:

```bash
cd /Users/yaswanthmuppala/Om_Projects/om-insights-mcp-servers
python -m pytest tests -q
```

File Processing:

```bash
cd /Users/yaswanthmuppala/Om_Projects/om-insights-file-processing
python -m pytest file_processor/tests -q
```

Run only the commands relevant to the service changed, except the UI production build is mandatory after UI code changes.

## 21. Implementation Status Tracker

Last updated: 2026-05-03

### Phase 0: Provider Proof — COMPLETE

- [x] eCourtsIndia adapter (CNR detail, search, refresh, orders, cause list, court structure)
- [x] Indian Kanoon adapter (search, document fetch, fragments, citations)
- [x] Provider contracts (LegalCourtDataProvider, LegalResearchProvider)
- [x] Normalized draft models (matter, timeline, orders, obligations, change signals, snapshots)
- [x] Provider error handling (timeout, rate limit, not found, bad response)
- [x] Proof endpoints (5 routes, dev-gated)
- [x] Settings for both providers
- [x] Live validation with real CNRs
- [x] Provider normalization tests
- [ ] Full validation suite with 5+ representative CNRs (active district, disposed, HC, orders, invalid)
- [ ] Provider error mapping verification (rate limit, schema drift)

### Phase 1: Matter Data Backbone — IN PROGRESS

Core backbone (done):
- [x] CNR import preview endpoint
- [x] CNR import confirm endpoint with snapshot traceability
- [x] Raw snapshot storage with 90-day TTL (vertical_legal_court_imports)
- [x] Timeline collection (vertical_legal_matter_timeline)
- [x] Obligation/action ledger collection (vertical_legal_action_ledger)
- [x] Change signals collection (vertical_legal_change_signals)
- [x] Matter CRUD (list, create, get, update, delete)
- [x] Obligation accept/dismiss review flow
- [x] Change signal badges on matter list
- [x] Changed-matters-first sort
- [x] UI: Import from CNR preview/confirm
- [x] UI: Matter detail with Overview/Timeline/Obligations tabs
- [x] UI: Trust state badges
- [x] Import service regression tests
- [x] Confirm idempotency enforced
- [x] Document linking via matter update flow

Demo-readiness gap (remaining before lawyer demo):
- [x] Source snapshot read endpoint (GET /matters/{id}/source-snapshot)
- [x] Source inspection drawer in UI (from Import Audit card)
- [x] Explicit document linking endpoint (POST /matters/{id}/documents/link)
- [x] Import preview warnings tightened to Found / Missing / Needs review
- [ ] Beta data deletion flow

### Phase 2: Obligation Ledger Deep + CE Extraction — NOT STARTED

- [ ] CE structured obligation extraction workflow (legal_order_obligation_extraction)
- [ ] MCP read-only matter/document tools
- [ ] Obligation extraction from order text via CE
- [ ] Obligation edit with audit trail (original preserved)
- [ ] Acceptance rate tracking per lawyer/source
- [ ] cannot_determine review state in UI

### Phase 3: Prepare for Next Hearing — NOT STARTED

- [ ] Readiness packet generation endpoint
- [ ] Readiness packet persistence (vertical_legal_readiness_packets)
- [ ] CE legal_matter_readiness_packet workflow
- [ ] Progressive loading UI (deterministic sections first, AI sections after)
- [ ] Source map per packet section
- [ ] Copy/export readiness packet
- [ ] Generation time budget enforcement (<15s target)

### Phase 4: Matter-Scoped Ask AI — NOT STARTED

- [ ] Ask about this matter entry point on matter detail
- [ ] Matter-scoped query envelope through BS to CE
- [ ] Source category display (court data vs document vs authority)
- [ ] Indian Kanoon authority search integration in CE/MCP

### Phase 5: Beta Hardening — NOT STARTED

- [ ] Cross-business isolation verification
- [ ] Beta capture events
- [ ] Beta deletion flow
- [ ] Provider cost tracking
- [ ] Per-lawyer beta capture template
- [ ] Trust/privacy notice

### Phase 6: Beta Launch Gate — NOT STARTED

- [ ] 5 lawyers import at least 10 matters each
- [ ] 70% import field acceptance
- [ ] 70% obligation acceptance
- [ ] 10 hearing packet tests
- [ ] 3 lawyers returning 3+ times/week
- [ ] 2+ willingness-to-pay signals

## 22. Final Build Recommendation

Build in this order:

1. Source trust and snapshot inspection.
2. Obligation review loop.
3. Readiness packet.
4. Matter-scoped Ask AI.
5. Indian Kanoon authority augmentation.
6. Beta instrumentation and deletion flow.

The product should not go to lawyers as "AI for legal documents." It should go to lawyers as:

> A pre-hearing matter readiness system that imports court status, links your documents, identifies unreviewed obligations, shows what changed, and produces a source-checkable packet before the next date.

That is the narrow wedge with the best chance to become a must-pay workflow.
