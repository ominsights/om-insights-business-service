# OmInsights Business Service

> **Version:** 2.1.0  
> **Tech Stack:** Python 3.11, FastAPI, MongoDB, JWT  
> **Port:** 8005  
> **Status:** Production Ready

---

## What This Is

The Business Service is the **single source of truth** for all business data and user management in OmInsights. It
handles:

- User authentication (JWT)
- Business registration and lifecycle
- AI-powered business enrichment
- Tool configuration per business
- Admin operations

## Local Development Bootstrap

This repo now owns its own virtualenv and pinned dependency set. From the repo root:

```bash
make bootstrap
make verify
```

`make bootstrap` creates `./.venv`, installs the pinned requirements, and no longer depends on borrowing another repo's virtualenv. It prefers a local Python 3.11+/3.12 interpreter, can use `uv` if available, and only falls back to the sibling Context Engine Python as a bootstrap interpreter when the machine does not have Python 3.11 installed.

---

## Business Justification

**Why we built this:**

- Need a central place to manage business data that all other services read from
- Authentication must be handled securely with proper session management
- Business onboarding should be frictionless (AI enrichment reduces manual data entry)
- Status lifecycle ensures businesses go through proper verification before going live
- Tool configuration allows customization per business type

**Key differentiator:** AI enrichment automatically crawls business websites and Google Business profiles to pre-fill
80% of the business profile, dramatically reducing onboarding time.

---

## Features Built

### 1. User Authentication System

| Feature           | Description                                         |
|-------------------|-----------------------------------------------------|
| Registration      | Email + phone + password, creates user account      |
| Login             | Returns JWT access token (24h) + refresh token (7d) |
| OTP Verification  | 6-digit code sent via email for verification        |
| Token Refresh     | Exchange refresh token for new access token         |
| Password Change   | Invalidates all sessions on change                  |
| Role-Based Access | `business_owner`, `admin`, `super_admin`            |

**Code Location:** `services/auth_service.py`, `api/v1/auth/routes.py`

### 2. Business Registration & Lifecycle

```
┌─────────┐    ┌───────────┐    ┌────────────────┐    ┌──────────┐    ┌──────┐
│  DRAFT  │ → │ ENRICHING │ → │ PENDING_REVIEW │ → │ VERIFIED │ → │ LIVE │
└─────────┘    └───────────┘    └────────────────┘    └──────────┘    └──────┘
```

| Status           | What Happens                             |
|------------------|------------------------------------------|
| `draft`          | Business just registered, minimal data   |
| `enriching`      | AI is crawling website + Google Business |
| `pending_review` | AI data ready, user reviews and edits    |
| `verified`       | User approved the data                   |
| `live`           | Assistant is active                      |
| `suspended`      | Admin disabled the business              |

**Code Location:** `services/registration_service.py`, `services/status_service.py`

### 3. AI Business Enrichment

When a business registers with a website URL, we automatically:

1. **Crawl website** - Extract description, menu/services, contact info
2. **Parse Google Business** - Get hours, reviews, photos, address
3. **Process documents** - Extract data from uploaded PDFs/images
4. **Generate AI content** - Create description, FAQs based on business type

**What gets enriched:**

- Business description (AI-generated)
- Operating hours (from Google)
- Services/amenities (from website)
- Menu items (from website + documents)
- FAQs (AI-generated based on domain)
- Photos (from Google)
- Reviews summary (from Google)

**Code Location:** `enrichment/` module

- `orchestrator.py` - Coordinates all enrichment tasks
- `crawler.py` - Website crawling (httpx + BeautifulSoup)
- `google_parser.py` - Google Business parsing
- `document_parser.py` - PDF/image extraction (PyMuPDF)
- `ai_enricher.py` - OpenAI content generation

### 4. Tool Configuration

Each business can customize which AI tools are enabled:

```python
{
    "custom_tools": ["special_menu_search"],  # Add extra tools
    "disabled_tools": ["loyalty_points"]       # Remove default tools
}
```

Tools are calculated as:

```
Enabled = Universal + Domain + Subdomain + custom_tools - disabled_tools
```

**Code Location:** `services/tool_service.py`

### 5. Admin Operations

| Operation       | Description                                 |
|-----------------|---------------------------------------------|
| List businesses | Paginated, filterable by status/domain/city |
| Platform stats  | Total businesses, by status, by domain      |
| Change status   | Approve, suspend, reactivate businesses     |
| Bulk operations | Update multiple businesses at once          |
| User management | List users, suspend accounts                |

**Code Location:** `api/v1/admin/routes.py`

---

## API Endpoints (40+)

### Authentication (`/v1/auth/*`)

| Method | Endpoint           | Auth | Description          |
|--------|--------------------|------|----------------------|
| POST   | `/register`        | No   | Register new user    |
| POST   | `/login`           | No   | Login, get tokens    |
| POST   | `/logout`          | No   | Invalidate session   |
| POST   | `/refresh`         | No   | Refresh access token |
| POST   | `/verify-otp`      | No   | Verify phone OTP     |
| POST   | `/resend-otp`      | No   | Resend OTP           |
| GET    | `/me`              | Yes  | Get current user     |
| PUT    | `/profile`         | Yes  | Update profile       |
| POST   | `/change-password` | Yes  | Change password      |

### User Business (`/v1/businesses/*`)

| Method | Endpoint               | Auth | Description             |
|--------|------------------------|------|-------------------------|
| POST   | `/register`            | Yes  | Register my business    |
| GET    | `/me`                  | Yes  | Get my business         |
| PUT    | `/me`                  | Yes  | Update my business      |
| GET    | `/me/enrichment`       | Yes  | Get AI enrichment data  |
| PUT    | `/me/enrichment`       | Yes  | Submit reviewed data    |
| POST   | `/me/go-live`          | Yes  | Activate business       |
| POST   | `/me/enrichment/retry` | Yes  | Retry failed enrichment |
| POST   | `/me/documents`        | Yes  | Upload documents        |
| GET    | `/me/tools`            | Yes  | Get tool config         |
| POST   | `/me/tools`            | Yes  | Update tool config      |
| GET    | `/me/analytics`        | Yes  | Get analytics           |

### Admin (`/v1/admin/*`)

| Method | Endpoint                  | Auth  | Description         |
|--------|---------------------------|-------|---------------------|
| GET    | `/businesses`             | Admin | List all businesses |
| GET    | `/businesses/stats`       | Admin | Platform statistics |
| POST   | `/businesses/{id}/status` | Admin | Change status       |
| POST   | `/businesses/bulk/status` | Admin | Bulk status update  |
| GET    | `/users`                  | Admin | List all users      |
| POST   | `/users/{id}/suspend`     | Admin | Suspend user        |

---

## Database Schema

### MongoDB Collections

**users**

```javascript
{
  "_id": "user_abc123",
  "email": "owner@example.com",
  "phone": "+919876543210",
  "password_hash": "$2b$12$...",
  "name": "Rahul Sharma",
  "role": "business_owner",  // business_owner | admin | super_admin
  "business_id": "biz_xyz789",
  "status": "verified",
  "is_verified": true,
  "created_at": ISODate,
  "last_login": ISODate
}
```

**businesses**

```javascript
{
  "_id": "biz_xyz789",
  "business_id": "biz_xyz789",
  "business_name": "Drunken Monkey",
  "domain": "food_beverage",
  "subdomain": "cafe",
  "status": "live",
  
  "location": {
    "city": "Hyderabad",
    "area": "Banjara Hills",
    "address": "Road No. 12...",
    "coordinates": { "lat": 17.4156, "lng": 78.4347 }
  },
  
  "contact": {
    "phone": "+919876543210",
    "email": "hello@drunkenmonkey.in"
  },
  
  "data_sources": {
    "website_url": "https://drunkenmonkey.in",
    "google_business_url": "https://google.com/maps/...",
    "documents": [...]
  },
  
  "enrichment": {
    "status": "completed",
    "ai_data": {
      "description": "...",
      "hours": {...},
      "services": [...],
      "faqs": [...],
      "confidence_scores": {...}
    }
  },
  
  "verified_data": {
    "description": "...",
    "hours": {...},
    "services": [...],
    "faqs": [...]
  },
  
  "tool_config": {
    "custom_tools": [],
    "disabled_tools": []
  },
  
  "owner_id": "user_abc123",
  "created_at": ISODate,
  "activated_at": ISODate
}
```

**sessions**

```javascript
{
  "_id": "sess_xyz789",
  "user_id": "user_abc123",
  "refresh_token_hash": "sha256...",
  "is_valid": true,
  "expires_at": ISODate
}
```

**otp_codes**

```javascript
{
  "email": "owner@example.com",
  "otp_hash": "$2b$12$...",
  "purpose": "email_verification",
  "attempts": 0,
  "expires_at": ISODate
}
```

---

## Project Structure

```
om-insights-business-service/
├── app.py                      # FastAPI entry point
├── handler.py                  # AWS Lambda handler
├── requirements.txt
├── .env                        # Environment variables
│
├── api/
│   ├── routes.py               # Legacy endpoints
│   ├── dependencies.py         # Dependency injection
│   └── v1/
│       ├── router.py           # Main v1 router
│       ├── auth/
│       │   ├── routes.py       # Auth endpoints
│       │   └── dependencies.py # Auth middleware
│       ├── admin/
│       │   └── routes.py       # Admin endpoints
│       └── user/
│           └── routes.py       # User business endpoints
│
├── models/
│   ├── business.py             # Business entity
│   ├── user.py                 # User, Session, OTP
│   ├── auth.py                 # Auth request/response
│   └── requests.py             # Business requests
│
├── services/
│   ├── auth_service.py         # JWT, password, sessions
│   ├── registration_service.py # Business registration
│   ├── profile_service.py      # Profile CRUD
│   ├── status_service.py       # Status transitions
│   ├── tool_service.py         # Tool configuration
│   └── enrichment_service.py   # Enrichment orchestration
│
├── repositories/
│   ├── user_repository.py      # User database ops
│   └── business_repository.py  # Business database ops
│
├── adapters/
│   └── email_adapter.py        # Email notifications
│
├── enrichment/                 # AI Enrichment Module
│   ├── orchestrator.py         # Main coordinator
│   ├── crawler.py              # Website crawler
│   ├── google_parser.py        # Google Business parser
│   ├── document_parser.py      # PDF/image parser
│   ├── ai_enricher.py          # OpenAI integration
│   ├── models.py               # Enrichment models
│   ├── config.py               # Domain FAQ templates
│   └── file_storage.py         # S3/local storage
│
├── config/
│   └── settings.py             # Environment config
│
├── shared_layer/               # Shared utilities
│   ├── adapters/mongodb_adapter.py
│   ├── exceptions/
│   └── logging/
│
└── tests/
```

---

## Environment Variables

```bash
# MongoDB
MONGODB_URI=mongodb+srv://...
MONGODB_DATABASE=business-service

# JWT
JWT_SECRET_KEY=your-secret-key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=1440
REFRESH_TOKEN_EXPIRE_DAYS=7

# OpenAI (Enrichment)
OPENAI_API_KEY=<openai-api-key>
OPENAI_MODEL=gpt-4o-mini

# File Storage
FILE_STORAGE_TYPE=local  # or s3
S3_BUCKET_NAME=ominsights-documents
```

---

## Running Locally

```bash
cd om-insights-business-service
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8005 --reload
```

**API Docs:** http://localhost:8005/docs

---

## Related Services

| Service            | Relationship                          |
|--------------------|---------------------------------------|
| **Admin Portal**   | Calls this service for all operations |
| **Context Engine** | Reads business data from here         |
| **MCP Server**     | Reads tool config from here           |

---

## Key Files for Understanding

1. `services/auth_service.py` - JWT and authentication logic
2. `services/registration_service.py` - Business registration flow
3. `enrichment/orchestrator.py` - AI enrichment coordination
4. `api/v1/auth/routes.py` - Auth API endpoints
5. `api/v1/user/routes.py` - Business owner endpoints
6. `models/business.py` - Business data model
