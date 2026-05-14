# India Legal Vertical Matter Readiness Implementation Plan

Version: 2.12
Last updated: 2026-05-12
Status: Pre-paid-beta execution plan. Phase 0, Phase 1, Layer 1 Court Truth hardening, provider status/readiness display hardening, source-backed Legal case lifecycle guardrails, Pre-Phase-3 readiness inputs, and the Layer 2 Legal obligation extraction golden path are built; Phase 2.5 Business Mode and the local/test-mode Payment Architecture Gate foundation are implemented; browser gates for Legal Matter workflows and linked-order obligation extraction have passed. Obligation Intelligence V1 is now implemented: the existing CE/MCP extraction call receives bounded timeline context and party-role guidance, returns optional advisory fields, and BS persists only validated lawyer-action candidates with provenance while rejecting disposition facts. Readiness Augmentation V1 is implemented locally as deterministic-first packet generation plus source-scoped AI sections (`last_order_summary`, `next_hearing_preparation`, `missing_untrusted_inputs`) through BS -> CE -> MCP with BS validation and provenance. The Preparation tab now renders a brief-first confidence page by default, with the full readiness packet preserved as a collapsed audit layer and WhatsApp-ready copy. Pre-Phase-4 trust guardrails now reject pure disposition facts as obligations, keep terminal matters out of active no-date copy, label next-date source, sort visible warnings by severity, surface stale active/past-date states, and let lawyer notes reopen stale stayed/disposed lifecycle when they record restoration, relisting, or stay-vacated evidence. Post-write freshness is hardened so Legal mutation responses return detail-grade matter lifecycle/counts and the UI updates selected/list state without waiting for reload. Local verification passed for the BS legal/business suites, MCP template/tool contracts, configured MCP seed/cache activation, Python compile checks, and Angular production build. The active configured MCP database has been reseeded from `.env` and the local MCP cache invalidated; any separate ECS/remote MCP runtime still needs process/cache refresh and browser QA during release. Live eCourts credential certification, real Razorpay test-mode E2E, async extraction scaling, full team RBAC, target Atlas index/grant seeding, target-environment browser QA for readiness augmentation, and beta operations remain before paid beta.
Audience: OmInsights product, engineering, and beta execution
Primary repo anchor: `om-insights-business-service`
Cross-service scope: UI, Business Service, Context Engine, MCP Server, File Processing

## 1. What This Plan Is

This is the implementation plan for the first India Legal vertical product that should be shown to lawyers:

> Paste a CNR. Link key uploaded documents. See what changed, what is pending, what is untrusted, and what must be reviewed before the next hearing.

The goal is not to build a broad legal operating system before validation. The goal is to build a narrow, high-trust matter readiness product for litigation-heavy solo advocates and small chambers.

This plan replaces the older backend-only Phase 0 plan. The old provider-proof work remains useful, but it is no longer sufficient. The product only becomes defensible when provider data, uploaded documents, AI extraction, lawyer review, and matter history compound into a verified matter readiness graph.

Cost guard: eCourtsIndia Order + AI / order text is a premium, paid, provider-owned AI path and must not be part of default import, refresh, readiness, or demo flows. The default product path is provider order metadata -> lawyer uploads/links the order PDF -> File Processing/CE/MCP analyze OmInsights-owned document chunks.

## 1.1 Current Product Spine

For product and agent planning, do not describe the next work as scattered features. Treat each item as a readiness input that feeds the next-hearing packet.

```text
Paste CNR -> inspect source -> save matter -> check updates ->
link key documents -> review obligations -> capture hearing notes ->
prepare for next hearing -> use Business Mode guardrails before CE-heavy augmentation.
```

Lawyer-facing positioning:

> OmInsights is the smart court clerk that already checked what changed, what is pending, what is missing, and what still needs your review before hearing.

Current build spine:

| Order | Item | Status | Why it matters |
| --- | --- | --- | --- |
| 0 | Provider contracts and proof | Locked | eCourtsIndia and Indian Kanoon stay separated behind provider-neutral contracts. |
| 1 | CNR import with source inspection | Locked | Turns blank matter creation into a trusted provider-backed matter record. |
| 2 | Manual check for updates | Built | Keeps matter state fresh enough for readiness without costly background polling. |
| 3 | Document role tagging | Built | Lets readiness distinguish pleadings, uploaded orders, evidence, correspondence, and notes. |
| 4 | Obligation proof-document linking | Built | Lets readiness say which court directions are unproven or verified. |
| 5 | Post-hearing quick capture | Built | Captures the freshest lawyer memory before eCourts updates arrive. |
| 6 | Deterministic readiness packet | Built, enrich before beta | Produces useful readiness without CE or LLM dependency; gets stronger as inputs land. |
| 7 | Business Mode and RBAC-ready access | Built foundation; explicit team RBAC later | Makes usage, plans, actor scope, rate limits, and future chamber collaboration safe before expensive AI expansion. |
| 8 | Payment Architecture Gate | Built in local/test-mode foundation; live provider E2E still required | Keeps paid activation webhook-owned and money-safe before live Razorpay keys or paid beta. |
| 9 | Browser QA reliability gate | Passed controlled local gate | Proves the Legal Matter workflow is usable enough for CE augmentation without hiding broken matter/data paths. |
| 10 | CE obligation extraction from linked orders | Built golden path; intelligence polish active | Makes the obligation ledger smarter while BS remains the source-of-truth gate. Lawyer-action headlines, advisory urgency/relevance fields, and disposition-fact rejection are in place. |
| 11 | Readiness Augmentation V1 | Built locally; runtime/browser certification pending | Adds source-scoped AI sections after deterministic truth is already visible; Preparation defaults to a 30-second confidence brief with full packet detail collapsed. |
| 12 | Source-backed matter lifecycle | Built locally; target QA pending | Prevents disposed/stayed/abated/transferred matters from being shown as pending or sent to CE with the wrong active-hearing premise. |

Layer-later ideas that should not complicate the first beta story: morning brief dashboard, limitation-risk indicator, related-matter detection, client summaries, broad Ask AI, WhatsApp automation, and full daily-desk workflows.

## 1.2 Current Sign-Off Snapshot

As of 2026-05-12, treat the product as ready to move from Readiness Augmentation V1 implementation into target-environment browser/prod certification and export/share hardening, not ready for live paid beta.

Built and browser-proven:

- Controlled CNR preview, import, and confirm from the Legal Matter UI.
- Duplicate CNR import UX with clear "already in your matters" behavior.
- Manual provider refresh with changed court data, material change signals, duplicate-prevention on repeated refresh, and no false court-update banner for status aliases/provider diagnostics.
- Cross-business direct URL isolation for tested legal matter routes.
- Status transitions through the edit UI.
- Network-loss recovery that keeps the user on the same matter route and shows retryable errors.
- Concurrent edit behavior with last-write-wins and no partial corruption.
- Long, special-character, and Devanagari matter content rendering as text without layout or script execution issues.

Test-proven in backend/MCP/UI verification:

- Business Service full test suite: 462 passed, including provider normalization, readiness display shaping, source-backed lifecycle guardrails, scoped record Ask, post-write matter freshness, change-signal reviewability policy, plan/payment, legal vertical coverage, extraction idempotency, and Readiness Augmentation V1 contracts.
- CE full test suite: 160 passed, including scoped record retrieval-query handling, multi-document grounding prompt context, and empty-search evidence guardrails.
- MCP full test suite: 87 passed for scoped document/template extraction, document search, readiness/obligation tool contracts, and template executor paths.
- Configured MCP seed activation verified: loading `om-insights-mcp-servers/.env`, `python3 -m scripts.seed_tools` updated `legal_order_obligation_extraction`, `legal_readiness_augmentation`, and the other seeded tools in the active `mcp-server.tools` catalog; `/internal/cache/invalidate-tools?business_id=system-seed` refreshed the running MCP registry cache on the configured local MCP port. Any separate ECS/remote MCP runtime still needs process/cache refresh during that environment's release.
- Angular production build passes for Admin Portal; current style-budget warnings remain in existing large stylesheets.
- All 5 plans enforce their published limits.
- Best-valid-access-wins resolves correctly across grants and subscriptions.
- Annual checkout, fake/test webhook activation, duplicate webhook, failed first charge, amount/currency mismatch, downgrade safety, renewal restoration, and payment/invoice isolation are covered in local/test-mode QA.
- Browser QA proved linked order PDF extraction through BS -> CE -> MCP, AI candidate review, no duplicate candidate growth on repeated extraction, and the transition from "needs lawyer review" to confirmed obligation.
- Obligation Intelligence V1 is code/test verified: extraction context now includes capped timeline descriptions and party-role guidance, MCP schema/prompt accepts advisory judgment fields, BS rejects non-obligations and downgrades likely duplicates, lawyer_action is capped consistently at 80 chars with word-boundary trimming, and obligation cards render lawyer-action headlines with compact urgency/repeated/costs/opponent-side signals.
- Follow-up Phase 2 plan cleanup verified: dismissed candidates are restorable, readiness shows the beta false-negative prompt, extraction output includes `coverage_estimate`, and UI copy avoids implying complete extraction.
- Readiness Augmentation V1 code path is locally verified: BS builds bounded `MatterReadinessContext`, CE structured extraction uses `legal_readiness_augmentation`, MCP output schema limits the result to three source-cited sections, BS rejects/downgrades invalid sections, UI shows deterministic content before AI enrichment, Preparation is a separate matter-detail tab, the tab now defaults to a calm brief-first confidence page with max-three actionable gaps and collapsed audit detail, and non-sensitive context stats capture payload bytes/list counts for beta monitoring.
- Source-backed case lifecycle is locally verified: order-backed/reviewed obligation text wins over raw provider status, timeline evidence is used as the next source, provider status is fallback only, broad absence/interlocutory language does not mark a matter disposed by itself, and matter detail/readiness context now carry `case_lifecycle` so Phase 4 does not reason from a stale active/no-hearing premise.

Not yet live-certified:

- Real eCourts provider credential E2E against current production-like provider behavior.
- Real Razorpay test-mode checkout and signed webhook E2E with provider test keys.
- Target Atlas index verification and seeded beta/founding grants.
- Production alerts for webhook failures, duplicate spikes, amount mismatch, checkout creation failures, and subscription activation repair.
- Remote/ECS MCP runtime cache refresh after the configured tool-catalog seed, plus browser QA for Readiness Augmentation V1, matter-scoped Ask AI over the full matter graph, and production-scale async extraction.

## 2. Source Anchors

Internal sources already reviewed:

- `ominsights-docs/verticals/legal/LEGAL_VERTICAL_MATTER_READINESS_STRATEGY.md`
- `ominsights-docs/platform/features/BUSINESS_MODE_READINESS_PLAN.md`
- `ominsights-docs/platform/features/PAYMENT_ARCHITECTURE_GATE_REQUIREMENTS.md`
- `ominsights-docs/platform/features/PAYMENT_ARCHITECTURE_GATE_DESIGN.md`
- `ominsights-docs/QA/QA_WORK_10_PAYMENT_GATE_E2E_2026-05-05.md`
- `ominsights-docs/QA/QA_WORK_11_PLAN_ENFORCEMENT_MATRIX_2026-05-05.md`
- `ominsights-docs/platform/qa/QA_WORK_15_BROWSER_CE_PHASE2_GATE_2026-05-06.md`
- `ominsights-docs/platform/OMINSIGHTS_PLATFORM_ARCHITECTURE.md`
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

External anchors checked on 2026-05-12 for lifecycle guardrails:

- India Code, Limitation Act, 1963 schedule: restoration/default-dismissal adjacent limitation periods use day-bound remedies, including 30-day periods for ex parte/default-style restoration categories. The product should surface these as review prompts, not legal advice or readiness scores: `https://www.indiacode.nic.in/bitstream/123456789/1565/5/A1963-36.pdf`
- India Code, Code of Civil Procedure, 1908: default dismissal/readmission/restoration concepts are procedural lifecycle states, so a disposed matter may still have post-disposal lawyer work and must not be rendered as ordinary "no hearing date set": `https://www.indiacode.nic.in/bitstream/123456789/11087/1/the_code_of_civil_procedure%2C_1908.pdf`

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
- Source snapshot inspection exists.
- Obligation accept/dismiss review flow exists.
- Initial deterministic readiness packet endpoints and persistence exist.
- Provider credentials are configured through settings, not committed source.

Admin Portal UI:

- Legal vertical list and detail screens exist.
- CNR import preview and confirm flow exists.
- Matter detail loads timeline, obligations, and change signals.
- Matter document linking exists through existing project/document data.
- Import evidence drawer, trust badges, and lightweight field-level source labels exist.
- Initial pre-hearing readiness panel exists.

Platform:

- File Processing parses, chunks, embeds, and persists uploaded documents.
- Context Engine owns memory, prompt assembly, tool orchestration, KB application, and post-LLM persistence.
- MCP Server owns tool definitions and tool execution, including native and template tools.
- Business Service already proxies AI query paths and owns vertical data.
- Business Mode owns plan catalog, subscription/access-grant resolution, usage ledger, plan-aware rate limits, resource counters, downgrade safety, and entitlement denial payloads.
- Payment Architecture Gate owns annual checkout intents, fake/test-mode Razorpay adapter boundary, webhook-only activation, billing profile, payment/invoice records, and webhook idempotency inside the Business Mode bounded context.
- Resource counters now support paid limits without core importing vertical internals; Legal calls the Business Mode counter contract after matter mutations.

### Not Product-Beta-Ready Yet

Phase 0, Phase 1, Pre-Phase 3 readiness inputs, Phase 2.5 Business Mode, and the local/test-mode Payment Architecture Gate are enough for the import-and-trust foundation, entitlement guardrails, and CE Phase 2 augmentation. They are not yet the paid, scalable beta product. Before paid beta or live money, we still need:

- Live provider certification: real eCourts credential E2E against current provider behavior, including changed-data refresh, duplicate prevention, stale-data warnings, and provider outage handling.
- Live payment certification: real Razorpay test-mode order creation, checkout completion, signed webhook receipt, subscription activation, payment/invoice creation, and UI polling confirmation.
- Payment operations: seeded founding/beta grants, target Atlas index verification, webhook/checkout alerting, GST invoice decision, annual renewal/grace job, and support repair workflow.
- Full collaboration UI and RBAC collections: business memberships, seat assignments, matter access policies, invited-user workflows, and one-active-AI-generation-per-seat enforcement.
- Copy/export for readiness output.
- Readiness Augmentation V1 certification: serving MCP runtime cache refresh, live browser QA, latency review, and copy/export UX.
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
| Business Service | Legal vertical APIs, auth, tenant scope, membership and future RBAC enforcement, plan/entitlement/usage state, provider adapters, matter/timeline/obligation/change/readiness persistence, beta capture | Prompt assembly, LLM orchestration, document parsing |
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
7. Click "Check for updates" when preparing or when the matter looks stale.
8. Link key uploaded documents to the matter with simple roles.
9. Review imported timeline, candidate obligations, and change signals.
10. Link proof documents to obligations where available.
11. Capture what happened after a hearing if eCourts is not updated yet.
12. Click "Prepare for next hearing."
13. See useful deterministic matter facts within 5 seconds and the full packet target under 15 seconds for normal beta-size matters.
14. Copy/export the packet and inspect every source-backed AI claim.

If the lawyer cannot reach a useful populated matter detail page in under 5 minutes, onboarding is too slow.

## 7. Beta Scope

### Must Include Before Product Beta

Current status note: most import, matter, refresh, readiness-input, Business Mode, and local/test-mode payment foundations below are built. Items still marked as beta blockers are live-provider certification, live Razorpay test-mode E2E, copy/export, beta deletion/retention, production observability, and CE/MCP source-grounded augmentation.

- CNR import preview and confirm.
- Matter detail page with canonical fields.
- Provider source inspection and stale-data warnings.
- Timeline generated from imported court data.
- Candidate obligation ledger with explicit unreviewed state.
- Review, verify, dismiss, and edit obligation actions.
- Change signal list after import or refresh.
- Linked document selection from existing project documents.
- Manual "Check for updates" with diff detection.
- Document role tagging for linked matter files.
- Proof-document linking for obligations.
- Post-hearing quick capture.
- Matter-scoped readiness packet.
- Copy/export readiness packet.
- Per-lawyer beta capture.
- Delete beta matter data on request.
- Business Mode MVP core for any public paid, metered, or heavy AI usage:
  - plan catalog;
  - entitlement snapshot;
  - usage ledger;
  - packet/query/upload/export guards;
  - plan-aware rate limits;
  - usage meters and clear upgrade prompts;
  - RBAC-ready actor, grant, and seat fields.
- Payment Architecture Gate for live paid access:
  - annual checkout intent and idempotency;
  - verified webhook-only activation;
  - duplicate webhook safety;
  - amount/currency tamper rejection;
  - failed checkout with no access mutation;
  - billing profile, payment record, invoice record, and test/live mode tags;
  - live Razorpay test-mode E2E before real money.

### Must Not Include Before Beta

- Full legal OS.
- Full accounting back office, reseller billing, or complex enterprise contract billing.
- Client portal.
- WhatsApp automation.
- Autonomous background refresh at scale.
- Drafting marketplace.
- Mobile app.
- All-practice templates.
- Full team collaboration UI or a granular RBAC matrix beyond owner/member/seat foundations.
- Unreviewed AI actions presented as lawyer-approved.

## 8. Phase 0: Provider Proof And Current Scaffolding

Status: Locked foundation.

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

Locked Phase 0 proof:

- Provider contracts are separated into court lifecycle and legal research domains.
- eCourtsIndia is the primary court lifecycle provider.
- Indian Kanoon is the legal research and citation provider.
- AP/Telangana live-provider validation covered 5+ representative CNR paths, including active, disposed, order metadata, missing-field warning, and invalid-CNR safe failure.
- Provider status normalization is now explicit about common terminal Indian court statuses and negated stay statuses; helper predicates must stay consistent because they drive `next_date` suppression and active-slot behavior.
- Manual live-provider validation exists at `tests/verticals/legal/live_provider_validation.py` and must remain out of CI because it consumes live provider credits.
- Proof endpoints stay gated by environment flag.
- Raw provider payloads are only visible through controlled source-inspection paths.

Exit criteria:

- Provider adapters return stable normalized models for the AP/Telangana validation suite.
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

Add or keep these endpoints:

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
- linked uploaded order PDF chunks or document refs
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

### 10.1 Pre-Phase 3 Readiness Inputs

These are the next build items before the readiness packet becomes the product beta surface. They are not independent feature branches; each one creates a concrete input the packet can use.

```text
Check updates -> document roles -> proof links -> hearing notes -> deterministic readiness packet
```

| Order | Readiness input | Build now | Feeds packet question |
| --- | --- | --- | --- |
| 1 | Manual check for updates | Yes | "Is this matter state fresh?" |
| 2 | Document role tagging | Yes | "What documents are linked as pleadings, orders, evidence, correspondence, or notes?" |
| 3 | Obligation proof-document linking | Yes | "Which directions have proof and which are unproven?" |
| 4 | Post-hearing quick capture | Yes | "What happened today before eCourts updates?" |
| 5 | Deterministic readiness packet | Initial version exists; enrich as inputs land | "What can we know without AI, and what still needs review?" |

Manual check for updates:

- Add a matter-level `Check for updates` action.
- Call the approved eCourtsIndia refresh/detail path within provider cost and timeout limits.
- Diff fresh normalized data against stored matter, timeline, order, obligation, and change-signal state.
- Create change signals for new hearing entries, new orders, next-date changes, status/stage changes, and notable provider warnings.
- Show `last_checked_at`, stale-state warning, and refresh failure in plain language.

Document role tagging:

- Keep roles intentionally small for beta: `pleading`, `order`, `evidence`, `correspondence`, `note`, `other`.
- Store roles on the Business Service matter-document link, not inside File Processing chunks unless retrieval later requires it.
- Avoid practice-area-specific required-document templates until beta lawyers prove the need.

Obligation proof-document linking:

- Allow one or more linked matter documents to be associated with an obligation as proof.
- Preserve the obligation review state separately from proof links.
- The packet can then say `verified`, `reviewed but no proof`, or `unreviewed` without pretending legal compliance is automatic.

Post-hearing quick capture:

- Add a low-friction matter action for the lawyer to record what happened today.
- Capture hearing date, free-text outcome, next date if known, and possible directions.
- Persist a timeline event immediately and create unreviewed obligation candidates only when the lawyer enters possible directions.
- Treat lawyer-entered hearing notes as fresher than provider data until the next successful refresh.

Deterministic readiness packet:

- Keep the first packet useful without CE/MCP dependency.
- Assemble from matter facts, latest provider snapshot metadata, timeline events, obligations, proof links, linked document roles, change signals, and hearing notes.
- Every section must be source-checkable or explicitly marked as missing/needs review.
- `model_metadata` must clearly distinguish deterministic-only packets (`ce_invoked=false`, `mcp_invoked=false`) from Readiness Augmentation V1 packets where CE/MCP attempted or contributed AI sections.

## 10.2 Phase 2.5: Business Mode, Entitlements, And RBAC-Ready Collaboration

Purpose:

Make OmInsights safe to monetize, meter, and later share across a chamber before Phase 3 adds heavier CE/MCP usage. Phase 2.5 is not a detour into enterprise admin software. It is the minimum platform layer that prevents Phase 3 from growing on leaky pricing, single-owner assumptions, and unbounded AI cost.

Reference plan:

```text
ominsights-docs/platform/features/BUSINESS_MODE_READINESS_PLAN.md
```

### Why This Must Happen Before Phase 3

Phase 3 introduces higher-cost behavior:

- CE-backed readiness packets;
- linked-document retrieval;
- optional authority lookup;
- matter-scoped Ask AI;
- packet copy/export;
- repeat usage before hearings.

If these ship without Business Mode, the platform cannot answer:

- what plan the business is on;
- whether packet generation is allowed;
- whether the user has a seat;
- whether the current user can manage billing/team access;
- how many actions have been used this cycle;
- whether a denial should be a hard stop, soft warning, or upgrade prompt.

### Implemented Foundation

Business Service:

- Server-owned `PlanConfig` and versioned code fallback exist, with MongoDB override support.
- `SubscriptionRecord` exists with states `free`, `active`, `past_due`, `cancelled`, and `expired`.
- `AccessGrant` exists for temporary beta, founding, coupon, trial, and support access; Free is not overloaded as trial.
- `EntitlementSnapshot` API exists for UI rendering.
- `UsageEvent`, `UsageSummary`, rate-limit windows, and resource counters exist for guard decisions.
- `PlanService`, `EntitlementService`, `UsageService`, `PaymentService`, `RateLimitService`, and `BusinessModeResourceCounterService` boundaries exist inside the approved Business Mode feature-module bundle.
- Repositories exist for subscriptions, usage, resource counters, billing profile, checkout intents, payment records, invoices, and webhook idempotency.
- Plan-aware guards exist for:
  - `POST /v1/query`;
  - document upload / ingestion trigger;
  - legal matter create/import when it increases active matter count;
  - readiness packet generation;
  - packet export / AI-generated output export;
  - custom tool publish/enable;
  - KB entry creation once enforced.
- Denial responses include blocked action, current plan, usage, and recommended plan.
- Per-minute operational rate limits are separate from monthly/daily entitlements.
- Best-valid-access-wins is the resolver rule: highest valid access among active grants, usable subscription, and Free fallback wins; subscription remains the billing metadata source even when a higher grant wins effective access.
- Payment activation is webhook-owned; frontend redirects or checkout close events never activate paid access.

Admin Portal UI:

- Subscription/usage surface exists under the owner workspace Plan & Usage route.
- Contextual upgrade prompts exist on legal matter and packet flows.
- Usage meters render from Business Service snapshots, not local plan constants.
- Free first-value flow stays useful: one active matter, limited AI actions, one packet taste, and readable own data.

Payments:

- Annual checkout intent, fake/test Razorpay adapter, signature-verified webhook route, payment records, invoice records, billing profile, and webhook idempotency are implemented in local/test mode.
- Live Razorpay test-mode E2E with provider test keys remains required before enabling live credentials.
- GSTIN/legal-name/state capture exists at the data-contract level; final invoice/PDF decision remains a paid-beta operations item.
- Annual Professional remains the first-class paid path; monthly recurring subscriptions are intentionally later.
- Own-data access remains readable on downgrade, cancellation, expiry, or failed renewal.

### Future-Ready Access Model

The MVP can still behave like a single-owner workspace in the UI, but new Business Mode data must not assume that forever.

Add or reserve these concepts in the Business Service model:

```text
business_memberships
business_invitations
business_seat_assignments
matter_access_policies
```

MVP role set:

```text
owner
admin
member
```

Future role/action vocabulary should be action-based, not page-based:

```text
business.read
business.update
billing.manage
subscription.manage
team.manage
document.upload
document.delete
kb.manage
matter.read
matter.create
matter.update
matter.delete
matter.export
matter.manage_access
ai.generate
custom_tool.manage
```

MVP access behavior:

- Existing `User.business_id` remains compatible.
- The business owner gets an implicit `owner` membership.
- Matter data remains business-scoped by default.
- New records should persist `created_by`, `updated_by`, and action actor IDs where practical.
- Matter-level access policies can default to `business_all_members` for MVP.
- Do not build a granular permissions UI in Phase 2.5.

Future collaboration behavior:

- A Chambers plan can invite multiple authenticated users into one business workspace.
- Multiple users can work on the same matter through explicit membership/seat checks.
- A future matter can be restricted to selected users or teams without migrating every matter row.
- External counsel or client access, if ever built, must use explicit matter access policies, not fake business membership.
- No user from another business can access a matter without a deliberate future cross-business collaboration model.

Seat and concurrency policy:

- Allow unlimited registered devices per seat.
- Allow one active AI-generating session per seat at a time.
- Permit read-only browsing from multiple devices.
- If two authenticated users share one seat and generate AI concurrently, queue or show a seat-upgrade prompt.
- Chambers starts with 3 included seats because small chambers will otherwise share Starter/Professional logins.

### Phase 2.5 Build Sequence

Phase 2.5A: Plan and access foundation — implemented.

- Plan catalog.
- Subscription/access-grant models.
- RBAC-ready actor, grant, and seat fields.
- Entitlement snapshot API.
- Action-key registry.
- Test plan resolution and implicit owner scope.

Phase 2.5B: Usage, limits, and enforcement — implemented for MVP.

- Usage ledger.
- Config-driven internal cost units.
- MongoDB-backed rate limits and resource counters for MVP; Redis/Valkey remains the scale target if write pressure or latency requires it.
- Query/upload/matter/packet/export/custom-tool guards.
- One-active-AI-generation-per-seat policy is reserved but not enforced until explicit seat assignments land.
- Denial response contract.

Phase 2.5C: UI business mode — implemented for MVP.

- Settings subscription surface.
- Usage meters.
- Legal matter and packet upgrade prompts.
- Downgrade matter selection UX remains future; backend currently uses deterministic non-destructive selection and keeps data readable.
- Concurrent AI-session prompt remains future with seat enforcement.

Phase 2.5D: Payments and invoices — local/test-mode foundation implemented; live provider E2E pending.

- Annual checkout intent and checkout idempotency.
- Signature-verified webhook route outside JWT-authenticated user routes.
- Idempotent payment records, invoice records, and webhook ledger.
- Failed first checkout produces no subscription state change.
- Amount/currency mismatch rejects activation.
- GSTIN capture and billing profile.
- Live Razorpay test-mode checkout and signed webhook remain before real money.
- Annual upgrade credit, renewal reminders, and expiry/grace jobs remain product-operations work.

Phase 2.5E: Launch validation — started through QA; production launch gates remain.

- Plan enforcement matrix: all 5 plans tested.
- Payment runtime QA: local/test-mode money-path safety tested.
- Browser navigation/responsive/matter gates: major flows tested and fixed.
- Cost dashboard, entitlement analytics, funnel events, founding cohort tracking, and 90-day pricing review remain before scaled paid beta.

### Exit Criteria

- `GET /v1/businesses/me/subscription` returns plan, status, entitlements, usage, renewal state, and recommended upgrade if any.
- Backend rejects over-limit expensive actions even if UI is bypassed.
- UI can render usage and upgrade prompts without hardcoded plan constants.
- Packet generation and export are entitlement-guarded before CE is invoked.
- Own uploaded documents remain exportable on every plan.
- AI-generated output export is gated separately.
- Downgraded users can read their data and choose which matters stay active.
- Existing single-owner businesses still work without a migration cliff.
- The data model can support invited users, seats, and matter-level access later.

### Non-Goals For Phase 2.5

- Full enterprise RBAC matrix.
- Client portal.
- Cross-business matter collaboration.
- Reseller billing.
- Booster packs.
- Usage-based overage billing.
- Plan-based answer-quality degradation.

## 11. Phase 3: Prepare For Next Hearing Packet

Purpose:

Create the "aha" workflow: a matter readiness packet generated from court data, linked documents, reviewed obligations, and change signals.

### Business Service

Initial deterministic endpoints exist and must stay stable:

```text
POST /v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/prepare
GET  /v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/latest
GET  /v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/{packet_id}
```

BS responsibilities:

- Authorize the matter.
- Check plan, seat, and matter-access entitlement before expensive generation.
- Load deterministic matter data:
  - matter fields
  - linked documents
  - timeline
  - obligations
  - change signals
  - source snapshot metadata
- Return deterministic sections immediately when possible.
- Keep deterministic sections useful before CE.
- Call CE for AI-generated sections only after the deterministic packet is trusted.
- Do not call CE if entitlement denial should stop the action.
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

Packet sections over full Phase 3. The deterministic packet starts with source-checkable matter state; CE adds the hearing brief later:

- matter facts
- next hearing status
- recent timeline changes
- open obligations
- missing proof/documents
- document readiness
- AI-generated hearing brief, after CE augmentation
- cannot-determine warnings
- source list

### Context Engine

Add a dedicated readiness augmentation workflow:

```text
legal_readiness_augmentation
```

CE receives a scoped request from BS. It does not fetch provider data directly. V1 uses MCP linked-document retrieval only; legal authority lookup is a later matter-scoped Ask AI / augmentation expansion.

CE output must be structured:

```json
{
  "success": true,
  "result_type": "readiness_augmentation_sections",
  "status": "completed|partial|failed",
  "degradation_level": "none|partial|full",
  "sections": [
    {
      "section_key": "last_order_summary|next_hearing_preparation|missing_untrusted_inputs",
      "title": "Last order summary",
      "content": "string",
      "items": [],
      "source_document_ids": ["document_id"],
      "source_refs": ["string"],
      "trust_state": "ai_extracted_needs_review|cannot_determine",
      "confidence": "high|medium|low|cannot_determine"
    }
  ],
  "degraded_sections": [],
  "coverage_estimate": 0.0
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
- Business membership, seat assignment, and future matter-access records are scoped by `business_id`.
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
- No cross-membership matter access once memberships exist.
- No member without the required action can export, delete, or manage access on a matter.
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
- entitlement allowed/denied
- plan upgraded/downgraded
- seat concurrency blocked
- membership invited/accepted/removed

Track:

- provider latency
- CE latency
- MCP tool latency
- packet generation latency
- token cost
- internal cost units per action key
- Indian Kanoon/eCourtsIndia API cost
- obligation acceptance rate
- packet repeat usage
- free-to-paid conversion
- entitlement denial rate by action
- seat-sharing/concurrency prompts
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
- Business Mode entitlement tests pass for plan resolution, denial responses, usage counting, implicit owner membership, and seat concurrency.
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

### Milestone A: Locked Provider And Source Trust

Business Service:

- Keep source snapshot endpoint and redaction behavior stable.
- Keep indexes for `business_id`, `matter_id`, `cnr_number`, `raw_snapshot_id`, and TTL expiration.
- Rerun live-provider validation before provider changes or beta launch.

UI:

- Keep source drawer and warning display prominent.
- Keep CNR preview plain-language: found, missing, needs review.
- Keep trust badges visible on list and detail.

MCP/CE/FP:

- No major change yet.

### Milestone B: Pre-Phase 3 Readiness Inputs

Business Service:

- Add manual `Check for updates` endpoint with provider refresh/detail call, normalized diff, and change-signal generation.
- Add document roles on matter-document links.
- Add proof-document links on obligations.
- Add post-hearing quick-capture endpoint that creates timeline rows and optional unreviewed obligation candidates.

UI:

- Add `Check for updates` button, loading state, last-checked copy, and refresh warnings.
- Let lawyers choose a simple role when linking a document.
- Let lawyers link proof documents from the obligation row/detail.
- Add one low-friction `Log hearing outcome` action.

CE/MCP/FP:

- No CE extraction yet.
- FP remains the source of document processing state.
- MCP read-only tools come with CE augmentation, not before the deterministic packet needs them.

### Milestone C: Deterministic Readiness Packet

Business Service:

- Keep packet generation endpoints stable.
- Enrich deterministic packet sections from matter facts, source metadata, timeline, obligations, proof links, document roles, hearing notes, and change signals.
- Keep packets and source maps persisted.
- Keep deterministic generation as the first visible packet path; AI augmentation runs separately/progressively.
- Set `model_metadata` to show whether CE/MCP were not invoked, attempted, degraded, or contributed validated AI sections.

UI:

- Keep "Prepare for next hearing" visible.
- Improve progressive packet screen as readiness inputs become richer.
- Add copy/export.

FP:

- Surface document processing readiness in the legal matter detail.

### Milestone C2: Business Mode And Access Foundation

Business Service:

- Keep plan catalog, subscription/access grant models, entitlement snapshots, usage ledger, resource counters, and local/test-mode payment records stable.
- Keep implicit owner scope compatible with current single-owner businesses while explicit membership and seat-assignment collections remain future work.
- Keep action-key guards wired for query, upload, legal matter count, packet generation, export, KB creation, and custom tools.
- Keep plan-aware rate limits active; add one-active-AI-generation-per-seat only when seat assignment exists.
- Finish live Razorpay test-mode E2E, target Atlas index verification, beta/founding grants, and payment alerts before live money.

UI:

- Keep subscription and usage surfaces under Plan & Usage.
- Keep legal matter/packet upgrade prompts contextual and vertical-agnostic in shared components.
- Add downgrade active-matter selection and concurrent-session messaging when explicit memberships/seats land.

CE/MCP/FP:

- No new orchestration ownership.
- Respect BS entitlement decisions before costly AI/document retrieval paths.
- Keep retrieval and generation source-scoped by `business_id`, `user_id`, and future matter-access context.

### Milestone D: CE-Augmented Readiness

CE:

- Add `legal_readiness_augmentation` workflow.
- Enforce source refs and cannot-determine output.

MCP:

- Harden linked-document search.
- Add authority search only if provider proof is stable.

UI:

- Add AI-generated sections after deterministic sections are already useful.

### Milestone E: Matter Ask AI

Business Service:

- Add matter-scoped query envelope.
- Pass allowed sources and linked document IDs to CE.
- Check plan, seat, and matter-access entitlement before sending the matter-scoped query to CE.

CE:

- Route matter-scoped Ask AI through metadata, not hardcoded legal branches.
- Include source category in response trace.

MCP:

- Seed legal tool metadata.
- Add `legal_authority_search` if ready.

UI:

- Add matter-scoped Ask AI entry point and source filters.

### Milestone F: Beta Ops And Learning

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
ai_extracted_needs_review
cannot_determine
conflicting_sources
stale
```

Rules:

- Provider-derived facts start as `provider_verified` only when source data is clear.
- Provider-normalized candidates from imports start as `ai_extracted_needs_review` or `cannot_determine`.
- Future CE-created obligations start as `unreviewed` or `ai_inferred` until reviewed.
- User edits can create `user_verified`.
- Ambiguous fields must use `cannot_determine`.
- Source disagreement must use `conflicting_sources`.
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

### Business Mode Access Contract

Entitlement and future RBAC checks should be action-key based:

```json
{
  "business_id": "string",
  "user_id": "string",
  "membership_role": "owner|admin|member",
  "plan_code": "free|starter|professional|chambers|enterprise",
  "action": "matter.export",
  "resource_type": "legal_matter",
  "resource_id": "string|null",
  "allowed": true,
  "reason": "within_plan_and_role",
  "usage": {
    "used": 4,
    "limit": 20,
    "cycle": "monthly"
  }
}
```

Rules:

- Use `business_id` as the hard tenant boundary.
- Use membership and role/action checks as the future user-level boundary.
- Use matter access policy as the future resource-level boundary.
- Use plan entitlements as the commercial boundary.
- Do not mix these boundaries into one boolean field; a denial should tell whether the blocker is tenant, role, resource access, plan, usage, seat, or abuse/rate limit.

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

## 18. What Creates Moat Before Product Beta

Build these before treating beta as the product gate:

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

### 18.1 Three Structural Risks That Can Kill The Moat

These are not feature gaps. They are survival conditions for the moat thesis to compound.

#### Risk A: Cold Start Friction — Zero-Effort Value On Import

The moat requires lawyers to review obligations, link documents, and tag proof. But if the first experience feels like data entry before payoff, the compounding cycle never starts.

**Design constraint:** The CNR import itself must surface at least one surprising insight *before* the lawyer does any manual work.

Examples of zero-effort value derivable from eCourts metadata alone:
- "Court directed reply filing on 12-Mar. No order PDF linked yet."
- "Next date is in 3 days. Last checked 45 days ago."
- "Status changed from 'pending' to 'disposed' since your last visit."
- "3 unreviewed order-review candidates from import."

**Rule:** The first readiness signal must cost the lawyer zero labor. Obligation review and document linking should feel like *upgrading* an already-useful system, not *bootstrapping* a blank one.

**Implementation implication:** The import preview and confirm screens must show actionable matter intelligence immediately. The deterministic readiness packet must produce useful output from provider metadata alone, before any document linking or obligation review.

#### Risk B: Junior vs. Senior Disconnect — Role-Aware UX

In Indian litigation, the senior counsel decides what tools to adopt and pays. The junior/clerk does the daily file maintenance. If the daily obligation-tagging labor falls to juniors who see no personal time-savings, adoption stalls internally.

**Design constraint:** The product must serve two personas with one matter:
- **Senior's surface:** Readiness packet, risk signals, "what needs my attention before hearing"
- **Junior's surface:** Task list derived from court directions, document upload queue, proof-linking checklist

**Rule:** Price to the senior (they hold budget and decision authority). Design the daily UX so the junior's experience feels like their existing work made visible and trackable, not extra data entry for an AI system.

**Implementation implication:**
- Obligation review should be framed as a task list ("pending items for this matter") not an AI review queue.
- Future team/seat model should distinguish the "preparer" role from the "reviewer" role.
- Usage meters and upgrade prompts target the business owner, not the daily operator.
- The readiness packet is the senior's consumption surface; the obligation/document/proof workflow is the junior's production surface.

#### Risk C: False Negatives — Coverage Confidence Alongside Extraction Confidence

The plan correctly solves hallucinated confidence (cannot-determine, source-linking, trust badges). But the biggest hidden liability is a false negative: the AI silently fails to extract a critical deadline from a blurry PDF, and the lawyer trusts a "clean" readiness packet.

One incident like this destroys trust permanently. In the legal community, word travels fast.

**Design constraint:** The product must never imply completeness. It must report what it *could not read* alongside what it found.

**Rules:**
- The readiness packet must never say "all obligations extracted." It must say "N obligations found. Source coverage: X%. Review the original order for completeness."
- If OCR/extraction confidence on any order page drops below threshold, the packet must flag: "This order may contain directions we could not extract. Manual review recommended."
- Document processing must expose page-level extraction confidence, not just document-level success/failure.
- The product's trust promise is "we'll show you what we found and tell you what we couldn't read" — never "here's everything."

**Implementation implication:**
- File Processing must return page-level confidence metadata alongside chunks.
- CE extraction output must include a `coverage_estimate` field indicating what percentage of source material was analyzable.
- The readiness packet must include an "unanalyzed sources" warning section when coverage is incomplete.
- BS must persist and surface extraction coverage metadata per linked document per matter.
- UI must show "X of Y pages analyzed with high confidence" on document cards within the matter.

### 18.2 Locked Layer 2 Product Contracts

These contracts govern the first CE obligation-extraction slice. Future agents must not expand Layer 2 into a broad workflow engine before these contracts are implemented and beta-tested.

Source coverage:

- Timeline source states are internal flags, not one mutually exclusive status: `has_order`, `has_note`, and `has_linked_docs` may all be true for the same hearing.
- The UI should show one primary compact indicator per timeline row, favoring order first, note second, and neutral/blank for metadata-only rows. Detailed provenance belongs in the drawer/detail view.
- Readiness packets must include one concise coverage line: `Based on {orders_analyzed} orders analyzed out of {hearing_count} hearings. {missing_order_count} orders have no PDF.`
- Provider purpose strings such as `Filing Reply` are display hints only. They must not create obligation candidates. If no order PDF exists, show a warning/prompt to add a hearing note.
- Lawyer hearing notes are `source_type=user_manual` and `trust_state=user_verified` as the lawyer's record, not as official court truth. UI copy should say `Your note says...` when it conflicts with provider data.
- When provider data conflicts with a lawyer note, show both and prefer the lawyer note for readiness until provider data catches up or the lawyer edits the note.

Human workflow:

- For beta, any authenticated business member may verify/edit/dismiss obligations. Do not add senior/junior gates until team seats and role workflows ship.
- The junior/senior distinction is UX framing in beta: obligation lists are task lists, readiness packets are senior-facing summaries.
- Hearing note capture must remain mobile-first and fast: date prefilled, outcome free text required, next date optional. Do not require categories or structured dropdowns in beta.
- Do not measure success by notes after every hearing. Measure notes on material hearings, stale-provider hearings, and hearings without orders.

Extraction trust:

- Layer 2 V1 extracts from linked order PDFs only. Hearing notes are context, not extraction targets, until Phase 2.5/post-beta.
- CE candidate confidence is config-driven and mapped to labels, not shown as raw numbers:
  - `>=0.75`: show as candidate;
  - `0.60-0.75`: show as `needs careful review`;
  - `<0.60`: return/persist as `cannot_determine` instead of a normal candidate.
- Candidate output must preserve source refs, confidence label, coverage, extraction run ID, model name, prompt/tool version, and token/cost metadata where safe.
- Editing an AI candidate makes the edited obligation canonical while preserving the original AI text in review metadata.
- `cannot_determine` exists at both levels:
  - source-level when OCR/language/page coverage is weak;
  - candidate-level when legal language is ambiguous.
- Dismissed candidates are hidden from active lists but retained and restorable through a tucked-away dismissed-items view/audit history.

Obligation state model:

Keep these dimensions orthogonal. Do not collapse them into one status field.

```text
review_status:    unreviewed | verified | edited | dismissed | cannot_determine
lifecycle_status: open | in_progress | completed | superseded
proof_status:     no_proof | proof_linked | proof_linked_unprocessed
relevance:        our_side | opponent_side | both | unknown
```

Responsibility and relevance:

- Import confirm / matter setup must capture who the lawyer represents: petitioner, respondent, appellant, accused, complainant, or other.
- CE extracts `responsible_party` as text. BS maps it against matter `client_role` into `relevance`.
- UI groups extracted obligations as `Your side`, `Opposite side`, and `Both/unclear`. Opponent obligations should not pollute the main task list.

Proof linking:

- Proof is any document the lawyer links as evidence of action: filed pleading, e-filing receipt, affidavit of service, payment receipt, court acknowledgment, screenshot, or similar.
- The product must say `proof linked`, not `complied`, unless the lawyer explicitly sets lifecycle status to completed.
- One proof document can satisfy multiple obligations and one obligation can have multiple proof documents.
- Proof linking does not require File Processing completion. Document metadata is enough for the link; processing only affects later CE searchability.

Legal edge-case handling:

- Oral directions without an order are captured through hearing notes. They are not Layer 2 V1 extraction targets.
- `Last opportunity`, extension, and superseding orders create new candidates. The lawyer manually marks prior obligations as `superseded`; no dependency graph in beta.
- Conditional directions stay as one obligation description, including the condition. Do not split `stay granted subject to deposit` into separate tasks.
- CE must ignore directions to court registry/staff unless they also create a party/counsel obligation.
- Each CNR remains a separate matter in beta. Connected matters, transfers, appeals, revisions, and IAs are manual notes/post-beta linking.
- If an order covers multiple matters, extract in the current matter scope and let the lawyer dismiss directions that do not apply.
- CE extraction should focus on the operative portion (final paragraphs) of orders where directions typically appear, not on the recital of facts/arguments.
- Direction language markers: "It is directed that", "Ordered that", "shall file/produce/deposit", "is directed to", "subject to". Non-direction markers to ignore: "Liberty to apply", "List on [date]", "Heard counsel", "Registry to list/number".
- "Peremptory", "last opportunity", "positively" signal urgency and should be reflected in candidate priority.
- Relative dates ("within 2 weeks", "on the next date") must be resolved against the order date to produce absolute due dates where possible, or `null` with a note when ambiguous.

Packet language:

- Before CE extraction, use `order review items`, not `directions found`.
- After CE extraction, use `No directions found in this order` for zero candidates from analyzed sources.
- A packet cannot show green/ready if the latest material hearing has no order and no lawyer note.
- If File Processing is pending, packet copy is `Proof linked. Document not yet analyzed.`
- Every packet should include a lightweight `Did we miss anything important?` feedback prompt during beta.

## 19. Validation Metrics

Track these as first-order product signals:

- CNR import success rate.
- Time from first login to populated matter.
- Time from first login to first source-grounded value.
- Percentage of imported fields edited.
- Number of linked documents per matter.
- Obligation acceptance rate.
- Readiness packets per active lawyer per week.
- Packet copy/export rate.
- Matter Ask AI repeat usage.
- Free-to-paid conversion.
- Starter-to-Professional conversion.
- Entitlement denials by action.
- Cost per active matter and active paid business.
- Concurrent AI-session prompts per account.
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
python3 -m compileall api/verticals/legal api/v1/business_mode
python3 -m pytest tests/business_mode tests/verticals/legal -q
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

Last updated: 2026-05-12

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
- [x] Full validation suite with 5+ representative CNRs (active district, disposed, HC, orders, invalid)
- [x] Provider error mapping verification for beta smoke paths

### Phase 1: Matter Data Backbone — LOCKED FOUNDATION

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

Layer 1 hardening (done):
- [x] One Matter = One Project auto-creation on import confirm
- [x] Async PDF download pipeline (daemon threads local, FIFO SQS + dedicated worker Lambda in prod)
- [x] Order PDF lifecycle tracking (pending/downloading/downloaded/unavailable/failed)
- [x] Timeline row ↔ document linking (auto for downloads, manual endpoint for lawyer)
- [x] Refresh detects newly available PDFs and dispatches download
- [x] Atomic claim prevents race condition on double-confirm PDF downloads
- [x] Production pending orders allow retry on next refresh (no permanent stuck state)
- [x] Timeline document link supports configurable role (not hardcoded to order)
- [x] eCourts raw payload normalization is alias-driven, not sample-CNR-driven
- [x] Timeline refresh merges rich business-on-date text into existing rows without duplicating hearings
- [x] Court status normalization prefers court-specific case status over generic provider/transport status
- [x] Court status classifier covers common terminal Indian statuses and negated stay phrases (`stay rejected`, `stay refused`, `stay expired`, `stay lapsed`, `stay vacated`) without hiding active `next_date`
- [x] Status helper predicates share precedence so classifier output and `next_date` suppression cannot drift
- [x] CNR-prefixed provider order filenames use one shared identity helper across normalization and order-PDF dedup
- [x] Readiness post-hearing note items are display-shaped and do not pass raw timeline/internal fields to the UI
- [x] Delete means delete for beta: matter/timeline/obligations/signals/snapshots/packet/project are hard-deleted, with only a 60-day CNR tombstone for re-import safety

Cold-start zero-effort value (Section 18.1 Risk A):
- [ ] Import preview surfaces actionable intelligence from provider metadata alone (e.g., "next date in 3 days", "3 unreviewed order candidates")
- [ ] Deterministic readiness produces useful output before any document linking or obligation review
- [ ] Obligation list framed as task list for junior/clerk persona, not AI review queue (Section 18.1 Risk B)

Foundation trust surface (done):
- [x] Source snapshot read endpoint (GET /matters/{id}/source-snapshot)
- [x] Source inspection drawer in UI (from Import Audit card)
- [x] Explicit document linking endpoint (POST /matters/{id}/documents/link)
- [x] Timeline-level document linking endpoint (POST /matters/{id}/timeline/{event_id}/document)
- [x] Import preview warnings tightened to Found / Missing / Needs review
- [x] Initial deterministic readiness packet endpoint, persistence, and UI panel
- [x] Beta matter deletion flow uses hard-delete + project cleanup + short CNR tombstone

### Pre-Phase 3 Readiness Inputs — BUILT

- [x] Manual Check for updates refresh with diff detection
- [x] Change signal generation from refresh diff
- [x] Last checked / stale-data copy on matter detail
- [x] Document role tagging on matter-document links
- [x] Obligation proof-document linking UI and endpoint
- [x] Post-hearing quick capture into timeline
- [x] Optional obligation candidates from post-hearing notes
- [x] Enrich deterministic readiness packet with the above inputs

### Phase 2.5: Business Mode + RBAC-Ready Access — MVP IMPLEMENTED, LIVE MONEY GATED

Reference signoffs:

- `ominsights-docs/QA/QA_WORK_10_BUSINESS_MODE_REVIEW_2026-05-05.md`
- `ominsights-docs/QA/QA_WORK_10_PAYMENT_GATE_E2E_2026-05-05.md`
- `ominsights-docs/QA/QA_WORK_11_PLAN_ENFORCEMENT_MATRIX_2026-05-05.md`

Completed core:

- [x] Server-owned plan catalog with MongoDB override and code fallback
- [x] SubscriptionRecord with free/active/past_due/cancelled/expired states
- [x] AccessGrant for beta/founding/trial/coupon/support overrides
- [x] EntitlementSnapshot API (`GET /v1/businesses/me/subscription`)
- [x] UsageEvent and UsageSummary ledger with config-driven cost units
- [x] EntitlementService and action-key registry
- [x] Query, upload/storage, legal matter, hearing packet, custom-tool, and KB guards
- [x] AI export action key and limit ready for the Phase 3 export route
- [x] KB entry limit guard and downgrade read-only semantics
- [x] Plan-aware rate limits with MongoDB-backed sliding windows
- [x] RBAC-ready actor fields: `user_id`, `user_role`, `granted_to_user_id`, and `team_seats`
- [x] Implicit owner scope through `BusinessModeScope.from_user`
- [x] UI subscription settings and usage meters
- [x] Public plan catalog rendering from Business Service
- [x] Dashboard/settings plan summary links into Plan & Usage
- [x] Legal matter and packet upgrade prompts
- [x] Non-destructive downgrade backend semantics (`inactive_over_limit`, readable data)
- [x] Best-valid-access-wins across active grants, usable subscription, and Free fallback
- [x] Payment Architecture Gate annual checkout intent and idempotency
- [x] Signature-verified webhook route mounted outside JWT-authenticated user routes
- [x] Payment, invoice, checkout-intent, billing-profile, and webhook-event records
- [x] Local/test-mode fake Razorpay activation path
- [x] Payment runtime safety: duplicate webhook no-op, failed first checkout no state mutation, amount/currency mismatch rejection, unknown order no subscription mutation
- [x] Plan enforcement matrix across Free, Starter, Professional, Chambers, and Enterprise
- [x] Resource counter idempotency and downgrade restoration primitives

Deferred intentionally:

- [ ] Full `business_memberships` collection and explicit owner membership rows
- [ ] Seat assignment model and one-active-AI-generation-per-seat enforcement
- [ ] Matter access policy collection for restricted matters
- [ ] User-selected downgrade active-matter choice UX
- [ ] Real Razorpay test-mode E2E with provider test keys before live credentials
- [ ] GST invoice/PDF decision and production invoice surface
- [ ] Annual renewal reminder/grace job and subscription repair runbook
- [ ] Target Atlas index verification and seeded beta/founding grants
- [ ] Payment webhook/checkout production alerts
- [ ] Dedicated InternalCostEvent collection or analytics sink if plan-cost calibration needs event-level cost history
- [ ] 90-day pricing review dashboard and funnel analytics

### Phase 2: Obligation Ledger Deep + CE Extraction — GOLDEN PATH BUILT, SCALE HARDENING NEXT

- [x] CE structured obligation extraction workflow (legal_order_obligation_extraction) wired through BS -> CE generic `/v1/context-engine/extract`
- [x] Local MCP seed and running tool-cache activation verified for `legal_order_obligation_extraction`
- [ ] Remote/ECS release step: if the serving MCP runtime is separate from the locally invalidated process, restart it or invalidate its tool cache before browser QA. The active configured `mcp-server` database has already been reseeded from `.env`.
- [ ] MCP read-only matter-context tool beyond document search (defer until Phase 3 full matter graph; not needed for linked-order extraction)
- [x] Obligation extraction from linked uploaded order PDFs via CE/MCP document retrieval
- [x] Obligation Intelligence V1: extraction prompt carries capped timeline descriptions and party-role guidance; MCP tool schema supports lawyer_action, obligation_kind, urgency/risk/repetition/already-addressed/is_obligation advisory fields; BS preserves the advisory fields behind validation/provenance; UI shows lawyer-action headlines and urgency-first card ordering.
- [x] Matter `client_role` captured during create/import before extraction relevance mapping; `unknown` remains only as a safe legacy/fallback value
- [x] Timeline source coverage visible in UI via linked order/document/note indicators
- [x] Provider purpose strings shown as hints only; no obligation candidates from purpose strings
- [ ] Observed-provider hearing-purpose aliases for Hindi/regional court data. Defer until real eCourts payload samples justify it; purpose labels are hints only, so unknown regional labels should hide rather than guess.
- [x] Hearing notes included as context only; no hearing-note extraction in Layer 2 V1
- [x] Obligation edit with audit trail (original preserved)
- [x] Orthogonal obligation dimensions: review_status, lifecycle_status, proof_status, relevance
- [x] Relevance grouping: Your side / Opposite side / Both or unclear
- [x] Config-driven confidence bands: candidate, needs careful review, cannot_determine
- [x] Candidate-level and source-level cannot_determine support
- [x] Dismissed candidates hidden from main view but restorable through dismissed-items/audit view
- [x] Proof linking supports many-to-many document references without requiring FP completion
- [x] Packet/candidate copy says proof linked, not complied, unless lawyer marks completed
- [x] Acceptance/edit/dismiss/cannot_determine tracking per lawyer/source/run
- [x] Beta false-negative feedback prompt: Did we miss anything important?
- [x] cannot_determine review state in UI
- [ ] Coverage confidence per document: page-level extraction confidence from FP (Section 18.1 Risk C)
- [x] CE extraction output includes `coverage_estimate` field for source material analyzability
- [x] Extraction never claims completeness; output says "N found/source coverage X%; review original order"
- [x] Repeated extraction with same document scope replays existing completed/partial/pending run and does not burn CE/MCP tokens again
- [x] Failed extraction response persists zero candidates and does not supersede prior lawyer-visible suggestions
- [x] Configured MCP tool catalog activation after Obligation Intelligence V1: loaded `om-insights-mcp-servers/.env`, reran `python3 -m scripts.seed_tools` against the active `mcp-server` database, and invalidated the running local MCP tool cache.
- [ ] Async/polling extraction and stale pending-run repair for production-scale latency

### Phase 3: Readiness Augmentation V1 — BUILT LOCALLY, RELEASE CERTIFICATION NEXT

- [x] Readiness packet generation endpoint
- [x] Readiness packet persistence (vertical_legal_readiness_packets)
- [x] Deterministic BS readiness service remains the fallback/base packet when CE/MCP are not invoked or degrade
- [x] Readiness UI panel on matter detail
- [x] Browser gate passed for matter import, duplicate import, refresh duplicate prevention, status transitions, network-loss recovery, cross-business direct URL isolation, and long/special-character rendering
- [x] Readiness Augmentation V1 truth hierarchy: deterministic packet is the product, AI is additive, and no readiness percentage/score appears in V1
- [x] Bounded `MatterReadinessContext` contract with BS-owned hard caps before CE receives matter memory
- [x] Balanced timeline highlight selection favors fresh lawyer notes/directions plus recent critical/important events instead of filling every slot from one old event category
- [x] Non-sensitive readiness context stats (`payload_bytes` and list counts) are logged/passed for early beta monitoring
- [x] `AIReadinessSectionCandidate` and `AIReadinessAugmentationResult` contracts for three allowed AI sections only
- [x] MCP `legal_readiness_augmentation` template tool with enforced output schema and no final CE synthesis rewrite
- [x] BS augmentation endpoint merges AI sections only after validation, provenance stamping, and cannot-determine downgrade/reject rules
- [x] Progressive loading UI (deterministic sections first, AI sections after)
- [x] Preparation is a separate matter-detail tab instead of a buried Overview card
- [x] Preparation tab defaults to a brief-first confidence page, not a raw packet/source dump
- [x] Full readiness packet remains available in a collapsed audit/detail layer
- [x] Expanded Preparation detail renders lawyer-readable audit cards and hides UUID/internal identifier noise by default
- [x] Lawyer-language labels/source refs replace engineering labels on the primary Preparation surface
- [x] Visible Preparation warnings are capped to actionable gaps; provider/debug diagnostics stay in detail
- [x] Preparation empty states are non-apologetic: they guide the next step or confirm what linked sources checked, without "0 orders analyzed" / "No AI summary" copy
- [x] Source map per packet section through `source_refs`, `source_document_ids`, provenance, and section-level trust state
- [ ] Remote/ECS release step: refresh the serving MCP runtime cache for `legal_readiness_augmentation`, then run browser QA against the target environment
- [x] Copy-as-text readiness brief for WhatsApp/SMS-style sharing
- [ ] Export/share beyond browser print and copy-as-text (image/PDF/client-safe variants)
- [x] Generation time budget guard at UX level: deterministic packet is visible first; AI augmentation degrades instead of blocking the core checklist
- [ ] Measured production latency budget for AI augmentation (<15s target after target-environment QA)
- [x] Top packet coverage line: "Based on X orders analyzed out of Y hearings. Z orders have no PDF."
- [x] Latest material hearing without order/note warning prevents green/ready state
- [x] "Unanalyzed sources" warning section when document coverage is incomplete (Section 18.1 Risk C)
- [x] Packet never says "all obligations extracted"; always shows "N found, coverage X%, review original for completeness"
- [x] FP-pending proof copy: "Proof linked. Document not yet analyzed."
- [x] Provider refresh avoids false review updates for status aliases and provider data-quality warnings
- [x] Resolved active-status refresh rows are hidden from the current "Court updates to review" queue once the matter already reflects active status
- [x] Shared vertical-local change-signal reviewability policy is used by repository counts, service list/detail enrichment, readiness packets, and future CE context assembly
- [x] Stale preparation packets show a prominent "needs refresh" warning before section facts are displayed
- [x] Source-backed `case_lifecycle` feeds matter header and readiness context; order-backed/timeline disposition evidence prevents stale provider-active/no-next-date copy, while restoration/readmission evidence can reopen the lifecycle to active
- [x] Lifecycle classifier avoids broad false terminals: absence/no-representation or interlocutory allowed/rejected text alone does not mark the whole matter disposed
- [x] Pre-Phase-4 trust guardrails: pure disposition facts are rejected as obligations; mixed disposition/direction candidates are downgraded; terminal packets do not show active no-date warnings; stale-active past hearing warnings are explicit; next-date source labels distinguish eCourts, hearing notes, and manual entries; visible preparation warnings are severity-sorted before the max-three cap; lawyer notes can reopen stale stayed/disposed lifecycle through restoration/relisting/stay-vacated evidence
- [x] Post-write freshness: matter-returning mutations now return detail-grade `case_lifecycle` and reviewable change-signal counts; UI selected/list matter state and visible review counts update immediately after writes with matter-scoped async guards
- [ ] Senior-facing packet summary vs junior-facing task/action list distinction (Section 18.1 Risk B)

### Phase 4: Matter Record Ask V1 — BUILT LOCALLY, TARGET QA NEXT

- [x] Ask about this matter entry point on matter detail
- [x] Ask AI scope control updated: KB is no longer a visible composer scope; users choose workspace/document/project/matter answer boundaries while KB remains backend/CE-applied guidance
- [x] Prerequisite satisfied locally: Phase 4 matter graph context includes source-backed `case_lifecycle`, so Ask AI can distinguish active, stayed, disposed, abated, transferred, and uncertain lifecycle states before answering
- [x] Matter-scoped query envelope through BS to CE: UI sends `matter_id`, BS derives exact linked document scope, overrides client document filters, forces `matter_chat_{matter_id}`, and returns a calm no-linked-documents response instead of widening to all business documents
- [x] Project-scoped query envelope through BS to CE: UI sends `project_id`, BS derives exact linked document scope, overrides client document/KB filters, forces `project_chat_{project_id}`, and returns a calm no-linked-documents response instead of widening to all business documents
- [x] Prompt-visible matter context: BS prepends capped matter title, court, parties/client role, lifecycle, next date, recent timeline, and verified directions before the lawyer question
- [x] Matter session isolation: `matter_chat_` sessions are excluded from generic Ask AI session lists while preserving continuity for the same matter
- [x] Project session isolation: `project_chat_` sessions are excluded from generic Ask AI session lists while preserving continuity for the same project
- [x] Scoped chat session uniqueness: `chat_sessions` now has a unique `(business_id, user_id, session_id)` deployment index with duplicate cleanup, and retry paths handle duplicate-key races without splitting history
- [x] Query retry idempotency: the same Ask AI `idempotency_key` dedupes chat persistence, usage ledger increments, and rate-limit window increments
- [x] Horizontal scope boundary: matter scope resolution now goes through a domain-neutral record-scope resolver registry instead of core query routes importing Legal code directly
- [x] Synchronous timeout guard: strict environments use the effective CE query timeout clamp below the HTTP API edge deadline, returning typed `CE_TIMEOUT` instead of Gateway timeout for slow synchronous answers
- [x] Read-only matter access: retained/plan-locked matters can still use Matter Record Ask while edit/sync/extraction actions remain blocked
- [x] Scoped metadata hardening: matter and project queries strip client KB/document/project metadata so crafted requests cannot widen context
- [x] Compact source coverage display: matter chat answers can show linked document, court timeline, and verified direction counts from response metadata
- [ ] Target-environment browser QA for a real linked matter answer with source citations
- [ ] Source category display beyond compact coverage counts (court data vs document vs authority)
- [ ] Indian Kanoon authority search integration in CE/MCP
- [x] Promotion trigger closed for V1: record-scoped Q&A uses the generic resolver registry; future verticals should register behind that boundary rather than adding core query branches

### Phase 5: Beta Hardening — PARTIALLY STARTED THROUGH QA

- [x] Browser direct-URL cross-business matter isolation checked for the Legal Matter route
- [x] Network-loss error-state behavior checked for Legal Matter detail
- [x] Duplicate CNR import UX checked and fixed
- [x] Concurrent edit behavior checked; current accepted behavior is last-write-wins
- [ ] Broader cross-business matter, document, packet, source snapshot, payment, invoice, and session isolation test pass
- [ ] Provider status normalization backfill for retained snapshots after any future status-keyword change, preserving user-authored notes and links
- [ ] Stable timeline source fingerprint independent of provider array order before scheduled/high-volume refresh
- [ ] Timeline pagination or virtualization before supporting 500+ event matters on mobile
- [ ] Limitation countdown and court-holiday awareness before claiming production-grade deadline safety
- [ ] Repeat duplicate-CNR live browser retest with Chrome/Computer if Browser text entry is blocked by tooling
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

1. Keep Phase 0, Phase 1, and Pre-Phase-3 readiness inputs locked; do not expand import scope before beta feedback.
2. Treat CE Phase 2 linked-order obligation extraction as built for the narrow golden path; the configured MCP catalog is seeded, and each separately serving runtime must refresh tool cache before QA. Next harden async/polling, stale pending-run repair, and production cost accounting.
3. Treat Readiness Augmentation V1 as locally built but runtime/browser-gated: refresh any separate serving MCP cache, then browser-test deterministic-first packet generation, AI section merge, validation downgrade/reject paths, no-score copy, and brief-first Preparation UX.
4. Add export/share beyond copy-as-text and gate AI-generated exports separately from own-data access.
5. Run real eCourts credential certification in parallel, but treat it as external-provider readiness, not a blocker for controlled CE Phase 2.
6. Finish live Razorpay test-mode E2E, seed beta/founding grants, verify target Atlas indexes, and add payment/webhook alerts before live paid access.
7. Keep explicit team RBAC, memberships, seat assignment, and matter-access policies as the next collaboration layer; do not block CE Phase 2 on the full team UI.
8. Treat Matter Record Ask V1 as locally built for scoped Q&A over the matter record; target-browser QA with a real linked matter answer is still required before calling it release-ready. Add Indian Kanoon authority augmentation later as Phase 4.5, not inside record-scoped Ask.
9. Add beta instrumentation, deletion flow, provider cost tracking, and trust/privacy notice before real product beta.
10. Use pilot evidence, not demo excitement, to decide whether to broaden beyond pre-hearing matter readiness.

The product should not go to lawyers as "AI for legal documents." It should go to lawyers as:

> A pre-hearing matter readiness system that imports court status, links your documents, identifies unreviewed obligations, shows what changed, and produces a source-checkable packet before the next date.

That is the narrow wedge with the best chance to become a must-pay workflow.
