# OmInsights Business Service

> Runtime: Python 3.11, FastAPI, MongoDB, JWT  
> Local port: 8005  
> Purpose: authenticated backend core for the OmInsights professional AI workbench

For first-run setup, use the workspace-root `../.env.local` with `../start_all.sh`.
For standalone runs, use this repo's `.env.example` as a reference template and export
values in your shell.

This README is an onboarding map. Architecture law lives in the playbooks:

| File | Use |
|------|-----|
| `../.ai-playbooks/bs-playbook.md` | General Business Service rules, contracts, debt, and infra constraints |
| `../.ai-playbooks/bs-agnostic-core-lld.md` | What belongs in the agnostic backend core |
| `../.ai-playbooks/bs-vertical-depth-lld.md` | How future vertical backend modules plug into the core |
| `../.ai-playbooks/ui-playbook.md` | Frontend contracts the Business Service must preserve |

## Current Product Story

OmInsights is a professional AI workbench. A business owner signs up, registers a business domain, uploads work context, and uses Ask AI with documents, knowledge-base entries, and tool metadata scoped to that business.

The UI today is organized around these surfaces:

| UI Surface | What it gives the user | Business Service role |
|------------|-------------------------|-----------------------|
| Public landing, login, register | Account creation and entry into the product | Auth, JWT, OTP, current-user profile |
| Business registration | Domain/subdomain selection and business profile creation | Domain catalog, registration, business ownership |
| Owner dashboard | Account/workspace snapshot and warm path into work | Business profile, prefetch data, summaries |
| Ask AI | Query workbench with sessions, selected tools, documents, KB, sources, and response metadata | Ask AI proxy to Context Engine, session persistence, summaries |
| My Business workspace | Overview, projects, documents, knowledge base, tools, tool requests, analytics, settings | Generic workspace CRUD and tenant-scoped data |
| Document chat | Document-scoped conversation around an uploaded file | Document metadata plus Ask AI proxy context |
| Admin portal | Operator view of businesses, users, tools, and platform status | Admin APIs and platform management |

The current product is not the old website-crawling enrichment flow. Do not revive the stale "crawl Google Business profile and prefill 80%" story when adding new work. If legacy enrichment remnants appear in code, treat them as legacy unless a current ticket explicitly reactivates that product path.

## What This Service Owns

The Business Service owns the authenticated business platform data layer:

- User registration, login, refresh, logout, OTP, and profile APIs.
- Business registration, ownership, domain catalog, and business profile APIs.
- Projects, documents, storage metadata, and document-processing trigger coordination.
- Knowledge Base CRUD and KB resolution-facing APIs.
- Tool catalog reads, tool requests, custom tool draft/publish/enable flows, and MCP cache invalidation triggers.
- Query, session, style-extraction, and summary proxy surfaces that keep the UI off direct Context Engine calls.
- Admin APIs for business/user/platform management.
- Safe error envelopes and sanitized API responses for the Angular UI.

## What This Service Does Not Own

Keep these outside the Business Service core:

- AI reasoning, prompt assembly, model orchestration, retrieval strategy, and answer generation. That is Context Engine.
- Tool execution. That is Context Engine plus MCP.
- File parsing, chunking, embeddings, and long-running document processing. That is File Processing.
- Frontend state, layout, route guards, and shell composition. That is the Angular UI.
- Domain-specific workflows such as legal cases, medical patients, or tax filings inside the core. Future vertical code must live under `api/verticals/{domain}/` per `bs-vertical-depth-lld.md`.

## Runtime Shape

Local development uses the FastAPI app:

```bash
make run
```

Production deployment uses the CDK stack under `infra/` with separate Lambda
entrypoints for HTTP, scheduled cleanup, and SQS worker triggers. The HTTP
Lambda uses `lambda_handlers/http.py` to wrap the FastAPI app with Mangum, so
FastAPI routes remain the canonical HTTP surface for both local development and
production.

## Local Development Bootstrap

From this repo root:

```bash
make bootstrap
make verify
make run
```

`make bootstrap` creates `./.venv` and installs the pinned runtime plus dev/test dependency set. It prefers a local Python 3.11+/3.12 interpreter, can use `uv` if available, and only falls back to the sibling Context Engine Python when the machine does not have Python 3.11 installed.

Useful commands:

```bash
make run        # FastAPI on http://localhost:8005
make install    # runtime dependencies only
make install-dev # runtime plus test/lint dependencies
make verify     # import app and count routes
make test-unit  # unit tests only; real network/AWS calls are blocked
make test       # same unit-only suite used by CI agents
make lint       # ruff check with current repo behavior
make build      # package Mangum Lambda artifact
make release-check # test + app import + Lambda package + CDK synth
```

`make build` needs Docker plus CodeArtifact pip auth. Run `make setup-codeartifact`
first; the package script will use the configured pip index if `PIP_INDEX_URL`
is not exported.

OpenAPI docs are available locally at:

```text
http://localhost:8005/docs
```

## Environment

Local multi-service secrets belong in workspace-root `../.env.local`; never commit real
secrets. This repo keeps `.env.example` as a standalone/CI reference only.

Common local variables:

```bash
MONGODB_URI=mongodb+srv://...
MONGODB_DATABASE=business-service
JWT_SECRET_KEY=...
FRONTEND_URL=http://localhost:4200
CONTEXT_ENGINE_URL=http://localhost:8000
MCP_SERVER_URL=http://localhost:8001
S3_BUCKET_NAME=...
LEGAL_ORDER_PDF_CONVERSION_TIMEOUT_SECONDS=300
LEGAL_PROVIDER_SYNC_ENABLED=true
LEGAL_ECOURTS_INDIA_API_TOKEN=...
LEGAL_ECOURTS_INDIA_AUTH_MODE=bearer
```

Production secrets and URLs are resolved through core settings/CDK or the owning vertical-local
settings module. The legal court-data provider reads
`LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME`, which the production stack points at
`ominsights/prod/legal/ecourts-india-api-token`; store the real token in Secrets Manager, not in source,
shell history, or tracked `.env` examples. Set `LEGAL_PROVIDER_SYNC_ENABLED=false` only for strict
Legal deployments that intentionally run without live court-provider sync. If adding a new outbound dependency, follow `bs-playbook.md`
Section 10: add config in the owning layer, create an adapter, wire it through the container or vertical-local DI, and use
Secrets Manager/IAM where needed.

## API Contract Summary

The UI expects stable, safe responses.

Canonical success envelope for new endpoints:

```json
{
  "success": true,
  "data": {}
}
```

Canonical error envelope:

```json
{
  "success": false,
  "data": null,
  "message": "Safe error message"
}
```

Some older endpoints still return established shapes such as `{ "success": true, "sessions": [...] }` or tool-catalog-specific metadata. Those are documented as known response-envelope exceptions in `bs-playbook.md`. Do not normalize them casually; preserve the Angular contract unless the ticket explicitly changes both sides.

## Route Groups

Current core route groups:

| Group | Purpose |
|-------|---------|
| `/v1/auth/*` | Auth, profile, token lifecycle |
| `/v1/businesses/*` | Business owner profile, domain catalog, workspace data |
| `/v1/businesses/me/documents*` | Documents and storage metadata |
| `/v1/businesses/me/projects*` | Projects and project-document grouping |
| `/v1/businesses/me/knowledge-base*` | Knowledge Base entry lifecycle, stats, and style extraction |
| `/v1/businesses/me/tool-*` | Tool catalog and tool requests |
| `/v1/businesses/me/custom-*` | Custom tool draft/publish/enable lifecycle |
| `/v1/sessions*` | Ask AI session persistence |
| `/v1/query*` | Context Engine query/session-summary/style proxy |
| `/v1/admin/*` | Internal OmInsights platform-admin operations |
| `/v1/internal/*` | Internal service callbacks and analytics |

Use `/docs` locally for exact request/response schemas.

## Code Map

| Path | Responsibility |
|------|----------------|
| `app.py` | Thin import entrypoint exposing the FastAPI `app` object |
| `app_bootstrap/` | FastAPI factory, CORS, middleware, exception boundary, system routes, and route mounting |
| `lambda_handlers/` | Thin Lambda trigger entrypoints for HTTP, EventBridge cleanup, and SQS workers |
| `api/v1/router.py` | Core v1 route registration |
| `api/v1/auth/dependencies.py` | Auth and tenant-scoping dependencies |
| `api/v1/platform_admin/` | Internal platform-admin route shells for business, user, and support operations |
| `api/v1/platform_admin/dependencies.py` | Platform-admin service providers |
| `api/v1/billing/dependencies.py` | Billing Entitlements scope, entitlement guards, and billing service providers |
| `api/v1/internal/dependencies.py` | Internal service-auth and internal callback service providers |
| `api/v1/owner_workspace/dependencies.py` | Owner workspace request context and route service providers |
| `api/v1/billing/` | Billing/subscription/payment HTTP route shells |
| `api/v1/internal/` | Internal Context Engine callback routes |
| `api/v1/owner_workspace/account/` | Business registration, domain catalog, and owner profile routes |
| `api/v1/owner_workspace/dashboard/` | Owner dashboard attention routes |
| `api/v1/owner_workspace/documents/` | Document upload/list/delete, project, and storage routes |
| `api/v1/owner_workspace/knowledge_base/` | Owner Knowledge Base entry and utility routes |
| `api/v1/owner_workspace/tools/` | Tool catalog, tool config, tool requests, and custom-tool routes |
| `api/v1/owner_workspace/chat_sessions/` | Ask AI session persistence routes |
| `api/v1/owner_workspace/ask_ai/` | Thin Ask AI query and session-summary proxy routes |
| `container.py` | Lazy DI root for core services/repositories/adapters |
| `services/platform_admin/` | Internal operator use cases for `/v1/admin/*` |
| `services/ask_ai/` | Context Engine Ask AI proxy orchestration, scope resolution, observability, and persistence helpers |
| `services/business_profile/` | Business profile, status, and domain-catalog use cases |
| `services/billing_entitlements/` | Billing Entitlements plan, entitlement, usage, rate-limit, subscription, and payment logic |
| `repositories/billing_entitlements/` | Billing Entitlements MongoDB persistence |
| `models/billing_entitlements/` | Billing Entitlements entities and DTOs |
| `adapters/payments/` | Payment provider adapters, currently Razorpay |
| `services/` | Business logic and orchestration |
| `repositories/` | MongoDB access and tenant-scoped persistence |
| `models/` | Pydantic entities and request/response models |
| `services/tools/authoring/` | Custom tool validation, compile, publish helpers |
| `infra/` | CDK deployment stack for the Mangum Lambda |

## Development Rules

- Read the required playbooks before changing backend code.
- Keep the core vertical-agnostic. No legal/medical/finance-specific models or routes in core files.
- Use `Route -> Service -> Repository -> Adapter`; do not skip layers.
- Do not access MongoDB directly from route handlers.
- Do not expose stack traces, connection strings, internal URLs, AWS ARNs, or raw exception text to the UI.
- Scope all business-owned data by authenticated `business_id`.
- Use `datetime.now(timezone.utc)`, not `datetime.utcnow()`.
- Add new vertical backend work only under `api/verticals/{domain}/`.

## Verification

Before declaring backend work complete:

```bash
make verify
make test-unit
```

If a change affects UI-facing contracts, also run the Angular production build:

```bash
cd ../om-insights-ui
npm run build -- --configuration=production
```
