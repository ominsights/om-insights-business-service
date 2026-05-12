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
| Ask AI | Query workbench with sessions, selected tools, documents, KB, sources, and response metadata | Query proxy to Context Engine, session persistence, summaries |
| My Business workspace | Overview, projects, documents, knowledge base, tools, tool requests, analytics, settings | Generic workspace CRUD and tenant-scoped data |
| Document chat | Document-scoped conversation around an uploaded file | Document metadata plus query proxy context |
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

Production deployment uses the Mangum single-Lambda stack under `infra/`.
`handler.py` wraps the FastAPI app, so FastAPI routes are the canonical HTTP surface
for both local development and production.

## Local Development Bootstrap

From this repo root:

```bash
make bootstrap
make verify
make run
```

`make bootstrap` creates `./.venv` and installs the pinned dependency set. It prefers a local Python 3.11+/3.12 interpreter, can use `uv` if available, and only falls back to the sibling Context Engine Python when the machine does not have Python 3.11 installed.

Useful commands:

```bash
make run        # FastAPI on http://localhost:8005
make verify     # import app and count routes
make test-unit  # unit tests only; real network/AWS calls are blocked
make test       # same unit-only suite used by CI agents
make lint       # ruff check with current repo behavior
make build      # package Mangum Lambda artifact
```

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
LEGAL_ECOURTS_INDIA_API_TOKEN=...
LEGAL_ECOURTS_INDIA_AUTH_MODE=bearer
```

Production secrets and URLs are resolved through settings/CDK. The legal court-data provider reads
`LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME`, which the production stack points at
`ominsights/prod/legal/ecourts-india-api-token`; store the real token in Secrets Manager, not in source,
shell history, or tracked `.env` examples. If adding a new outbound dependency, follow `bs-playbook.md`
Section 10: add settings, create an adapter, wire it through the container or vertical-local DI, and use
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
| `/v1/businesses/me/tool-*` | Tool catalog and tool requests |
| `/v1/businesses/me/custom-*` | Custom tool draft/publish/enable lifecycle |
| `/v1/sessions*` | Ask AI session persistence |
| `/v1/query*` | Context Engine query/session-summary/style proxy |
| `/v1/admin/*` | Admin operations |
| `/v1/internal/*` | Internal service callbacks and analytics |

Use `/docs` locally for exact request/response schemas.

## Code Map

| Path | Responsibility |
|------|----------------|
| `app.py` | FastAPI app construction, CORS, middleware, exception handlers |
| `handler.py` | Mangum Lambda entry point and EventBridge cleanup handling |
| `api/v1/router.py` | Core v1 route registration |
| `api/dependencies.py` | FastAPI dependency bridge to the container |
| `api/v1/auth/dependencies.py` | Auth and tenant-scoping dependencies |
| `container.py` | Lazy DI root for core services/repositories/adapters |
| `services/` | Business logic and orchestration |
| `repositories/` | MongoDB access and tenant-scoped persistence |
| `models/` | Pydantic entities and request/response models |
| `services/custom_tools/` | Custom tool validation, compile, publish helpers |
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
cd ../om-insights-admin-portal-ui/admin-portal
npm run build -- --configuration=production
```
