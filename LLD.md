# Design: Business Service Low-Level Design (LLD)

## Overview

This design document produces the authoritative Low-Level Design specification for `om-insights-business-service/`. The LLD codifies every architecture pattern, convention, and scaling rule needed to grow from the current 72 FastAPI routes / 6 Lambda handlers to 100+ APIs and 10+ external integrations without architectural drift.

The LLD is a single markdown file (`om-insights-business-service/LLD.md`) that serves as the prescriptive reference for all future development. It documents what IS (current patterns extracted from the codebase) plus what SHOULD BE (rules for new additions). No code changes are made — the existing service continues working exactly as-is.

### Critical Audit Findings Addressed

| Priority | Finding | LLD Resolution |
|----------|---------|----------------|
| P0 | No `.gitignore` — `.env` with real MongoDB credentials exposed | Configuration Rules mandate `.gitignore`, `.env` never committed |
| P1 | 40 of 72 FastAPI routes have no Lambda handler — grouped Lambda would 404 | Dual-Path Sync Rules with coverage checklist |
| P1 | `document_processing_trigger.py` uses `threading.Thread` — dangerous in Lambda | SQS Consumer Pattern replaces background threads |
| P1 | CDK passes `MONGODB_URI` and `JWT_SECRET_KEY` via `os.environ.get()` — should be Secrets Manager | CDK Pattern mandates Secrets Manager for prod |
| P2 | 4 of 6 Lambda handlers duplicate inline helpers instead of `_shared.py` | Lambda Handler Pattern mandates `_shared.py` usage |

### Design Principles

1. Every pattern has a copy-pasteable code template
2. Vertical-agnostic and domain-agnostic — no legal/CA/consulting references in code logic
3. Strictly AWS-focused: Lambda, API Gateway, S3, SQS, Secrets Manager, SES
4. Grounded in actual codebase file paths, class names, and code snippets

## Architecture

### Request Flow

```
                          ┌──────────────────────────────────────────────┐
                          │              API Gateway (REST)              │
                          │  /v1/auth/*  /v1/businesses/*  /v1/admin/*  │
                          └──────────────┬───────────────────────────────┘
                                         │
                    ┌────────────────────┼────────────────────┐
                    ▼                    ▼                    ▼
           ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
           │  Auth Lambda  │    │ Business     │    │  Admin       │
           │  src/api/auth │    │ Lambda       │    │  Lambda      │
           │  /main.py     │    │ src/api/     │    │  src/api/    │
           │               │    │ business/    │    │  admin/      │
           │               │    │ main.py      │    │  main.py     │
           └──────┬────────┘    └──────┬───────┘    └──────┬───────┘
                  │                    │                    │
                  ▼                    ▼                    ▼
           ┌─────────────────────────────────────────────────────┐
           │              Container (container.py)                │
           │  @lru_cache singleton — survives Lambda warm starts  │
           │  Lazy-init: repos, services, adapters               │
           └──────────────────────┬──────────────────────────────┘
                                  │
                  ┌───────────────┼───────────────┐
                  ▼               ▼               ▼
           ┌────────────┐ ┌────────────┐ ┌────────────────┐
           │  Services   │ │ Repositories│ │   Adapters     │
           │  (logic)    │ │ (MongoDB)   │ │ (S3, SES, etc) │
           └────────────┘ └──────┬──────┘ └────────────────┘
                                 │
                                 ▼
                          ┌────────────┐
                          │  MongoDB   │
                          │  Atlas     │
                          └────────────┘
```

### Layered Architecture (4 layers, no skipping)

```
┌─────────────────────────────────────────────────────────────┐
│  Lambda Handler (src/api/{domain}/main.py)                  │
│  OR FastAPI Route (api/v1/{domain}/routes.py)               │
│  → Auth, request parsing, response building                 │
└──────────────────────────┬──────────────────────────────────┘
                           │  Depends() or direct call
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  Service Layer (services/{feature}_service.py)              │
│  → Business logic, orchestration, domain exceptions         │
│  → Receives repos/adapters via constructor                  │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  Repository Layer (repositories/{entity}_repository.py)     │
│  → MongoDB CRUD, queries, indexes, tenant isolation         │
│  → Receives MongoDBAdapter via constructor                  │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  Adapter Layer (adapters/ + shared_layer)                   │
│  → External I/O: MongoDB, S3, SMTP/SES, httpx              │
└─────────────────────────────────────────────────────────────┘
```

Import direction: routes/handlers → services → repositories → adapters. Never reverse.

### Target File Structure

```
om-insights-business-service/
├── .gitignore                          # ← P0 FIX: Must exist, must exclude .env
├── .env                                # Local dev only — NEVER committed
├── LLD.md                              # ← THIS DOCUMENT (authoritative reference)
├── app.py                              # FastAPI entry point (local dev + legacy Lambda)
├── handler.py                          # Legacy single-Lambda via Mangum (fallback)
├── container.py                        # Unified DI container (@lru_cache singleton)
├── exceptions.py                       # BusinessServiceException hierarchy
├── cdk.json                            # CDK config
├── cdk_app.py                          # CDK app entry point
├── Makefile                            # Build automation
├── metadata.yaml                       # Service metadata
├── pyproject.toml                      # Package config
├── pytest.ini                          # Test config
├── requirements.txt                    # Dependencies
│
├── config/
│   └── settings.py                     # Settings(BaseSettings) — .env for local, Secrets Manager for prod
│
├── models/                             # Pydantic models (entities + request/response)
│   ├── auth.py                         # Auth request/response models
│   ├── business.py                     # Business entity + enums
│   ├── requests.py                     # Business API request/response models
│   ├── user.py                         # CANONICAL: User, UserRole, UserStatus, Session, OTPCode
│   ├── knowledge_base.py              # KB entry response models + enums
│   ├── kb_requests.py                 # KB API request/response models
│   └── tools/
│       ├── document.py                # Document + DocumentChunk models
│       └── tool_request.py            # ToolRequest model
│
├── services/                           # Business logic (stateless, constructor-injected)
│   ├── auth_service.py
│   ├── registration_service.py
│   ├── profile_service.py
│   ├── status_service.py
│   ├── document_service.py
│   ├── project_service.py
│   ├── knowledge_base_service.py
│   ├── tool_service.py
│   ├── tool_request_service.py
│   ├── tool_catalog_service.py
│   ├── custom_tool_service.py
│   └── document_processing_trigger.py  # ← P1: Replace threading.Thread with SQS in prod
│
├── repositories/                       # Data access (one per MongoDB collection)
│   ├── business_repository.py
│   ├── user_repository.py             # UserRepository + SessionRepository + OTPRepository
│   ├── document_repository.py
│   ├── project_repository.py
│   ├── knowledge_base_repository.py
│   ├── tool_request_repository.py
│   └── custom_tool_repository.py      # Cross-database: writes to mcp-server.tools
│
├── adapters/                           # External I/O
│   └── email_adapter.py               # SMTP (dev) / SES (prod)
│
├── api/                                # FastAPI routes (local dev source of truth)
│   ├── dependencies.py                # Thin wrappers: get_{service}() → Container
│   ├── routes.py
│   └── v1/
│       ├── router.py                  # Combines all sub-routers under /v1
│       ├── auth/
│       │   ├── routes.py              # /v1/auth/* (12 endpoints)
│       │   └── dependencies.py        # get_current_user, get_current_admin
│       ├── user/
│       │   ├── routes.py              # /v1/businesses/* (30+ endpoints)
│       │   ├── kb_routes.py           # /v1/business/{id}/knowledge-base/*
│       │   └── session_routes.py      # /v1/sessions/*
│       └── admin/
│           └── routes.py              # /v1/admin/* (8 endpoints)
│
├── src/                                # Lambda handlers (production entry points)
│   ├── api/
│   │   ├── _shared.py                 # ← CANONICAL: @handle_errors, require_auth, ok(), etc.
│   │   ├── auth/main.py              # Auth Lambda handler (USES _shared.py ✓)
│   │   ├── business/main.py          # Business Lambda handler (NEEDS migration to _shared.py)
│   │   ├── documents/main.py         # Documents Lambda handler (NEEDS migration to _shared.py)
│   │   ├── knowledge_base/main.py    # KB Lambda handler (NEEDS migration to _shared.py)
│   │   ├── admin/main.py             # Admin Lambda handler (NEEDS migration to _shared.py)
│   │   └── health_check/main.py      # Health check (standalone, no _shared.py needed)
│   └── events/                        # ← FUTURE: SQS consumers
│       └── sqs/
│           └── doc_processing/main.py # ← FUTURE: Replace threading.Thread
│
├── cdk_business_service/               # CDK infrastructure
│   ├── cdk_business_stack.py          # Stack definition (Lambdas + API Gateway)
│   └── constructs/
│       ├── om_lambda.py               # OmLambda construct (chainable permissions)
│       └── om_api_stack.py            # OmApiStack base (API GW + Layer + helpers)
│
├── scripts/
│   └── setup_mongodb_indexes.py
│
└── tests/
    ├── conftest.py                    # Shared fixtures
    ├── test_{service}.py              # Unit tests per service
    └── test_api_integration.py        # Integration tests via TestClient
```

## Components and Interfaces

### 1. Lambda Handler Pattern (Canonical)

Every Lambda handler MUST use `@handle_errors` and shared utilities from `src/api/_shared.py`. No inline `_authed()`, `_body()`, `_resp()` duplicates.

**Canonical handler signature:**

```python
# src/api/{domain}/main.py

from src.api._shared import (
    handle_errors, require_auth, require_admin, require_business,
    parse_body, get_path_param, get_query_params,
    ok, created, error_response, from_service_result,
)


@handle_errors
def handler(event, context, request_id=""):
    """
    {Domain} Lambda — dispatches by method + path.
    
    request_id is injected by @handle_errors from X-Correlation-Id
    or API Gateway requestContext.requestId.
    """
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    c = get_container()
    method = event.get("httpMethod", "GET")
    path = event.get("path", "")
    body = parse_body(event)
    qp = get_query_params(event)

    # ── Authenticated routes ──────────────────────────────────
    user = require_auth(event, c.auth_service)
    bid = require_business(user)

    # GET /v1/{domain}/resource
    if method == "GET" and path.endswith("/resource"):
        result = c.my_service.get_resource(bid)
        if not result:
            return error_response(404, "NOT_FOUND", "Resource not found", request_id)
        return ok({"success": True, "data": result}, request_id)

    # POST /v1/{domain}/resource
    if method == "POST" and path.endswith("/resource"):
        from models.requests import CreateResourceRequest
        result = c.my_service.create_resource(bid, CreateResourceRequest(**body))
        return created({"success": True, "data": result}, request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)
```

**What `@handle_errors` catches (from `_shared.py`):**

| Exception | HTTP Status | Error Code |
|-----------|-------------|------------|
| `AuthError` | 401 | `INVALID_TOKEN` |
| `ForbiddenError` | 403 | `FORBIDDEN` |
| `NoBusinessError` | 404 | `NO_BUSINESS` |
| `ValueError` | 400 | `VALIDATION_ERROR` |
| `Exception` (catch-all) | 500 | `INTERNAL_ERROR` |

**What `from_service_result()` maps (from `_shared.py`):**

| Service Error Code | HTTP Status |
|-------------------|-------------|
| `EMAIL_EXISTS`, `PHONE_EXISTS` | 409 |
| `INVALID_CREDENTIALS` | 401 |
| `ACCOUNT_SUSPENDED` | 403 |
| `TOO_MANY_ATTEMPTS`, `RATE_LIMITED` | 429 |
| `OTP_EXPIRED`, `INVALID_OTP`, `INVALID_PASSWORD` | 400 |
| `USER_NOT_FOUND` | 404 |

**Current compliance status:**

| Handler | Uses `_shared.py` | Status |
|---------|-------------------|--------|
| `src/api/auth/main.py` | ✅ Yes | Compliant |
| `src/api/business/main.py` | ❌ No — inline `_authed()`, `_body()`, `_resp()` | Needs migration |
| `src/api/documents/main.py` | ❌ No — inline helpers | Needs migration |
| `src/api/knowledge_base/main.py` | ❌ No — inline helpers | Needs migration |
| `src/api/admin/main.py` | ❌ No — inline helpers | Needs migration |
| `src/api/health_check/main.py` | N/A — standalone, no auth | Exempt |

### 2. Dual-Path Sync Rules (FastAPI + Lambda)

The service has two entry points that MUST stay in sync:

| Path | Purpose | Deployed Where |
|------|---------|----------------|
| `api/v1/{domain}/routes.py` (FastAPI) | Source of truth for business logic, local dev | NOT deployed to Lambda in grouped architecture |
| `src/api/{domain}/main.py` (Lambda) | Production entry points | Deployed via CDK as individual Lambdas |
| `handler.py` (Mangum) | Legacy single-Lambda fallback | Optional fallback deployment |

**Rules:**

1. FastAPI routes are the source of truth for endpoint behavior during local development
2. Lambda handlers are the production entry points and MUST cover every endpoint the corresponding FastAPI route group covers
3. When adding a new endpoint, add it to BOTH the FastAPI route AND the Lambda handler
4. `app.py` (FastAPI) is NOT deployed in the grouped-Lambda architecture — only `src/api/*/main.py` handlers are deployed
5. Both paths call the same service methods — business logic lives in `services/`, never in routes or handlers

**Sync checklist (run after every endpoint change):**

```bash
# 1. Count FastAPI routes
python3 -c "from app import app; print(f'FastAPI routes: {len(app.routes)}')"

# 2. Verify Lambda handler covers the new endpoint
# (manual: check that src/api/{domain}/main.py has a matching if-branch)

# 3. Run make verify
make verify
```

**Current dual-path coverage gap (P1 audit finding):**

The FastAPI app has 72 routes. Lambda handlers currently cover approximately 32 of those. The remaining 40 routes (primarily sessions, tool catalog, custom tools, document upload) will 404 in the grouped-Lambda deployment. These must be added to the appropriate Lambda handler before production deployment.

### 3. External Integration Pattern

Every external integration follows the adapter pattern. Adapters live in `adapters/` and are registered in `container.py`.

**Canonical adapter template:**

```python
# adapters/{name}_adapter.py

import httpx

from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class PaymentAdapter:
    """
    Adapter for payment provider integration.
    
    Receives config via constructor from Container.
    Never reads env vars directly.
    """

    def __init__(self, api_key: str, base_url: str, webhook_secret: str):
        self._api_key = api_key
        self._base_url = base_url
        self._webhook_secret = webhook_secret
        self._client = httpx.Client(
            base_url=base_url,
            timeout=httpx.Timeout(5.0),  # 5s for external APIs
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )

    def create_checkout(self, amount: int, currency: str, metadata: dict) -> dict:
        """Create a checkout session. Returns provider response or error dict."""
        try:
            response = self._client.post("/v1/checkout/sessions", json={
                "amount": amount,
                "currency": currency,
                "metadata": metadata,
            })
            response.raise_for_status()
            return {"success": True, "data": response.json()}
        except httpx.TimeoutException:
            logger.error("Payment API timeout", operation="create_checkout")
            return {"success": False, "error": "Payment service timeout"}
        except httpx.HTTPStatusError as e:
            logger.error("Payment API error", status=e.response.status_code,
                         body=e.response.text[:300])
            return {"success": False, "error": "Payment service error"}
        except Exception as e:
            logger.error("Payment adapter error", error=str(e))
            return {"success": False, "error": "Unexpected payment error"}

    def verify_webhook(self, payload: bytes, signature: str) -> bool:
        """Verify webhook signature. Returns True if valid."""
        import hmac
        import hashlib
        expected = hmac.new(
            self._webhook_secret.encode(), payload, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)
```

**Container registration:**

```python
# container.py
@property
def payment_adapter(self):
    if self._payment_adapter is None:
        from adapters.payment_adapter import PaymentAdapter
        self._payment_adapter = PaymentAdapter(
            api_key=self.settings.payment_api_key,
            base_url=self.settings.payment_base_url,
            webhook_secret=self.settings.payment_webhook_secret,
        )
    return self._payment_adapter
```

**CDK permissions:**

```python
# cdk_business_stack.py
billing = (
    self.create_lambda("Billing", code="src/api/billing", timeout=15, extra_env=db_env)
    .grant_secrets_read("ominsights/billing/")
)
self.add_proxy_route(self.v1, "billing", billing)
```

**Rules:**

- Adapters MUST use `httpx.Client` with explicit timeouts (5s external, 2s internal service-to-service)
- Adapters MUST handle exceptions internally — never propagate raw HTTP errors to the service layer
- Adapters MUST receive config via constructor from Container — never read env vars directly
- Webhook handlers MUST verify signatures and MUST be idempotent via a unique event ID
- All outbound HTTP calls MUST forward `X-Correlation-Id` for tracing
- Adapters return `{"success": True/False, ...}` dicts — services interpret the result

### 4. SQS Consumer Pattern

SQS consumers replace background threads (P1 audit finding: `document_processing_trigger.py` uses `threading.Thread`).

**Canonical SQS consumer template:**

```python
# src/events/sqs/{name}/main.py

import json

from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


def handler(event, context):
    """
    SQS consumer for {name}.
    
    Processes batch of SQS messages with partial failure reporting.
    Each record is processed independently — failures don't block others.
    """
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    c = get_container()
    failed_ids = []

    for record in event.get("Records", []):
        message_id = record["messageId"]
        try:
            body = json.loads(record["body"])

            # Idempotency check — skip if already processed
            dedup_key = body.get("dedup_key") or message_id
            if c.my_repo.exists_by_dedup_key(dedup_key):
                logger.info("Skipping duplicate", message_id=message_id, dedup_key=dedup_key)
                continue

            # Process the message
            c.my_service.process(body)

            logger.info("Processed SQS message", message_id=message_id)

        except Exception as e:
            logger.error("SQS message failed", message_id=message_id, error=str(e))
            failed_ids.append({"itemIdentifier": message_id})

    # Partial batch failure reporting
    return {"batchItemFailures": failed_ids}
```

**CDK wiring:**

```python
# cdk_business_stack.py
from aws_cdk import aws_sqs as sqs

# Create queue
doc_queue = sqs.Queue(self, "DocProcessingQueue",
    visibility_timeout=Duration.seconds(300),
    retention_period=Duration.days(7),
)

# Create consumer Lambda
doc_processor = (
    self.create_lambda("DocProcessor", code="src/events/sqs/doc_processing",
                       timeout=120, memory_size=1024, extra_env=db_env)
    .grant_s3_read_write("ominsights-documents")
    .register_sqs_source(doc_queue)
)

# Grant producer Lambda permission to send
documents.grant_sqs_send(doc_queue.queue_arn, url_env_var="DOC_QUEUE_URL")
```

**Rules:**

- Placement: `src/events/sqs/{name}/main.py`
- MUST use partial batch failure reporting via `{"batchItemFailures": [...]}`
- MUST wrap each record in try/except and collect failed `messageId`s
- MUST check idempotency via dedup key in MongoDB before processing
- Timeout: 60-300s depending on workload
- Memory: 512-1024 MB depending on workload
- CDK: use `register_sqs_source(queue)` on OmLambda construct

### 5. Service + Repository Pattern

**Canonical service template:**

```python
# services/{feature}_service.py

from typing import Optional

from repositories.my_repository import MyRepository
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class MyFeatureService:
    """
    Service for {feature} operations.
    
    Stateless. Receives repos via constructor. Raises domain exceptions.
    Never imports FastAPI. Never raises HTTPException.
    """

    def __init__(self, my_repo: MyRepository):
        self._repo = my_repo

    def get_item(self, business_id: str, item_id: str) -> Optional[dict]:
        doc = self._repo.find_by_id(item_id, business_id)
        if not doc:
            return None
        return self._to_response(doc)

    def create_item(self, business_id: str, data: dict) -> dict:
        import uuid
        from datetime import datetime, timezone

        item_id = f"item_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)

        doc = {
            "_id": item_id,
            "item_id": item_id,
            "business_id": business_id,
            **data,
            "created_at": now,
            "updated_at": now,
        }
        self._repo.insert(doc)
        logger.info("Item created", business_id=business_id, item_id=item_id)
        return self._to_response(doc)

    def _to_response(self, doc: dict) -> dict:
        """Convert MongoDB document to API response dict."""
        return {
            "item_id": doc.get("item_id"),
            "business_id": doc.get("business_id"),
            "created_at": doc.get("created_at"),
        }
```

**Canonical repository template:**

```python
# repositories/{entity}_repository.py

import re
from typing import Optional, Dict, Any, List, Tuple

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class MyEntityRepository:
    """
    Repository for {entity} CRUD operations.
    
    Wraps the `{collection}` collection. All queries scoped by business_id.
    """

    COLLECTION_NAME = "my_entities"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        indexes = [
            {"keys": [("business_id", 1)], "unique": False},
            {"keys": [("entity_id", 1)], "unique": True},
        ]
        try:
            self._mongodb.ensure_collection_exists(self._collection, indexes)
        except Exception as e:
            logger.warning("Index creation warning", collection=self._collection, error=str(e))

    def insert(self, doc: Dict[str, Any]) -> None:
        self._mongodb.insert_one(self._collection, doc)

    def find_by_id(self, entity_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        return self._mongodb.find_one(self._collection, {
            "_id": entity_id, "business_id": business_id,
        })

    def find_by_business(self, business_id: str, page: int = 1,
                         page_size: int = 20) -> Tuple[List[Dict], int]:
        """Paginated listing with native MongoDB sort/skip/limit."""
        query = {"business_id": business_id}
        collection = self._mongodb.get_collection(self._collection)
        total = collection.count_documents(query)
        skip = (page - 1) * page_size
        cursor = collection.find(query).sort("created_at", -1).skip(skip).limit(page_size)
        return list(cursor), total

    def search(self, business_id: str, query_text: str) -> List[Dict]:
        """Search with regex-escaped user input."""
        escaped = re.escape(query_text)
        collection = self._mongodb.get_collection(self._collection)
        return list(collection.find({
            "business_id": business_id,
            "name": {"$regex": escaped, "$options": "i"},
        }).limit(20))

    def delete(self, entity_id: str, business_id: str) -> bool:
        result = self._mongodb.get_collection(self._collection).delete_one({
            "_id": entity_id, "business_id": business_id,
        })
        return result.deleted_count > 0
```

**Container registration:**

```python
# container.py — add lazy properties
@property
def my_entity_repo(self):
    if self._my_entity_repo is None:
        from repositories.my_entity_repository import MyEntityRepository
        self._my_entity_repo = MyEntityRepository(self.mongodb)
    return self._my_entity_repo

@property
def my_feature_service(self):
    if self._my_feature_service is None:
        from services.my_feature_service import MyFeatureService
        self._my_feature_service = MyFeatureService(self.my_entity_repo)
    return self._my_feature_service
```

**Dependency provider:**

```python
# api/dependencies.py
def get_my_feature_service():
    return get_container().my_feature_service
```

**Rules:**

- Services are stateless — no instance variables that change between requests
- Services return typed Pydantic models or dicts — never raw MongoDB documents
- Services raise domain exceptions — never `HTTPException`
- Services NEVER import FastAPI — they don't know they're behind an HTTP API
- Repositories use native MongoDB pagination: `sort().skip().limit()`
- Repositories MUST escape regex: `re.escape(user_input)`
- Repositories scope all queries by `business_id` for tenant isolation
- Import direction: routes → services → repositories → adapters (never reverse)

### 6. CDK Pattern

**Current CDK stack (`cdk_business_stack.py`):**

```python
class CdkBusinessStack(OmApiStack):

    def om_build(self):
        env = self.environment

        # ⚠️ P1 AUDIT FINDING: These MUST come from Secrets Manager in prod
        # Current (WRONG for prod):
        #   "MONGODB_URI": os.environ.get("MONGODB_URI", ""),
        # Correct (prod):
        #   Use grant_secrets_read() + runtime fetch from Secrets Manager
        db_env = {
            "MONGODB_URI": os.environ.get("MONGODB_URI", ""),
            "MONGODB_DATABASE": "business-service",
            "JWT_SECRET_KEY": os.environ.get("JWT_SECRET_KEY", ""),
        }

        # ── Health Check ──────────────────────────────────────
        health = self.create_lambda("HealthCheck", code="src/api/health_check",
                                    timeout=10, memory_size=256, extra_env=db_env)
        self.api.root.add_method("GET", self._integration(health))
        self.api.root.add_resource("health").add_method("GET", self._integration(health))

        # ── Auth ──────────────────────────────────────────────
        auth = self.create_lambda("Auth", code="src/api/auth",
                                  timeout=15, extra_env=db_env)
        self.add_proxy_route(self.v1, "auth", auth)

        # ── Business ──────────────────────────────────────────
        business = self.create_lambda("Business", code="src/api/business",
                                      timeout=30, extra_env=db_env)
        self.add_proxy_route(self.v1, "businesses", business)

        # ── Documents ─────────────────────────────────────────
        documents = (
            self.create_lambda("Documents", code="src/api/documents",
                               timeout=30, extra_env=db_env)
            .grant_s3_read_write(os.environ.get("S3_BUCKET", "ominsights-documents"))
        )

        # ── Knowledge Base ────────────────────────────────────
        kb = self.create_lambda("KnowledgeBase", code="src/api/knowledge_base",
                                timeout=30, extra_env=db_env)
        self.add_proxy_route(self.v1, "business", kb)

        # ── Admin ─────────────────────────────────────────────
        admin = self.create_lambda("Admin", code="src/api/admin",
                                   timeout=30, extra_env=db_env)
        self.add_proxy_route(self.v1, "admin", admin)
```

**Adding a new Lambda (canonical pattern):**

```python
# In om_build():
my_feature = (
    self.create_lambda("MyFeature", code="src/api/my_feature",
                       timeout=30, extra_env=db_env)
    .grant_s3_read_write("my-bucket")           # If needs S3
    .grant_secrets_read("ominsights/my_feature/") # If needs secrets
    .grant_ses_send()                             # If needs email
    .grant_sqs_send(queue_arn)                    # If needs SQS
)
self.add_proxy_route(self.v1, "my-feature", my_feature)
```

**OmLambda defaults (from `om_lambda.py`):**

| Parameter | Default | Override When |
|-----------|---------|---------------|
| `runtime` | Python 3.11 | Never |
| `memory_size` | 512 MB | Health check: 256 MB, SQS consumers: 1024 MB |
| `timeout` | 10s | Auth: 15s, API: 30s, SQS: 60-300s |
| `log_retention` | dev: 3 days, staging: 1 month, prod: 3 months | Never |

**API Gateway settings (from `om_api_stack.py`):**

- Throttling: 100 req/s rate, 200 burst
- CORS: All origins (dev), restricted (prod)
- Allowed headers: `Content-Type`, `Authorization`, `X-Correlation-Id`
- Logging: INFO level, data trace enabled (non-prod)

**Secrets Manager migration (P1 fix):**

```python
# BEFORE (current — insecure for prod):
db_env = {
    "MONGODB_URI": os.environ.get("MONGODB_URI", ""),
    "JWT_SECRET_KEY": os.environ.get("JWT_SECRET_KEY", ""),
}

# AFTER (correct for prod):
# 1. Store secrets in Secrets Manager: ominsights/business-service/mongodb-uri
# 2. Grant read access:
auth.grant_secrets_read("ominsights/business-service/")
# 3. Fetch at runtime in container.py:
#    boto3.client("secretsmanager").get_secret_value(SecretId="ominsights/business-service/mongodb-uri")
```

## Data Models

### MongoDB Collections (owned by business-service database)

| Collection | Repository | Primary Key | Tenant Scope |
|------------|-----------|-------------|--------------|
| `businesses` | `BusinessRepository` | `business_id` | Self (is the tenant) |
| `users` | `UserRepository` | `user_id` | `business_id` |
| `sessions` | `SessionRepository` | `session_id` | `user_id` |
| `otp_codes` | `OTPRepository` | Auto-generated | `phone` (email) |
| `documents` | `DocumentRepository` | `document_id` | `business_id` |
| `projects` | `ProjectRepository` | `project_id` | `business_id` |
| `knowledge_base_entries` | `KnowledgeBaseRepository` | `entry_id` | `business_id` |
| `tool_requests` | `ToolRequestRepository` | `request_id` | `business_id` |
| `chat_sessions` | Direct collection access | `session_id` | `business_id` + `user_id` |

### Cross-database collection (mcp-server database)

| Collection | Repository | Access Pattern |
|------------|-----------|----------------|
| `mcp-server.tools` | `CustomToolRepository` | Read/Write for custom tools (scoped by `business_id`) |

### Entity Model Pattern (MongoDB-backed)

All entity models extend `MongoModel` from `shared_layer.model`:

```python
from shared_layer.model import MongoModel

class MyEntity(MongoModel):
    _mongo_id_field = "entity_id"  # Maps to MongoDB _id

    entity_id: str = Field(...)
    business_id: str = Field(...)
    name: str = Field(..., min_length=2, max_length=100)
    status: str = Field(default="active")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
```

### Request/Response Model Pattern

```python
from pydantic import BaseModel, Field, ConfigDict, field_validator

class CreateMyEntityRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {...}})

    name: str = Field(..., min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return v.strip()
```

### Key Data Rules

- `datetime.now(timezone.utc)` everywhere — NEVER `datetime.utcnow()`
- `Field(...)` for required, `Field(None)` for optional
- `@field_validator` (Pydantic v2) — NEVER `@validator` (v1)
- Phone numbers normalized to `+{country_code}{number}` in validators
- `models/user.py` is CANONICAL for `User`, `UserRole`, `UserStatus`, `Session`, `OTPCode`

## Error Handling

### Exception Hierarchy

```
OmInsightsException (shared_layer/exceptions.py)
└── BusinessServiceException (exceptions.py)
    ├── BusinessNotFoundException       → BS-NFD-001 → 404
    ├── BusinessAlreadyExistsException  → BS-CNF-001 → 409
    ├── InvalidStatusTransitionException → BS-VAL-001 → 400
    ├── CustomToolLimitExceededException → BS-CTL-001 → 400
    └── CustomToolNameConflictException  → BS-CTL-002 → 409
```

### Error Code Format

`BS-{CATEGORY}-{NUMBER}`

| Category | Meaning | Example |
|----------|---------|---------|
| `NFD` | Not Found | `BS-NFD-001` |
| `CNF` | Conflict | `BS-CNF-001` |
| `VAL` | Validation | `BS-VAL-001` |
| `CTL` | Custom Tool Limit | `BS-CTL-001` |
| `GEN` | General | `BS-GEN-001` |

### Adding a New Exception

```python
# 1. Define in exceptions.py
class MyNewException(BusinessServiceException):
    def __init__(self, entity_id: str):
        super().__init__(
            message=f"Something went wrong: {entity_id}",
            stage="my_operation",
            component="MyService",
            details={"entity_id": entity_id},
        )

# 2. Register in register_business_exceptions()
ErrorCodeRegistry.register_batch({
    MyNewException: ("BS-XXX-001", 400),
})
```

### Error Handling in Lambda Handlers

The `@handle_errors` decorator in `_shared.py` catches all exceptions and returns safe error responses. Stack traces are logged internally but NEVER returned to the client.

### Error Handling in FastAPI Routes

The `@api_handler()` decorator from `shared_layer.exceptions` handles exception → HTTP response conversion using the `ErrorCodeRegistry`.

### Rules

- Services raise domain exceptions — NEVER `HTTPException`
- Routes catch via `@api_handler()` (FastAPI) or `@handle_errors` (Lambda)
- Error responses MUST never leak stack traces, internal paths, or MongoDB details
- Every new exception MUST be registered with `ErrorCodeRegistry`

## Security Rules

### JWT Validation

```python
# Auth flow:
# 1. Client sends: Authorization: Bearer <token>
# 2. Handler calls: require_auth(event, auth_service)  [Lambda]
#    or: Depends(get_current_user)                      [FastAPI]
# 3. auth_service.validate_access_token(token) decodes JWT

# JWT config:
# Algorithm: HS256
# Secret: JWT_SECRET_KEY (from Settings / Secrets Manager)
# Access token TTL: 24 hours
# Refresh token TTL: 7 days
```

### JWT Claims

| Claim | Type | Description |
|-------|------|-------------|
| `sub` | `str` | User ID |
| `email` | `str` | User email |
| `role` | `str` | `business_owner`, `admin`, `super_admin` |
| `business_id` | `str\|null` | Associated business (null if not registered) |
| `tier` | `str` | Subscription tier: `free`, `pro`, `enterprise` |
| `vertical` | `str` | Business vertical: `legal`, `ca`, `general` |
| `type` | `str` | `access` or `refresh` |
| `iat` | `datetime` | Issued at |
| `exp` | `datetime` | Expiration |

### Authorization Checks

```python
# Business owner: has valid token + business_id in JWT
user = require_auth(event, auth_service)
bid = require_business(user)  # Raises NoBusinessError if no business_id

# Admin: has valid token + role is admin/super_admin
user = require_admin(event, auth_service)  # Raises ForbiddenError if not admin
```

### Security Rules

1. Secrets in Secrets Manager for prod, `.env` for local only
2. `.env` MUST be in `.gitignore` — NEVER committed (P0 audit finding)
3. `re.escape()` for ALL user input in MongoDB `$regex` queries
4. Error responses MUST never leak stack traces or internal paths
5. Pydantic models MUST use `Field(...)` with `min_length`, `max_length`, `@field_validator`
6. Password hashing: bcrypt via `bcrypt.hashpw()` / `bcrypt.checkpw()`
7. OTP hashing: bcrypt (same as passwords)
8. Token hashing for storage: SHA-256 via `hashlib.sha256()`

## Logging Rules

### Setup

```python
# At module level in every file:
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")
```

### Structured Logging

```python
# ✅ Correct — structured kwargs
logger.info("Business registered", business_id=bid, user_id=uid)
logger.error("Registration failed", error=str(e), business_id=bid)

# ❌ WRONG — f-strings in log messages
logger.info(f"Business {bid} registered by {uid}")
```

### PII Redaction

```python
# ✅ Correct — redacted
logger.info("Email OTP sent", email=email[:3] + "***", purpose=purpose)
logger.info("Created OTP", phone=otp.phone[-4:], purpose=otp.purpose)

# ❌ WRONG — full PII in logs
logger.info("OTP sent", email="user@example.com", phone="+919876543210")
```

### Log Levels

| Level | When | Example |
|-------|------|---------|
| `DEBUG` | Dev-only verbose output | Query parameters, full request bodies |
| `INFO` | Normal operations | "Business registered", "Document uploaded" |
| `WARNING` | Recoverable issues | "Cache invalidation failed (non-fatal)", "Index creation warning" |
| `ERROR` | Unhandled failures | "Unhandled error", "S3 upload failed" |

### Request ID / Correlation ID

Lambda handlers get `request_id` from `@handle_errors` decorator (extracted from `X-Correlation-Id` header or API Gateway `requestContext.requestId`). Include in all request-handling logs:

```python
logger.info("Processing request", request_id=request_id, method=method, path=path)
```

## Testing Rules

### Test Structure

```
tests/
├── conftest.py                    # Shared fixtures
│   ├── mock_mongodb               # Mock MongoDBAdapter
│   ├── mock_container             # Mock Container with all services
│   ├── test_client                # FastAPI TestClient with mocked deps
│   └── sample_user / sample_business  # Test data factories
│
├── test_auth_service.py           # Unit tests for AuthService
├── test_profile_service.py        # Unit tests for ProfileService
├── test_registration_service.py   # Unit tests for RegistrationService
├── test_status_service.py         # Unit tests for StatusService
├── test_document_service.py       # Unit tests for DocumentService
├── test_knowledge_base_service.py # Unit tests for KnowledgeBaseService
├── test_custom_tool_service.py    # Unit tests for CustomToolService
│
├── test_api_integration.py        # Integration tests via FastAPI TestClient
│
└── test_lambda_handlers.py        # Lambda handler tests with synthetic events
```

### Unit Test Pattern (mock at repository boundary)

```python
# tests/test_profile_service.py
from unittest.mock import MagicMock
from services.profile_service import ProfileService


def test_get_profile_returns_response():
    mock_repo = MagicMock()
    mock_repo.get_by_id.return_value = MagicMock(
        business_id="test_biz_001",
        business_name="Test Business",
        # ... other fields
    )
    service = ProfileService(business_repo=mock_repo)

    result = service.get_profile("test_biz_001")

    assert result is not None
    assert result.business_id == "test_biz_001"
    mock_repo.get_by_id.assert_called_once_with("test_biz_001")


def test_get_profile_returns_none_when_not_found():
    mock_repo = MagicMock()
    mock_repo.get_by_id.return_value = None
    service = ProfileService(business_repo=mock_repo)

    result = service.get_profile("nonexistent")

    assert result is None
```

### Lambda Handler Test Pattern

```python
# tests/test_lambda_handlers.py
import json
from unittest.mock import patch, MagicMock


def _make_event(method="GET", path="/v1/auth/me", headers=None, body=None):
    """Build a synthetic API Gateway proxy event."""
    return {
        "httpMethod": method,
        "path": path,
        "headers": headers or {"Authorization": "Bearer test-token"},
        "body": json.dumps(body) if body else "",
        "pathParameters": {},
        "queryStringParameters": {},
        "requestContext": {"requestId": "test-req-123"},
    }


@patch("container.get_container")
def test_auth_me_returns_user(mock_get_container):
    mock_container = MagicMock()
    mock_container.auth_service.validate_access_token.return_value = {
        "sub": "user_123", "role": "business_owner", "business_id": "biz_001",
    }
    mock_container.auth_service.get_current_user.return_value = {
        "user": {"user_id": "user_123", "email": "test@example.com"},
    }
    mock_get_container.return_value = mock_container

    from src.api.auth.main import handler
    result = handler(_make_event("GET", "/v1/auth/me"), {})

    assert result["statusCode"] == 200
    body = json.loads(result["body"])
    assert body["success"] is True
```

### Integration Test Pattern

```python
# tests/test_api_integration.py
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock


@patch("container.get_container")
def test_get_my_business(mock_get_container):
    mock_container = MagicMock()
    # ... setup mock services
    mock_get_container.return_value = mock_container

    from app import app
    client = TestClient(app)

    response = client.get("/v1/businesses/me",
        headers={"Authorization": "Bearer test-token"})

    assert response.status_code == 200
```

### Rules

- Mock at the repository boundary — don't mock MongoDB directly
- Services are testable because they receive repos via constructor
- Use `pytest-asyncio` for async service methods
- Lambda handler tests use synthetic API Gateway events
- Integration tests use `TestClient` from FastAPI with mocked Container
- `conftest.py` provides shared fixtures for mock repos and Container

## Configuration Rules

### Settings Class (`config/settings.py`)

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8",
        case_sensitive=False, extra="ignore",
    )

    # Required — no default. Deployment fails if missing.
    mongodb_uri: str
    jwt_secret_key: str

    # Optional — sensible defaults
    environment: str = "dev"
    mongodb_database: str = "business-service"
    smtp_user: Optional[str] = None
    context_engine_url: str = "http://localhost:8000"

@lru_cache
def get_settings() -> Settings:
    return Settings()
```

### Rules

1. All config in `config/settings.py` as `Settings(BaseSettings)` fields
2. `.env` for local dev only — NEVER committed (must be in `.gitignore`)
3. Prod secrets from Secrets Manager via CDK `grant_secrets_read()`
4. Naming: `UPPERCASE_WITH_UNDERSCORES` in env vars, `lowercase_with_underscores` in Python
5. `@lru_cache` on `get_settings()` for Lambda warm start reuse
6. Required fields have no default (deployment fails if missing)
7. Optional fields use `Optional[str] = None`

### `.gitignore` (P0 fix — MUST exist)

```gitignore
# Environment
.env
.env.*

# Python
__pycache__/
*.pyc
*.pyo
.pytest_cache/
.ruff_cache/

# Build
build/
dist/
*.egg-info/

# IDE
.idea/
.vscode/
*.swp

# CDK
cdk.out/

# Logs
*.log

# OS
.DS_Store
```

## Testing Strategy

### PBT Applicability Assessment

Property-based testing is NOT applicable to this feature. The deliverable is a single documentation file (`LLD.md`) — there is no functional code to test with generated inputs. All 55 acceptance criteria are documentation requirements ("THE LLD SHALL specify...") that verify document content, not code behavior.

**Appropriate testing approach:** Smoke tests that verify the LLD document contains each required section, pattern, and specification. These are simple presence checks, not property-based tests.

### Verification Approach

Since this feature produces a documentation artifact (no code changes), verification is:

1. **Content completeness**: Each of the 11 requirements has its acceptance criteria addressed in the LLD
2. **Accuracy**: Code templates in the LLD match actual codebase patterns (real file paths, real class names)
3. **Audit findings**: All 5 P0/P1/P2 findings are explicitly addressed with resolution paths
4. **Copy-paste readiness**: Every pattern has a working code template that can be used immediately

### Verification Checklist

| Requirement | Section in LLD | Verified By |
|-------------|---------------|-------------|
| R1: Lambda Handler Pattern | Lambda Handler Pattern (Canonical) | Template matches `src/api/auth/main.py` pattern |
| R2: Dual-Path Sync | Dual-Path Sync Rules | Coverage gap documented, sync checklist provided |
| R3: External Integration | External Integration Pattern | Adapter template with httpx, timeouts, retry |
| R4: SQS Consumer | SQS Consumer Pattern | Handler template with batch failures, idempotency |
| R5: Service + Repository | Service + Repository Pattern | Templates match existing `ProfileService`, `BusinessRepository` |
| R6: CDK Pattern | CDK Pattern | Code matches actual `cdk_business_stack.py` |
| R7: Security | Security Rules | JWT claims, regex escaping, secrets management |
| R8: Error Handling | Error Handling | Exception hierarchy matches `exceptions.py` |
| R9: Logging | Logging Rules | StructuredLogger pattern matches codebase |
| R10: Configuration | Configuration Rules | Settings class matches `config/settings.py` |
| R11: Testing | Testing Rules | Test patterns with mock boundaries |

## Checklists

### Adding a New API Endpoint

```
□ 1. MODEL: Create Pydantic request/response models in models/
□ 2. SERVICE: Add method to existing service (or create new service)
□ 3. FASTAPI ROUTE: Add endpoint to api/v1/{domain}/routes.py
     - @api_handler() decorator
     - Depends(get_current_user) for auth
     - Depends(get_{service}) for service injection
     - summary + description for OpenAPI docs
□ 4. LAMBDA HANDLER: Add matching if-branch to src/api/{domain}/main.py
     - Use require_auth() / require_business() from _shared.py
     - Use ok() / created() / error_response() from _shared.py
□ 5. VERIFY: make verify (route count should increase)
□ 6. TEST: Add unit test for service method + handler test with synthetic event
```

### Adding a New API Group (new Lambda)

```
□ 1. Create src/api/{name}/main.py using canonical handler template
□ 2. Create src/api/{name}/pyproject.toml
□ 3. Add CDK Lambda in cdk_business_stack.py:
     my_feature = self.create_lambda("MyFeature", code="src/api/my_feature",
                                     timeout=30, extra_env=db_env)
     self.add_proxy_route(self.v1, "my-feature", my_feature)
□ 4. Add FastAPI routes in api/v1/{name}/routes.py
□ 5. Wire router in api/v1/router.py
□ 6. Verify: make verify
□ 7. Test: make test
```

### Adding a New External Integration

```
□ 1. Create adapters/{name}_adapter.py with class {Name}Adapter
     - Constructor receives config (api_key, base_url, etc.)
     - httpx.Client with 5s timeout
     - Internal exception handling (never propagate raw HTTP errors)
     - Returns {"success": True/False, ...} dicts
□ 2. Add config fields to config/settings.py
     - API key: Optional[str] = None (required in prod via Secrets Manager)
     - Base URL: str = "https://api.provider.com"
□ 3. Register in container.py as lazy @property
□ 4. Create service that uses the adapter
□ 5. CDK: chain .grant_secrets_read("ominsights/{name}/") on the Lambda
□ 6. If webhook: add signature verification + idempotency check
□ 7. Test: mock adapter in service tests
```

### Adding a New SQS Consumer

```
□ 1. Create src/events/sqs/{name}/main.py using SQS consumer template
     - Partial batch failure reporting
     - Per-record try/except
     - Idempotency via dedup key
□ 2. Create src/events/sqs/{name}/pyproject.toml
□ 3. CDK: create SQS queue + consumer Lambda
     doc_queue = sqs.Queue(self, "MyQueue", ...)
     consumer = (
         self.create_lambda("MyConsumer", code="src/events/sqs/{name}",
                            timeout=120, memory_size=1024, extra_env=db_env)
         .register_sqs_source(doc_queue)
     )
□ 4. Grant producer Lambda permission: .grant_sqs_send(queue_arn)
□ 5. Test: synthetic SQS event with Records array
```

### Adding a New Service

```
□ 1. Create services/{feature}_service.py
     - Constructor injection (repos, adapters)
     - Stateless — no mutable instance state
     - Returns Pydantic models or dicts
     - Raises domain exceptions (never HTTPException)
     - Never imports FastAPI
□ 2. Add lazy @property to Container in container.py
     - Deferred import inside the property
     - Initialize with repo/adapter dependencies
□ 3. Add get_{feature}_service() to api/dependencies.py
□ 4. Use Depends(get_{feature}_service) in routes
□ 5. Test: unit test with mocked repos
```

### Pre-Commit Checklist

```
□ No sys.path.insert in any core file
□ No datetime.utcnow() — use datetime.now(timezone.utc)
□ No raw user input in $regex — use re.escape()
□ No upsert=True unless explicitly intended
□ Routes use @api_handler() decorator
□ Lambda handlers use @handle_errors + _shared.py utilities
□ Services don't import FastAPI or raise HTTPException
□ New dependencies added to container, not created manually
□ Pagination uses native MongoDB sort().skip().limit()
□ .env is in .gitignore
□ python3 -c "from app import app" succeeds with no errors
□ All existing routes still load (check route count)
□ New endpoint added to BOTH FastAPI route AND Lambda handler
```
