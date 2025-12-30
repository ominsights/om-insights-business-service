# OmInsights Business Service

> **Version:** 2.1.0  
> **Status:** Production Ready  
> **Runtime:** Python 3.11+  
> **Last Updated:** December 30, 2025

---

## 🆕 What's New (v2.1.0) - AI Business Enrichment

### Automatic Business Profile Enrichment

The service now automatically crawls and enriches business profiles using AI when a business registers with a website URL. This dramatically reduces onboarding friction.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        ENRICHMENT FLOW                                       │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────┐    ┌───────────┐    ┌────────────────┐    ┌──────────┐         │
│  │  DRAFT  │ → │ ENRICHING │ → │ PENDING_REVIEW │ → │ VERIFIED │ → LIVE   │
│  └─────────┘    └───────────┘    └────────────────┘    └──────────┘         │
│       │              │                   │                  │               │
│    Created      AI crawling         User reviews       Data saved          │
│    minimal      in progress         AI suggestions     to context          │
│    data                             edits & submits    engine              │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### New Enrichment Endpoints

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/v1/businesses/me/enrichment` | Yes | Get enrichment status & AI data |
| PUT | `/v1/businesses/me/enrichment` | Yes | Submit reviewed/edited data |
| POST | `/v1/businesses/me/go-live` | Yes | Activate business |
| POST | `/v1/businesses/me/enrichment/retry` | Yes | Retry failed enrichment |
| POST | `/v1/businesses/me/documents` | Yes | Upload documents (PDF, images) |

### What Gets Enriched

| Data | Source | AI Generated |
|------|--------|--------------|
| Business Description | Website | ✅ Yes |
| Operating Hours | Google Business | Extracted |
| Services/Amenities | Website + Google | ✅ Yes |
| Menu Items | Website + Documents | ✅ Yes |
| FAQs | Domain-specific templates | ✅ Yes |
| Photos | Google Business | Extracted |
| Reviews Summary | Google Business | Extracted |

### New Files Added

```
enrichment/
├── __init__.py          # Module exports
├── models.py            # Pydantic models (EnrichmentStatus, AIGeneratedData, etc.)
├── config.py            # Configuration & domain FAQ templates
├── crawler.py           # Website crawler (httpx + BeautifulSoup)
├── google_parser.py     # Google Business parser
├── document_parser.py   # PDF/image parser (PyMuPDF)
├── ai_enricher.py       # OpenAI integration
├── orchestrator.py      # Coordinates all tasks
└── file_storage.py      # S3/local file storage

services/
└── enrichment_service.py  # Business logic

api/v1/enrichment/
├── __init__.py
└── routes.py            # 5 new endpoints
```

### New Environment Variables

```bash
# OpenAI (required for AI enrichment)
OPENAI_API_KEY=sk-your-openai-api-key
OPENAI_MODEL=gpt-4o-mini

# Enrichment settings
ENRICHMENT_TIMEOUT_SECONDS=300
MAX_PAGES_TO_CRAWL=5
MAX_FILE_SIZE_MB=10
MAX_FILES_PER_BUSINESS=5

# File storage
FILE_STORAGE_TYPE=local  # or "s3"
S3_BUCKET_NAME=ominsights-documents
LOCAL_UPLOAD_DIR=./uploads/documents
```

### New Dependencies

```
openai>=1.0.0
beautifulsoup4>=4.12.0
pymupdf>=1.24.0
pillow>=10.0.0
python-multipart>=0.0.9
boto3>=1.34.0
```

---

## 🔄 Previous Release (v2.0.0)

### Full Authentication & User Management System

A complete backend architecture with JWT authentication, role-based access control, and clear separation of concerns:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           NEW API STRUCTURE                                  │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  /v1/auth/*           Authentication & User Account Management               │
│  ├── POST /register   Register new user account                              │
│  ├── POST /login      User login (returns JWT tokens)                        │
│  ├── POST /logout     Invalidate session                                     │
│  ├── POST /refresh    Refresh access token                                   │
│  ├── POST /verify-otp Verify phone with OTP                                  │
│  ├── POST /resend-otp Resend OTP (rate limited)                              │
│  ├── GET  /me         Get current user profile                               │
│  ├── PUT  /profile    Update user profile                                    │
│  └── POST /change-password  Change password                                  │
│                                                                              │
│  /v1/businesses/*     User's Own Business Management (Authenticated)         │
│  ├── POST /register   Register business for current user                     │
│  ├── GET  /me         Get my business                                        │
│  ├── PUT  /me         Update my business                                     │
│  ├── POST /me/verify-whatsapp      Initiate WhatsApp verification            │
│  ├── POST /me/verify-whatsapp-otp  Verify WhatsApp OTP                       │
│  ├── GET  /me/tools   Get my tool configuration                              │
│  ├── POST /me/tools   Update my tool configuration                           │
│  └── GET  /me/analytics  Get my business analytics                           │
│                                                                              │
│  /v1/admin/*          Admin-Only Platform Management                         │
│  ├── GET  /businesses       List all businesses (paginated)                  │
│  ├── GET  /businesses/stats Platform statistics                              │
│  ├── POST /businesses/{id}/status  Change business status                    │
│  ├── POST /businesses/bulk/status  Bulk status update                        │
│  ├── GET  /users            List all users                                   │
│  └── POST /users/{id}/suspend  Suspend user account                          │
│                                                                              │
│  /v1/business/*       Legacy/Public Business Operations (Existing)           │
│  └── (All existing endpoints preserved)                                      │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Key Features Added

| Feature | Description |
|---------|-------------|
| **JWT Authentication** | Access tokens (24h) + Refresh tokens (7 days) |
| **Password Security** | bcrypt hashing with salt |
| **Role-Based Access** | `business_owner`, `admin`, `super_admin` |
| **OTP Verification** | Phone verification via WhatsApp |
| **Session Management** | MongoDB-backed sessions with invalidation |
| **Rate Limiting** | OTP requests limited to 3/hour |

### New Files Added

```
models/
├── user.py              # User, Session, OTPCode models
└── auth.py              # Auth request/response models

repositories/
└── user_repository.py   # User, Session, OTP database operations

services/
└── auth_service.py      # JWT, password, OTP logic

api/v1/
├── router.py            # Main v1 router
├── auth/
│   ├── routes.py        # 9 auth endpoints
│   └── dependencies.py  # Auth dependencies & middleware
├── admin/
│   └── routes.py        # 6 admin endpoints
└── user/
    └── routes.py        # 8 user business endpoints
```

### New MongoDB Collections

```javascript
// users collection
{
  "_id": "user_rahul_abc123",
  "email": "rahul@example.com",
  "phone": "+919876543210",
  "password_hash": "$2b$12$...",
  "name": "Rahul Sharma",
  "role": "business_owner",
  "business_id": "drunken_monkey_hyd_001",
  "status": "verified",
  "is_verified": true,
  "created_at": ISODate("..."),
  "last_login": ISODate("...")
}

// sessions collection
{
  "_id": "sess_xyz789",
  "user_id": "user_rahul_abc123",
  "refresh_token_hash": "sha256...",
  "is_valid": true,
  "expires_at": ISODate("...")
}

// otp_codes collection
{
  "phone": "+919876543210",
  "otp_hash": "$2b$12$...",
  "purpose": "phone_verification",
  "attempts": 0,
  "expires_at": ISODate("...")
}
```

### New Environment Variables

```bash
# JWT Configuration (add to .env)
JWT_SECRET_KEY=your-super-secret-key-change-in-production
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=1440  # 24 hours
REFRESH_TOKEN_EXPIRE_DAYS=7
```

### New Dependencies

```
PyJWT>=2.8.0
bcrypt>=4.1.0
```

---

## Authentication Flow

### 1. User Registration
```bash
curl -X POST "http://localhost:8005/v1/auth/register" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Rahul Sharma",
    "email": "rahul@example.com",
    "phone": "+919876543210",
    "password": "SecurePass123!"
  }'
```

**Response:**
```json
{
  "success": true,
  "message": "Registration successful. Please verify your phone.",
  "data": {
    "user": {
      "user_id": "user_rahul_abc123",
      "email": "rahul@example.com",
      "name": "Rahul Sharma",
      "role": "business_owner",
      "is_verified": false
    },
    "access_token": "eyJhbGciOiJIUzI1NiIs...",
    "refresh_token": "eyJhbGciOiJIUzI1NiIs...",
    "expires_in": 86400
  }
}
```

### 2. Verify Phone
```bash
curl -X POST "http://localhost:8005/v1/auth/verify-otp" \
  -H "Content-Type: application/json" \
  -d '{"phone": "+919876543210", "otp": "123456"}'
```

### 3. Login
```bash
curl -X POST "http://localhost:8005/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"email": "rahul@example.com", "password": "SecurePass123!"}'
```

### 4. Use Protected Endpoints
```bash
# Get my business
curl "http://localhost:8005/v1/businesses/me" \
  -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIs..."

# Register my business
curl -X POST "http://localhost:8005/v1/businesses/register" \
  -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIs..." \
  -H "Content-Type: application/json" \
  -d '{
    "business_name": "My Cafe",
    "category": "cafe",
    "city": "Mumbai",
    "area": "Bandra",
    "whatsapp_number": "+919876543210",
    "owner_name": "Rahul Sharma"
  }'
```

### 5. Refresh Token
```bash
curl -X POST "http://localhost:8005/v1/auth/refresh" \
  -H "Content-Type: application/json" \
  -d '{"refresh_token": "eyJhbGciOiJIUzI1NiIs..."}'
```

### 6. Admin Operations (Admin Role Required)
```bash
# List all businesses
curl "http://localhost:8005/v1/admin/businesses" \
  -H "Authorization: Bearer <admin_token>"

# Change business status
curl -X POST "http://localhost:8005/v1/admin/businesses/drunken_monkey_hyd_001/status" \
  -H "Authorization: Bearer <admin_token>" \
  -H "Content-Type: application/json" \
  -d '{"new_status": "live", "reason": "Approved"}'
```

---

## AI Enrichment Flow

### 1. Register Business with Website URL
```bash
curl -X POST "http://localhost:8005/v1/businesses/register" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "business_name": "Elysium Studio Suites",
    "domain": "hospitality",
    "subdomain": "hotel",
    "category": "hotel",
    "city": "Hyderabad",
    "area": "Madhapur",
    "whatsapp_number": "+919876543210",
    "owner_name": "Yaswanth",
    "website_url": "https://elysiumstudiosuites.com",
    "google_business_url": "https://google.com/search?q=elysium+studio+suites"
  }'
```

**Response:**
```json
{
  "success": true,
  "data": {
    "business_id": "elysium_studio_hyd_001",
    "status": "enriching",
    "next_step": "enrichment"
  }
}
```

### 2. Poll Enrichment Status
```bash
curl "http://localhost:8005/v1/businesses/me/enrichment" \
  -H "Authorization: Bearer <token>"
```

**Response (in progress):**
```json
{
  "status": "in_progress",
  "progress": {
    "website_crawl": "completed",
    "google_parse": "in_progress",
    "document_parse": "skipped",
    "ai_generation": "pending"
  }
}
```

**Response (completed):**
```json
{
  "status": "completed",
  "ai_data": {
    "description": "Elysium Studio Suites is a premium boutique hotel...",
    "hours": {
      "monday": {"open": "00:00", "close": "23:59", "is_24h": true}
    },
    "services": [
      {"name": "Free WiFi", "description": "High-speed internet"},
      {"name": "Room Service", "description": "24/7 available"}
    ],
    "faqs": [
      {"question": "What is check-in time?", "answer": "Check-in is at 2 PM."}
    ],
    "confidence_scores": {
      "description": 0.92,
      "hours": 0.98
    }
  }
}
```

### 3. Review and Submit Data
```bash
curl -X PUT "http://localhost:8005/v1/businesses/me/enrichment" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "description": "Elysium Studio Suites is a premium boutique hotel...",
    "hours": {"monday": {"open": "00:00", "close": "23:59", "is_24h": true}},
    "services": [{"name": "Free WiFi", "description": "High-speed internet"}],
    "faqs": [{"question": "What is check-in time?", "answer": "Check-in is at 2 PM."}]
  }'
```

### 4. Go Live
```bash
curl -X POST "http://localhost:8005/v1/businesses/me/go-live" \
  -H "Authorization: Bearer <token>"
```

**Response:**
```json
{
  "success": true,
  "message": "Your business is now live!",
  "data": {
    "business_id": "elysium_studio_hyd_001",
    "status": "live",
    "activated_at": "2025-01-15T11:05:00Z"
  }
}
```

---

## Role-Based Access Control

| Role | Access |
|------|--------|
| `business_owner` | `/v1/auth/*`, `/v1/businesses/me/*` (own business only) |
| `admin` | All above + `/v1/admin/*` (all businesses) |
| `super_admin` | Full platform access |

---

## API Endpoints Summary (40+ Total)

### Authentication (`/v1/auth/*`) - 9 endpoints
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/register` | No | Register new user |
| POST | `/login` | No | Login, get tokens |
| POST | `/logout` | No | Invalidate session |
| POST | `/refresh` | No | Refresh access token |
| POST | `/verify-otp` | No | Verify phone OTP |
| POST | `/resend-otp` | No | Resend OTP |
| GET | `/me` | Yes | Get current user |
| PUT | `/profile` | Yes | Update profile |
| POST | `/change-password` | Yes | Change password |

### User Business (`/v1/businesses/*`) - 13 endpoints
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/register` | Yes | Register my business |
| GET | `/me` | Yes | Get my business |
| PUT | `/me` | Yes | Update my business |
| GET | `/me/enrichment` | Yes | Get enrichment status & AI data |
| PUT | `/me/enrichment` | Yes | Submit reviewed data |
| POST | `/me/go-live` | Yes | Activate business |
| POST | `/me/enrichment/retry` | Yes | Retry failed enrichment |
| POST | `/me/documents` | Yes | Upload documents |
| POST | `/me/verify-whatsapp` | Yes | Start WhatsApp verification |
| POST | `/me/verify-whatsapp-otp` | Yes | Verify WhatsApp OTP |
| GET | `/me/tools` | Yes | Get my tools |
| POST | `/me/tools` | Yes | Update my tools |
| GET | `/me/analytics` | Yes | Get my analytics |

### Admin (`/v1/admin/*`) - 6 endpoints
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/businesses` | Admin | List all businesses |
| GET | `/businesses/stats` | Admin | Platform statistics |
| POST | `/businesses/{id}/status` | Admin | Change status |
| POST | `/businesses/bulk/status` | Admin | Bulk status update |
| GET | `/users` | Admin | List all users |
| POST | `/users/{id}/suspend` | Admin | Suspend user |

### Legacy Business (`/v1/business/*`) - 12 endpoints
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | List businesses |
| GET | `/stats` | Statistics |
| GET | `/lookup/phone/{phone}` | Phone lookup |
| POST | `/register` | Register business |
| POST | `/verify-otp` | Verify OTP |
| POST | `/{id}/resend-otp` | Resend OTP |
| GET | `/{id}` | Get business |
| PUT | `/{id}` | Update business |
| DELETE | `/{id}` | Delete business |
| POST | `/{id}/status` | Change status |
| GET | `/{id}/tools` | Get tools |
| POST | `/{id}/tools` | Update tools |

---

## Overview

The Business Service is the **single source of truth** for all business data and lifecycle management in the OmInsights platform. It powers the AI-driven customer support system for SMBs (cafes, restaurants, clinics, salons, etc.).

### What This Service Does

- **User Authentication** - Register, login, JWT tokens, password management
- **Business Registration & Onboarding** - New businesses sign up and get verified
- **AI Business Enrichment** - Automatically crawl websites and generate business profiles
- **WhatsApp OTP Verification** - Verify business owner's phone via Gupshup
- **Profile Management** - CRUD operations for business data
- **Tool Configuration** - Enable/disable AI tools per business
- **Status Lifecycle** - Manage business states (Draft → Enriching → Pending Review → Verified → Live)
- **Phone Mapping** - Map WhatsApp numbers to businesses for message routing
- **Admin Portal Support** - List, search, statistics, and user management

### Platform Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    OMINSIGHTS PLATFORM                           │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │  Channel    │  │  Context    │  │    MCP      │              │
│  │  Gateway    │  │  Engine     │  │   Server    │              │
│  │ (WhatsApp)  │  │ (LLM/AI)    │  │  (Tools)    │              │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘              │
│         └────────────────┼────────────────┘                      │
│                          ▼                                       │
│              ┌───────────────────────┐                          │
│              │   BUSINESS SERVICE    │  ◀── YOU ARE HERE        │
│              │   (This Repository)   │                          │
│              └───────────────────────┘                          │
│                          ▼                                       │
│              ┌───────────────────────┐                          │
│              │     MongoDB Atlas     │                          │
│              └───────────────────────┘                          │
└─────────────────────────────────────────────────────────────────┘
```

### Related Documentation

| Document | Description |
|----------|-------------|
| [API Architecture](docs/API_ARCHITECTURE.md) | Complete API structure & auth flow |
| [Platform Architecture](docs/OMINSIGHTS_PLATFORM_ARCHITECTURE.md) | Overall OmInsights platform design |
| [WhatsApp Integration](docs/WHATSAPP_INTEGRATION_ARCHITECTURE.md) | WhatsApp/Gupshup integration details |
| [Hierarchical Tool Loading](docs/HIERARCHICAL_TOOL_LOADING.md) | How tools are assigned to businesses |
| [Admin Guide](docs/ADMIN_GUIDE.md) | Platform administration |
| [Business Guide](docs/BUSINESS_GUIDE.md) | Guide for business owners |

---

## Quick Start

### 1. Install & Configure

```bash
# Clone and setup
git clone <repo-url>
cd om-insights-business-service
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your MongoDB URI, Gupshup API key, and JWT secret
```

### 2. Run the Service

```bash
# Start server on port 8005
uvicorn app:app --host 0.0.0.0 --port 8005 --reload

# Or simply
python app.py
```

### 3. Test Endpoints

```bash
# Health check
curl http://localhost:8005/health

# Test auth flow
curl -X POST "http://localhost:8005/v1/auth/register" \
  -H "Content-Type: application/json" \
  -d '{"name":"Test","email":"test@test.com","phone":"+919999999999","password":"Test1234!"}'
```

### 4. View API Documentation

- **Swagger UI:** http://localhost:8005/docs
- **ReDoc:** http://localhost:8005/redoc

---

## Project Structure

```
om-insights-business-service/
├── app.py                      # FastAPI entry point
├── handler.py                  # AWS Lambda handler
├── requirements.txt            # Dependencies
├── pytest.ini                  # Test config
├── .env.example                # Environment template
│
├── api/
│   ├── routes.py               # Legacy business endpoints
│   ├── dependencies.py         # Shared dependency injection
│   └── v1/                     # New organized API structure
│       ├── router.py           # Main v1 router
│       ├── auth/               # Authentication domain
│       │   ├── routes.py       # Auth endpoints
│       │   └── dependencies.py # Auth middleware
│       ├── admin/              # Admin domain
│       │   └── routes.py       # Admin-only endpoints
│       └── user/               # User business domain
│           └── routes.py       # User's business endpoints
│
├── models/
│   ├── business.py             # Business entity & enums
│   ├── user.py                 # User, Session, OTPCode entities
│   ├── auth.py                 # Auth request/response models
│   ├── requests.py             # Business request/response models
│   └── verification.py         # OTP models
│
├── services/
│   ├── auth_service.py         # Authentication & JWT logic
│   ├── registration_service.py # Business registration flow
│   ├── verification_service.py # OTP logic
│   ├── profile_service.py      # Profile CRUD + list/stats
│   ├── status_service.py       # Status transitions
│   └── tool_service.py         # Tool configuration
│
├── repositories/
│   ├── user_repository.py      # User, Session, OTP database ops
│   ├── business_repository.py  # Business CRUD + list/stats
│   ├── verification_repository.py
│   └── phone_mapping_repository.py
│
├── adapters/
│   └── gupshup_adapter.py      # WhatsApp OTP via Gupshup
│
├── config/
│   └── settings.py             # Environment config
│
├── scripts/
│   ├── seed_test_data.py       # Seed sample data
│   └── test_new_endpoints.py   # Test admin endpoints
│
├── shared_layer/               # MongoDB, logging
│
├── docs/                       # Documentation
│   ├── API_ARCHITECTURE.md     # API structure guide
│   └── ...
│
└── tests/                      # Unit & integration tests
```

---

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `MONGODB_URI` | ✅ | - | MongoDB Atlas connection string |
| `MONGODB_DATABASE` | No | `summarization` | Database name |
| `GUPSHUP_API_KEY` | ✅ | - | Gupshup API key for WhatsApp |
| `GUPSHUP_APP_NAME` | ✅ | - | Gupshup app name |
| `GUPSHUP_SOURCE_NUMBER` | ✅ | - | WhatsApp source number |
| `JWT_SECRET_KEY` | ✅ | - | Secret key for JWT signing |
| `JWT_ALGORITHM` | No | `HS256` | JWT algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | `1440` | Access token expiry (24h) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | No | `7` | Refresh token expiry |
| `OTP_LENGTH` | No | `6` | OTP digit length |
| `OTP_EXPIRY_MINUTES` | No | `10` | OTP validity period |
| `OTP_MAX_ATTEMPTS` | No | `3` | Max verification attempts |
| `OPENAI_API_KEY` | For enrichment | - | OpenAI API key |
| `OPENAI_MODEL` | No | `gpt-4o-mini` | OpenAI model |
| `FILE_STORAGE_TYPE` | No | `local` | `s3` or `local` |
| `S3_BUCKET_NAME` | If S3 | `ominsights-documents` | S3 bucket |
| `ENVIRONMENT` | No | `dev` | dev/staging/prod |
| `LOG_LEVEL` | No | `INFO` | Logging level |

---

## Business Status Lifecycle

```
┌─────────┐    ┌───────────┐    ┌────────────────┐    ┌──────────┐    ┌──────┐
│  DRAFT  │───▶│ ENRICHING │───▶│ PENDING_REVIEW │───▶│ VERIFIED │───▶│ LIVE │
└─────────┘    └───────────┘    └────────────────┘    └──────────┘    └──────┘
     │              │                   │                  │              │
     └──────────────┴───────────────────┴──────────────────┴──────────────┘
                                        │
                                        ▼
                                 ┌─────────────┐
                                 │  SUSPENDED  │
                                 └─────────────┘
```

| Status | Description | Trigger |
|--------|-------------|---------|
| `draft` | Initial state | Business registered |
| `enriching` | AI crawling in progress | Registration with website URL |
| `pending_review` | AI data ready for review | Enrichment completed |
| `verified` | User reviewed and submitted | User submits enrichment data |
| `live` | Active, AI serving customers | User clicks "Go Live" |
| `suspended` | Temporarily disabled | Admin action |

---

## Error Handling

### Error Response Format

```json
{
  "success": false,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable message"
  }
}
```

### Common Error Codes

| Code | HTTP | Description |
|------|------|-------------|
| `EMAIL_EXISTS` | 409 | Email already registered |
| `PHONE_EXISTS` | 409 | Phone already registered |
| `INVALID_CREDENTIALS` | 401 | Wrong email/password |
| `INVALID_TOKEN` | 401 | Invalid or expired token |
| `MISSING_TOKEN` | 401 | No authorization header |
| `ACCOUNT_SUSPENDED` | 403 | Account suspended |
| `NOT_ADMIN` | 403 | Admin access required |
| `NO_BUSINESS` | 404 | User has no business |
| `BUSINESS_EXISTS` | 400 | User already has a business |
| `RATE_LIMITED` | 429 | Too many requests |
| `INVALID_OTP` | 400 | Wrong OTP |
| `OTP_EXPIRED` | 400 | OTP has expired |

---

## Testing

```bash
# Run all tests
pytest

# Test with coverage
pytest --cov=. --cov-report=html

# Test admin endpoints
python scripts/test_new_endpoints.py
```

---

## Deployment

### Local Development

```bash
uvicorn app:app --host 0.0.0.0 --port 8005 --reload
```

### Docker

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8005"]
```

### AWS Lambda

```bash
pip install -r requirements.txt -t package/
cp -r api models services repositories adapters config shared_layer app.py handler.py package/
cd package && zip -r ../function.zip .
aws lambda update-function-code --function-name ominsights-business-service --zip-file fileb://function.zip
```

---

## Frontend Integration

### Angular Auth Service Example

```typescript
// Login
this.http.post('/v1/auth/login', { email, password })
  .subscribe(response => {
    localStorage.setItem('access_token', response.data.access_token);
    localStorage.setItem('refresh_token', response.data.refresh_token);
  });

// Protected request with interceptor
export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const token = localStorage.getItem('access_token');
  if (token) {
    req = req.clone({
      setHeaders: { Authorization: `Bearer ${token}` }
    });
  }
  return next(req);
};

// Get my business
this.http.get('/v1/businesses/me').subscribe(business => {
  console.log(business);
});
```

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `ModuleNotFoundError: shared_layer` | Copy `shared_layer/` folder from main repo |
| `MongoDB connection failed` | Check `MONGODB_URI` in `.env` |
| `Port 8005 already in use` | `lsof -ti:8005 \| xargs kill` |
| `Gupshup OTP not sending` | Check `GUPSHUP_API_KEY` in `.env` |
| `JWT decode error` | Check `JWT_SECRET_KEY` in `.env` |
| `401 Unauthorized` | Token expired, use refresh endpoint |

---

## Support

- **API Docs:** http://localhost:8005/docs
- **Health Check:** `curl http://localhost:8005/health`
- **Logs:** Check `server.log` for errors

---

**Service:** OmInsights Business Service  
**Version:** 2.1.0  
**Port:** 8005  
**Endpoints:** 40+ (Auth, User, Admin, Enrichment, Legacy)  
**Status:** ✅ Production Ready
