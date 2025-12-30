# OmInsights Business Service

> **Version:** 1.0.0  
> **Status:** Production Ready  
> **Runtime:** Python 3.11+

## Overview

The Business Service is the **single source of truth** for all business data and lifecycle management in the OmInsights platform. It is one of the core microservices that powers the AI-driven customer support system for SMBs.

### Platform Context

OmInsights is a multi-tenant AI platform that enables SMBs (cafes, restaurants, clinics, salons, etc.) to deploy AI-powered customer assistants via WhatsApp and other channels.

```
┌─────────────────────────────────────────────────────────────────┐
│                    OMINSIGHTS PLATFORM                           │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │  Channel    │  │  Context    │  │    MCP      │              │
│  │  Gateway    │  │  Engine     │  │   Server    │              │
│  │ (WhatsApp)  │  │ (LLM/AI)    │  │  (Tools)    │              │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘              │
│         │                │                │                      │
│         └────────────────┼────────────────┘                      │
│                          │                                       │
│                          ▼                                       │
│              ┌───────────────────────┐                          │
│              │   BUSINESS SERVICE    │  ◀── YOU ARE HERE        │
│              │   (This Repository)   │                          │
│              │                       │                          │
│              │  • Registration       │                          │
│              │  • OTP Verification   │                          │
│              │  • Profile Management │                          │
│              │  • Tool Configuration │                          │
│              │  • Status Lifecycle   │                          │
│              └───────────────────────┘                          │
│                          │                                       │
│                          ▼                                       │
│              ┌───────────────────────┐                          │
│              │     MongoDB Atlas     │                          │
│              └───────────────────────┘                          │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### What This Service Does

- **Business Registration & Onboarding** - New businesses sign up and get verified
- **WhatsApp OTP Verification** - Verify business owner's phone via Gupshup
- **Profile Management** - CRUD operations for business data
- **Tool Configuration** - Enable/disable AI tools per business
- **Status Lifecycle** - Manage business states (Draft → Pending → Verified → Live)
- **Phone Mapping** - Map WhatsApp numbers to businesses for message routing

### Related Documentation

| Document | Description |
|----------|-------------|
| [Platform Architecture](docs/OMINSIGHTS_PLATFORM_ARCHITECTURE.md) | Overall OmInsights platform design |
| [WhatsApp Integration](docs/WHATSAPP_INTEGRATION_ARCHITECTURE.md) | WhatsApp/Gupshup integration details |
| [Hierarchical Tool Loading](docs/HIERARCHICAL_TOOL_LOADING.md) | How tools are assigned to businesses |
| [Admin Guide](docs/ADMIN_GUIDE.md) | Platform administration |
| [Business Guide](docs/BUSINESS_GUIDE.md) | Guide for business owners |

### MVP Limitations

> ⚠️ **Current MVP only supports WhatsApp Business App numbers.**
> 
> Personal WhatsApp numbers are NOT supported. See [WhatsApp Integration Architecture](docs/WHATSAPP_INTEGRATION_ARCHITECTURE.md) for details.

---

## Service Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      BUSINESS SERVICE                            │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  FastAPI Application (app.py)                                    │
│      │                                                           │
│      ├── /v1/business/register      → RegistrationService        │
│      ├── /v1/business/verify-otp    → VerificationService        │
│      ├── /v1/business/{id}          → ProfileService             │
│      ├── /v1/business/{id}/status   → StatusService              │
│      └── /v1/business/{id}/tools    → ToolService                │
│                                                                  │
│  Repositories (Data Access Layer)                                │
│      ├── BusinessRepository         → businesses collection      │
│      ├── VerificationRepository     → verifications collection   │
│      └── PhoneMappingRepository     → phone_mapping collection   │
│                                                                  │
│  External Adapters                                               │
│      └── GupshupAdapter             → WhatsApp OTP delivery      │
│                                                                  │
│  Shared Layer (from shared_layer/)                               │
│      ├── MongoDBAdapter             → Database operations        │
│      ├── StructuredLogger           → JSON logging               │
│      └── LoggingMiddleware          → Request tracing            │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
                    ┌─────────────────┐
                    │  MongoDB Atlas  │
                    │  ─────────────  │
                    │  • businesses   │
                    │  • verifications│
                    │  • phone_mapping│
                    └─────────────────┘
```

## Project Structure

```
om-insights-business-service/
├── app.py                      # FastAPI application entry point
├── handler.py                  # AWS Lambda handler (if deploying to Lambda)
├── requirements.txt            # Python dependencies
├── pytest.ini                  # Test configuration
├── .env.example                # Environment variables template
├── .env                        # Your local environment (not in git)
│
├── api/
│   ├── __init__.py
│   ├── routes.py               # All API endpoints
│   └── dependencies.py         # Dependency injection container
│
├── models/
│   ├── __init__.py
│   ├── business.py             # Business entity & enums
│   ├── requests.py             # API request/response models
│   └── verification.py         # OTP verification models
│
├── services/
│   ├── __init__.py
│   ├── registration_service.py # Business registration flow
│   ├── verification_service.py # OTP send/verify logic
│   ├── profile_service.py      # Profile CRUD operations
│   ├── status_service.py       # Status lifecycle transitions
│   └── tool_service.py         # Tool enable/disable logic
│
├── repositories/
│   ├── __init__.py
│   ├── business_repository.py      # Business CRUD in MongoDB
│   ├── verification_repository.py  # OTP records in MongoDB
│   └── phone_mapping_repository.py # Phone→Business lookup
│
├── adapters/
│   ├── __init__.py
│   └── gupshup_adapter.py      # WhatsApp OTP via Gupshup API
│
├── config/
│   ├── __init__.py
│   └── settings.py             # Pydantic settings from env vars
│
├── scripts/
│   └── seed_test_data.py       # Seed sample businesses for testing
│
├── shared_layer/               # ⚠️ REQUIRED - Copy from main repo
│   ├── __init__.py
│   ├── adapters/
│   │   └── mongodb_adapter.py  # MongoDB operations
│   └── logging/
│       ├── __init__.py
│       ├── structured_logger.py
│       └── middleware.py
│
└── tests/                      # Unit & integration tests
    └── ...
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/v1/business/register` | Register new business, sends OTP |
| `POST` | `/v1/business/verify-otp` | Verify WhatsApp OTP |
| `POST` | `/v1/business/{id}/resend-otp` | Resend OTP |
| `GET` | `/v1/business/{id}` | Get business profile |
| `PUT` | `/v1/business/{id}` | Update business profile |
| `DELETE` | `/v1/business/{id}` | Soft delete business |
| `POST` | `/v1/business/{id}/status` | Change business status |
| `GET` | `/v1/business/{id}/tools` | Get tool configuration |
| `POST` | `/v1/business/{id}/tools` | Update tool configuration |
| `GET` | `/v1/business/health` | Health check |
| `GET` | `/health` | Root health check |

### API Documentation
When running locally:
- Swagger UI: http://localhost:8001/docs
- ReDoc: http://localhost:8001/redoc

## Business Status Lifecycle

```
┌─────────┐    ┌──────────┐    ┌──────────┐    ┌──────┐
│  DRAFT  │───▶│ PENDING  │───▶│ VERIFIED │───▶│ LIVE │
└─────────┘    └──────────┘    └──────────┘    └──────┘
     │              │               │              │
     └──────────────┴───────────────┴──────────────┘
                           │
                           ▼
                    ┌─────────────┐
                    │  SUSPENDED  │
                    └─────────────┘

Transitions:
• DRAFT → PENDING: After OTP verification
• PENDING → VERIFIED: After profile review
• VERIFIED → LIVE: Business goes active
• Any → SUSPENDED: Admin action
• SUSPENDED → Any: Reactivation
```

## Quick Start

### 1. Clone & Install

```bash
git clone <repo-url>
cd om-insights-business-service

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
```

Edit `.env` with your values:
```env
# Required
MONGODB_URI=mongodb+srv://user:pass@cluster.mongodb.net/
GUPSHUP_API_KEY=your-gupshup-api-key

# Optional (defaults shown)
MONGODB_DATABASE=summarization
ENVIRONMENT=dev
LOG_LEVEL=INFO
```

### 3. Run Locally

```bash
# Start the server
python app.py

# Or with uvicorn directly
uvicorn app:app --reload --port 8001
```

Server runs at http://localhost:8001

### 4. Seed Test Data (Optional)

```bash
python scripts/seed_test_data.py
```

This creates sample businesses:
- Drunken Monkey Cafe (Hyderabad) - LIVE
- Apollo Clinic Banjara (Hyderabad) - LIVE
- Urban Salon & Spa (Mumbai) - VERIFIED
- Chai Point Koramangala (Bangalore) - PENDING

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `MONGODB_URI` | ✅ Yes | - | MongoDB Atlas connection string |
| `MONGODB_DATABASE` | No | `summarization` | Database name |
| `BUSINESSES_COLLECTION` | No | `businesses` | Business profiles collection |
| `VERIFICATIONS_COLLECTION` | No | `verifications` | OTP records collection |
| `PHONE_MAPPING_COLLECTION` | No | `phone_mapping` | Phone lookup collection |
| `GUPSHUP_API_KEY` | ✅ Yes | - | Gupshup API key for WhatsApp OTP |
| `GUPSHUP_APP_NAME` | ✅ Yes | - | Gupshup app name (from dashboard) |
| `GUPSHUP_SOURCE_NUMBER` | ✅ Yes* | - | WhatsApp number registered with Gupshup (*required for OTP) |
| `GUPSHUP_BASE_URL` | No | `https://api.gupshup.io/wa/api/v1` | Gupshup API URL |
| `OTP_LENGTH` | No | `6` | OTP digit length |
| `OTP_EXPIRY_MINUTES` | No | `10` | OTP validity period |
| `OTP_MAX_ATTEMPTS` | No | `3` | Max verification attempts |
| `ENVIRONMENT` | No | `dev` | Environment (dev/staging/prod) |
| `LOG_LEVEL` | No | `INFO` | Logging level |
| `SERVICE_NAME` | No | `business-service` | Service identifier |
| `AWS_REGION` | No | `ap-south-1` | AWS region (for Lambda) |

### Gupshup Setup

To enable WhatsApp OTP verification:

1. Create account at [gupshup.io](https://www.gupshup.io)
2. Go to WhatsApp → Create App
3. Complete "Embedded Signup" to register a WhatsApp number
4. Copy API Key and App Name to `.env`
5. Add the registered phone number as `GUPSHUP_SOURCE_NUMBER`

See [WhatsApp Integration Architecture](docs/WHATSAPP_INTEGRATION_ARCHITECTURE.md) for detailed setup guide.

## Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=html

# Run specific test file
pytest tests/test_registration.py -v
```

## MongoDB Collections

### businesses
Primary business data store.
```json
{
  "_id": "drunken_monkey_hyd_001",
  "business_name": "Drunken Monkey Cafe",
  "domain": "food_beverage",
  "subdomain": "cafe",
  "category": "cafe",
  "location": { "city": "Hyderabad", "area": "Jubilee Hills", ... },
  "contact": { "phone": "+919876543210", "whatsapp": "+919876543210", ... },
  "owner_name": "Rahul Sharma",
  "status": "live",
  "whatsapp_verified": true,
  "tool_config": { "custom_tools": [], "disabled_tools": [] },
  "is_active": true,
  "created_at": "2025-01-01T10:00:00Z",
  "updated_at": "2025-01-15T12:00:00Z"
}
```

### phone_mapping
Fast lookup for routing incoming WhatsApp messages.
```json
{
  "_id": "+919876543210",
  "business_id": "drunken_monkey_hyd_001",
  "business_name": "Drunken Monkey Cafe",
  "status": "active",
  "created_at": "2025-01-05T14:30:00Z"
}
```

### verifications
Temporary OTP records (auto-expire).
```json
{
  "_id": "drunken_monkey_hyd_001",
  "phone_number": "+919876543210",
  "otp_hash": "sha256...",
  "status": "pending",
  "attempts": 0,
  "expires_at": "2025-01-15T10:10:00Z"
}
```

## Dependencies

### Required
- **shared_layer/** - Must be copied to this repo (contains MongoDBAdapter, StructuredLogger, LoggingMiddleware)
- **MongoDB Atlas** - Database
- **Gupshup API** - WhatsApp OTP delivery

### Python Packages
See `requirements.txt`:
- FastAPI + Uvicorn (web framework)
- Pydantic + pydantic-settings (validation & config)
- PyMongo (MongoDB driver)
- httpx (async HTTP client for Gupshup)
- pytest (testing)

## Deployment

### Local Development
```bash
python app.py
```

### AWS Lambda
```bash
# Package
pip install -r requirements.txt -t package/
cp -r api models services repositories adapters config shared_layer app.py handler.py package/
cd package && zip -r ../function.zip .

# Deploy
aws lambda update-function-code \
  --function-name ominsights-business-service \
  --zip-file fileb://function.zip
```

### Docker (optional)
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001"]
```

## Tool Configuration

Tools are organized in layers and automatically assigned based on business domain:

| Layer | Example Tools | Assignment |
|-------|---------------|------------|
| Universal | `get_business_info`, `search_faqs`, `get_policies` | All businesses |
| Domain | `search_menu` (food_beverage), `search_products` (retail) | Based on domain |
| Subdomain | `wifi_info` (cafe), `reservations` (restaurant) | Based on subdomain |
| Custom | Business-specific tools | Manually added |

## Category → Domain Mapping

| Category | Domain | Subdomain |
|----------|--------|-----------|
| cafe, coffee shop | food_beverage | cafe |
| restaurant | food_beverage | restaurant |
| bar, pub | food_beverage | bar |
| clinic, dental clinic | healthcare | clinic |
| hospital | healthcare | hospital |
| salon | services | salon |
| gym, fitness center | services | gym |

---

**Questions?** Check the `/docs` endpoint when running locally for interactive API documentation.


---

## Detailed API Reference

### 1. Register Business

**Endpoint:** `POST /v1/business/register`

**What it does:**
1. Validates the input data (phone number format, required fields)
2. Checks if WhatsApp number is already registered (returns 409 if exists)
3. Generates a unique `business_id` from business name + city (e.g., `drunken_monkey_hyd_001`)
4. Maps the category to domain/subdomain (e.g., "cafe" → food_beverage/cafe)
5. Creates business record in MongoDB with status `DRAFT`
6. Sends OTP to WhatsApp number via Gupshup API
7. Creates verification record with hashed OTP

**Request:**
```json
{
  "business_name": "Drunken Monkey Cafe",
  "category": "cafe",
  "city": "Hyderabad",
  "area": "Jubilee Hills",
  "whatsapp_number": "+919876543210",
  "owner_name": "Rahul Sharma",
  "owner_email": "rahul@example.com",
  "website_url": "https://drunkenmonkey.in",
  "google_maps_url": "https://maps.google.com/?cid=123"
}
```

| Field | Required | Description |
|-------|----------|-------------|
| business_name | ✅ | Display name (2-100 chars) |
| category | ✅ | Business type: cafe, restaurant, clinic, salon, etc. |
| city | ✅ | City name |
| area | ✅ | Locality/area within city |
| whatsapp_number | ✅ | Phone with country code (+91...) |
| owner_name | ✅ | Owner's full name |
| owner_email | ❌ | Owner's email |
| website_url | ❌ | Business website |
| google_maps_url | ❌ | Google Maps link |

**Response (201 Created):**
```json
{
  "business_id": "drunken_monkey_hyd_001",
  "status": "draft",
  "next_step": "otp_verification",
  "otp_sent_to": "+919876543210",
  "message": "Registration started for Drunken Monkey Cafe. Please verify your WhatsApp number with the OTP sent to +919876543210."
}
```

**Error Responses:**
- `409 Conflict` - WhatsApp number already registered
- `422 Validation Error` - Invalid input data

---

### 2. Verify OTP

**Endpoint:** `POST /v1/business/verify-otp`

**What it does:**
1. Retrieves verification record for the business
2. Checks if OTP is expired (10 min validity)
3. Checks if max attempts exceeded (3 attempts)
4. Compares hashed OTP
5. On success:
   - Marks `whatsapp_verified = true`
   - Updates status to `PENDING`
   - Creates phone mapping in `phone_mapping` collection
   - Sends welcome message via WhatsApp
6. On failure: Increments attempt counter

**Request:**
```json
{
  "business_id": "drunken_monkey_hyd_001",
  "otp": "123456"
}
```

**Response (Success):**
```json
{
  "success": true,
  "business_id": "drunken_monkey_hyd_001",
  "status": "pending",
  "message": "WhatsApp number verified successfully! Please complete your business profile.",
  "next_step": "complete_profile",
  "attempts_remaining": null
}
```

**Response (Failure):**
```json
{
  "success": false,
  "business_id": "drunken_monkey_hyd_001",
  "status": "draft",
  "message": "Invalid OTP. 2 attempts remaining.",
  "next_step": null,
  "attempts_remaining": 2
}
```

---

### 3. Resend OTP

**Endpoint:** `POST /v1/business/{business_id}/resend-otp`

**What it does:**
1. Checks if business exists
2. Checks if WhatsApp is already verified (returns error if yes)
3. Generates new OTP and replaces old verification record
4. Sends new OTP via WhatsApp

**Response:**
```json
{
  "success": true,
  "message": "OTP sent to +919876543210"
}
```

---

### 4. Get Business Profile

**Endpoint:** `GET /v1/business/{business_id}`

**What it does:**
1. Retrieves business from MongoDB by `business_id`
2. Only returns active businesses (`is_active = true`)
3. Returns 404 if not found or soft-deleted

**Response (200 OK):**
```json
{
  "business_id": "drunken_monkey_hyd_001",
  "business_name": "Drunken Monkey Cafe",
  "category": "cafe",
  "domain": "food_beverage",
  "subdomain": "cafe",
  "location": {
    "city": "Hyderabad",
    "area": "Jubilee Hills",
    "address": "Road No. 36, Jubilee Hills",
    "landmark": "Near KBR Park",
    "pincode": "500033",
    "state": null,
    "coordinates": null,
    "google_maps_url": null
  },
  "contact": {
    "phone": "+919876543210",
    "whatsapp": "+919876543210",
    "email": "hello@drunkenmonkey.in",
    "website": "https://drunkenmonkey.in"
  },
  "owner_name": "Rahul Sharma",
  "owner_email": "rahul@drunkenmonkey.in",
  "status": "live",
  "whatsapp_verified": true,
  "tool_config": {
    "custom_tools": [],
    "disabled_tools": []
  },
  "plan": "free",
  "created_at": "2025-01-01T10:00:00",
  "updated_at": "2025-01-15T12:00:00",
  "activated_at": "2025-01-05T14:30:00"
}
```

---

### 5. Update Business Profile

**Endpoint:** `PUT /v1/business/{business_id}`

**What it does:**
1. Accepts partial updates (only provided fields are updated)
2. Updates nested fields (location.address, contact.email, etc.)
3. Sets `data_sources.manual_entry = true`
4. Updates `updated_at` timestamp
5. Returns updated business profile

**Request (all fields optional):**
```json
{
  "business_name": "Drunken Monkey Cafe & Lounge",
  "category": "cafe",
  "city": "Hyderabad",
  "area": "Jubilee Hills",
  "address": "Road No. 36, Jubilee Hills",
  "landmark": "Near KBR Park",
  "pincode": "500033",
  "phone": "+919876543210",
  "email": "hello@drunkenmonkey.in",
  "website": "https://drunkenmonkey.in",
  "owner_name": "Rahul Sharma",
  "owner_email": "rahul@drunkenmonkey.in"
}
```

**Response:** Same as Get Business Profile (with updated values)

---

### 6. Delete Business

**Endpoint:** `DELETE /v1/business/{business_id}`

**What it does:**
1. Performs soft delete (sets `is_active = false`)
2. Sets `deleted_at` timestamp
3. Business data is preserved but hidden from queries
4. Returns 404 if business not found

**Response:**
```json
{
  "deleted": true,
  "business_id": "drunken_monkey_hyd_001"
}
```

---

### 7. Change Business Status

**Endpoint:** `POST /v1/business/{business_id}/status`

**What it does:**
1. Validates status transition is allowed (see lifecycle diagram)
2. Updates business status
3. Special handling for certain transitions:
   - `→ LIVE`: Sets `activated_at`, activates phone mapping
   - `→ SUSPENDED`: Suspends phone mapping
4. Returns previous and new status

**Request:**
```json
{
  "new_status": "live",
  "reason": "Profile complete and verified"
}
```

| Status | Description |
|--------|-------------|
| `draft` | Initial state, awaiting OTP verification |
| `pending` | OTP verified, awaiting profile review |
| `verified` | Profile reviewed, ready to go live |
| `live` | Active, AI assistant is serving customers |
| `suspended` | Temporarily disabled |

**Response:**
```json
{
  "business_id": "drunken_monkey_hyd_001",
  "previous_status": "verified",
  "new_status": "live",
  "changed_at": "2025-01-15T11:00:00",
  "message": "Business is live! Your AI assistant is now active."
}
```

**Error:** `400 Bad Request` if transition is invalid

---

### 8. Get Tool Configuration

**Endpoint:** `GET /v1/business/{business_id}/tools`

**What it does:**
1. Calculates available tools based on business domain/subdomain
2. Adds universal tools (all businesses)
3. Adds domain-specific tools (food_beverage, healthcare, etc.)
4. Adds subdomain-specific tools (cafe, restaurant, clinic, etc.)
5. Applies custom tools and disabled tools from business config

**Response:**
```json
{
  "business_id": "drunken_monkey_hyd_001",
  "domain": "food_beverage",
  "subdomain": "cafe",
  "available_tools": [
    {
      "name": "get_business_info",
      "description": "Get business location, hours, contact, and amenities",
      "layer": "universal",
      "enabled": true
    },
    {
      "name": "search_faqs",
      "description": "Search frequently asked questions",
      "layer": "universal",
      "enabled": true
    },
    {
      "name": "get_policies",
      "description": "Get business policies (refund, delivery, etc.)",
      "layer": "universal",
      "enabled": true
    },
    {
      "name": "get_promotions",
      "description": "Get current offers and discounts",
      "layer": "universal",
      "enabled": true
    },
    {
      "name": "search_menu",
      "description": "Search menu items by category, price, dietary requirements",
      "layer": "domain",
      "enabled": true
    },
    {
      "name": "wifi_info",
      "description": "Get WiFi network name and password",
      "layer": "subdomain",
      "enabled": true
    },
    {
      "name": "loyalty_points",
      "description": "Get loyalty program details",
      "layer": "subdomain",
      "enabled": true
    }
  ],
  "custom_tools": [],
  "disabled_tools": [],
  "total_enabled": 7
}
```

---

### 9. Update Tool Configuration

**Endpoint:** `POST /v1/business/{business_id}/tools`

**What it does:**
1. Enables tools: Removes from `disabled_tools`, adds to `custom_tools` if not standard
2. Disables tools: Adds to `disabled_tools`
3. Returns updated tool configuration

**Request:**
```json
{
  "enable_tools": ["custom_loyalty_program", "reservations"],
  "disable_tools": ["wifi_info"]
}
```

**Response:** Same as Get Tool Configuration (with updated values)

---

### 10. Health Check

**Endpoints:** 
- `GET /health` (root level)
- `GET /v1/business/health` (API level)

**Response:**
```json
{
  "status": "healthy",
  "service": "business-service",
  "version": "1.0.0",
  "timestamp": "2025-01-15T10:30:00"
}
```

---

## Error Response Format

All errors follow this format:

```json
{
  "error": "validation_error",
  "message": "Invalid phone number format",
  "details": {
    "field": "whatsapp_number",
    "value": "12345"
  }
}
```

| Error Type | HTTP Code | Description |
|------------|-----------|-------------|
| `validation_error` | 422 | Invalid input data |
| `not_found` | 404 | Business not found |
| `conflict` | 409 | Resource already exists |
| `bad_request` | 400 | Invalid operation (e.g., invalid status transition) |
| `internal_server_error` | 500 | Unexpected server error |


---

## Logging & Exception Handling

This service uses the centralized `shared_layer` for consistent logging and exception handling across all OmInsights services.

### Structured Logging

All logs are output as JSON with automatic trace_id correlation for distributed tracing.

```python
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")

# Basic logging
logger.info("Business registered", business_id="abc_123")
logger.warning("OTP verification failed", business_id="abc_123", attempts_remaining=2)
logger.error("Database connection failed", exc_info=exception)
```

**Log Output Format:**
```json
{
  "timestamp": "2025-01-15T10:30:00.123456+00:00",
  "level": "INFO",
  "service": "business-service",
  "trace_id": "abc-123-xyz",
  "message": "Business registered",
  "business_id": "drunken_monkey_hyd_001"
}
```

### Centralized Exception Handling

The service uses `shared_layer.exceptions` for consistent error responses.

**Setup in `app.py`:**
```python
from shared_layer.exceptions import (
    register_exception_handlers,
    create_exception_handler,
    set_default_handler,
)

# Create handler with debug mode from settings
exception_handler = create_exception_handler(
    debug_mode=settings.debug,
    logger=logger,
)

# Set as default for @api_handler decorator
set_default_handler(exception_handler)

# Register with FastAPI
register_exception_handlers(app, handler=exception_handler)
```

**Using in Routes:**
```python
from shared_layer.exceptions import api_handler
from exceptions import BusinessNotFoundException

@router.get("/{business_id}")
@api_handler()  # Automatically catches and formats exceptions
async def get_business(business_id: str):
    profile = service.get_profile(business_id)
    if not profile:
        raise BusinessNotFoundException(business_id)
    return profile
```

### Custom Business Service Exceptions

Defined in `exceptions.py` with automatic error code and HTTP status mapping:

| Exception | Error Code | HTTP Status | When to Use |
|-----------|------------|-------------|-------------|
| `BusinessNotFoundException` | BS-NFD-001 | 404 | Business ID not found in database |
| `BusinessAlreadyExistsException` | BS-CNF-001 | 409 | WhatsApp number already registered |
| `InvalidStatusTransitionException` | BS-VAL-001 | 400 | Invalid status change (e.g., LIVE → DRAFT) |
| `OTPVerificationException` | BS-OTP-001 | 400 | Generic OTP verification failure |
| `OTPExpiredException` | BS-OTP-002 | 400 | OTP has expired (>10 min) |
| `OTPMaxAttemptsException` | BS-OTP-003 | 400 | Max verification attempts exceeded |
| `WhatsAppAlreadyVerifiedException` | BS-OTP-004 | 400 | Trying to verify already verified number |
| `GupshupException` | BS-EXT-001 | 502 | WhatsApp API (Gupshup) failure |
| `BusinessServiceException` | BS-GEN-001 | 400 | Generic business service error |

**Creating Custom Exceptions:**
```python
from exceptions import BusinessNotFoundException, InvalidStatusTransitionException

# Simple usage
raise BusinessNotFoundException("drunken_monkey_hyd_001")

# With context
raise InvalidStatusTransitionException(
    business_id="drunken_monkey_hyd_001",
    current_status="live",
    requested_status="draft",
)
```

### Error Response Format

All errors return a consistent JSON structure:

```json
{
  "success": false,
  "error_code": "BS-NFD-001",
  "message": "Business not found: drunken_monkey_hyd_001",
  "trace_id": "abc-123-xyz",
  "timestamp": "2025-01-15T10:30:00.123456+00:00",
  "error_context": {
    "stage": "business_lookup",
    "component": "BusinessRepository",
    "location": "api/routes.py:get_business:195",
    "details": {
      "business_id": "drunken_monkey_hyd_001"
    }
  }
}
```

**Error Code Format:** `XX-YYY-NNN`
- `XX`: Service prefix (BS = Business Service)
- `YYY`: Category (NFD=NotFound, VAL=Validation, OTP=OTP, EXT=External, GEN=Generic, CNF=Conflict)
- `NNN`: Sequence number (001-999)

### Adding New Exceptions

1. Create the exception class in `exceptions.py`:
```python
class MyNewException(BusinessServiceException):
    def __init__(self, some_id: str):
        super().__init__(
            message=f"Something went wrong with {some_id}",
            stage="my_operation",
            component="MyService",
            details={"some_id": some_id},
        )
```

2. Register it with an error code:
```python
def register_business_exceptions():
    ErrorCodeRegistry.register_batch({
        # ... existing exceptions ...
        MyNewException: ("BS-NEW-001", 400),  # Format: XX-YYY-NNN
    })
```

3. Use it in routes:
```python
from exceptions import MyNewException

@router.post("/my-endpoint")
@api_handler()
async def my_endpoint():
    if something_wrong:
        raise MyNewException("abc_123")
```

---

## For New Developers

### Quick Setup Checklist

1. **Clone the repo** and create virtual environment
2. **Copy `.env.example` to `.env`** and fill in MongoDB URI and Gupshup API key
3. **Ensure `shared_layer/` exists** - copy from main OmInsights repo if missing
4. **Install dependencies:** `pip install -r requirements.txt`
5. **Seed test data:** `python scripts/seed_test_data.py`
6. **Run the server:** `python app.py`
7. **Test the API:** `python scripts/test_api.py`

### Key Files to Understand

| File | Purpose |
|------|---------|
| `app.py` | FastAPI app setup, middleware, exception handler registration |
| `api/routes.py` | All API endpoints |
| `api/dependencies.py` | Dependency injection container |
| `exceptions.py` | Custom exceptions with error codes |
| `services/*.py` | Business logic layer |
| `repositories/*.py` | Data access layer (MongoDB) |
| `models/*.py` | Pydantic models for entities and API contracts |
| `config/settings.py` | Environment configuration |

### Architecture Pattern

```
Request → Routes → Services → Repositories → MongoDB
                      ↓
                  Adapters (Gupshup)
```

- **Routes**: HTTP handling, validation, response formatting
- **Services**: Business logic, orchestration
- **Repositories**: Data access, MongoDB operations
- **Adapters**: External service integrations

### Testing Locally

```bash
# Start server
python app.py

# In another terminal, run test script
python scripts/test_api.py

# Or use curl
curl http://localhost:8001/v1/business/drunken_monkey_hyd_001
```

### Common Issues

| Issue | Solution |
|-------|----------|
| `ModuleNotFoundError: shared_layer` | Copy `shared_layer/` folder from main repo |
| `MongoDB connection failed` | Check `MONGODB_URI` in `.env` |
| `Port 8001 already in use` | Kill existing process: `lsof -ti:8001 \| xargs kill` |
| `Gupshup OTP not sending` | Check `GUPSHUP_API_KEY` in `.env` |
