# OmInsights Business Service - Complete Architecture Documentation

> **Version:** 2.0.0 (January 2026)  
> **Last Updated:** January 25, 2026  
> **Status:** Production Ready

---

## Table of Contents

1. [Overview](#1-overview)
2. [Business Justification](#2-business-justification)
3. [Architecture](#3-architecture)
4. [API Reference](#4-api-reference)
5. [MongoDB Collections](#5-mongodb-collections)
6. [Service Dependencies](#6-service-dependencies)
7. [Integration with Other Services](#7-integration-with-other-services)
8. [Configuration](#8-configuration)
9. [Assumptions & Contracts](#9-assumptions--contracts)
10. [Security](#10-security)

---

## 1. Overview

### What is Business Service?

The **Business Service** is the core backend API for the OmInsights platform. It handles:

- **User Authentication** - Registration, login, JWT tokens, OTP verification
- **Business Management** - Registration, profile management, status lifecycle
- **Tool Catalog** - Reading tool definitions from MongoDB (Tools as Data pattern)
- **Tool Requests** - User feedback flywheel for requesting new tools
- **Document Management** - Upload, storage, and metadata for RAG processing
- **Admin Operations** - Platform management, user management, bulk operations

### Primary Verticals

The platform is designed for **professional services**:

| Vertical                  | Domain Code  | Subdomains                                       |
|---------------------------|--------------|--------------------------------------------------|
| **Legal**                 | `legal`      | litigation, corporate, property, family, tax, ip |
| **Chartered Accountants** | `ca`         | audit, tax, accounting, advisory                 |
| **Consulting** (Future)   | `consulting` | management, business, general                    |

### Simplified Flow (Jan 2026)

```
┌─────────────────────────────────────────────────────────────────┐
│                    SIMPLIFIED REGISTRATION FLOW                  │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│   User Registers → Business Created → Status: ACTIVE             │
│                         │                                        │
│                         ▼                                        │
│              Immediate Access to:                                │
│              • Query Interface (via Context Engine)              │
│              • Tool Catalog (domain-specific tools)              │
│              • Document Upload (for RAG)                         │
│                                                                  │
│   ❌ REMOVED: Enrichment, Crawling, Pending Review               │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

---

## 2. Business Justification

### Why This Service Exists

| Capability                | Business Value                                                   |
|---------------------------|------------------------------------------------------------------|
| **User Authentication**   | Secure access control, JWT-based sessions                        |
| **Business Registration** | Onboard professional service providers                           |
| **Tool Catalog**          | Show available AI tools based on domain/tier                     |
| **Tool Requests**         | Feedback flywheel - users request tools, we prioritize by demand |
| **Document Upload**       | Enable RAG - users upload case files, contracts for AI context   |
| **Admin Dashboard**       | Platform operators manage businesses, users, analytics           |

### Target Users

1. **Business Owners** (Lawyers, CAs)
    - Register their practice
    - Upload documents for AI context
    - Use Query Interface for research
    - Request new tools

2. **Platform Admins**
    - Manage all businesses
    - Suspend/activate accounts
    - View platform statistics
    - Manage users

---

## 3. Architecture

### High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           FRONTEND (Angular)                             │
│                     om-insights-admin-portal-ui                          │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                                    │ HTTP/REST
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                         BUSINESS SERVICE (FastAPI)                       │
│                       om-insights-business-service                       │
│                                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │   Auth API   │  │ Business API │  │  Admin API   │  │ Document API │ │
│  │  /v1/auth/*  │  │/v1/businesses│  │  /v1/admin/* │  │ /me/documents│ │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘ │
│                                                                          │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │                         SERVICE LAYER                             │   │
│  │  AuthService │ RegistrationService │ ProfileService │ ToolService │   │
│  │  DocumentService │ ToolRequestService │ StatusService             │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                                                                          │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │                       REPOSITORY LAYER                            │   │
│  │  BusinessRepository │ UserRepository │ ToolRequestRepository      │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                                                                          │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │                        SHARED LAYER                               │   │
│  │  MongoDBAdapter │ StructuredLogger │ ExceptionHandler             │   │
│  └──────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    │               │               │
                    ▼               ▼               │
            ┌───────────┐   ┌───────────┐           │
            │  MongoDB  │   │    S3     │           │
            │ (Atlas)   │   │ (Docs)    │           │
            └───────────┘   └───────────┘           │
```

### Service Layer Components

| Service               | Responsibility                             |
|-----------------------|--------------------------------------------|
| `AuthService`         | User registration, login, JWT tokens, OTP  |
| `RegistrationService` | Business registration, ID generation       |
| `ProfileService`      | Business profile CRUD, listing, statistics |
| `StatusService`       | Business status transitions                |
| `ToolService`         | Tool configuration per business            |
| `ToolCatalogService`  | Read tool catalog from MongoDB             |
| `ToolRequestService`  | Tool request CRUD, upvoting                |
| `DocumentService`     | Document upload to S3, metadata            |

---

## 4. API Reference

### 4.1 Authentication APIs (`/v1/auth/*`)

| Method | Endpoint                   | Description               |
|--------|----------------------------|---------------------------|
| `POST` | `/v1/auth/register`        | Register new user account |
| `POST` | `/v1/auth/login`           | Login with email/password |
| `POST` | `/v1/auth/logout`          | Invalidate refresh token  |
| `POST` | `/v1/auth/refresh`         | Refresh access token      |
| `POST` | `/v1/auth/verify-otp`      | Verify email OTP          |
| `POST` | `/v1/auth/resend-otp`      | Resend OTP                |
| `GET`  | `/v1/auth/me`              | Get current user profile  |
| `PUT`  | `/v1/auth/profile`         | Update user profile       |
| `POST` | `/v1/auth/change-password` | Change password           |

### 4.2 Business APIs (`/v1/businesses/*`)

| Method | Endpoint                                | Description               |
|--------|-----------------------------------------|---------------------------|
| `POST` | `/v1/businesses/register`               | Register new business     |
| `GET`  | `/v1/businesses/me`                     | Get my business profile   |
| `PUT`  | `/v1/businesses/me`                     | Update my business        |
| `GET`  | `/v1/businesses/me/tools`               | Get my tool configuration |
| `POST` | `/v1/businesses/me/tools`               | Update tool configuration |
| `GET`  | `/v1/businesses/me/analytics`           | Get my analytics          |
| `GET`  | `/v1/businesses/me/tool-catalog`        | Get available tools       |
| `GET`  | `/v1/businesses/me/tool-catalog/{slug}` | Get tool details          |

### 4.3 Tool Request APIs (`/v1/businesses/*`)

| Method   | Endpoint                                   | Description              |
|----------|--------------------------------------------|--------------------------|
| `POST`   | `/v1/businesses/me/tool-requests`          | Submit tool request      |
| `GET`    | `/v1/businesses/me/tool-requests`          | List my tool requests    |
| `GET`    | `/v1/businesses/me/tool-requests/{id}`     | Get tool request details |
| `DELETE` | `/v1/businesses/me/tool-requests/{id}`     | Delete pending request   |
| `GET`    | `/v1/businesses/tool-requests/discover`    | Discover all requests    |
| `POST`   | `/v1/businesses/tool-requests/{id}/upvote` | Upvote a request         |
| `DELETE` | `/v1/businesses/tool-requests/{id}/upvote` | Remove upvote            |

### 4.4 Document APIs (`/v1/businesses/me/*`)

| Method   | Endpoint                           | Description          |
|----------|------------------------------------|----------------------|
| `POST`   | `/v1/businesses/me/documents`      | Upload document      |
| `GET`    | `/v1/businesses/me/documents`      | List my documents    |
| `GET`    | `/v1/businesses/me/documents/{id}` | Get document details |
| `DELETE` | `/v1/businesses/me/documents/{id}` | Delete document      |
| `GET`    | `/v1/businesses/me/storage`        | Get storage usage    |

### 4.5 Admin APIs (`/v1/admin/*`)

| Method   | Endpoint                           | Description            |
|----------|------------------------------------|------------------------|
| `GET`    | `/v1/admin/businesses`             | List all businesses    |
| `GET`    | `/v1/admin/businesses/stats`       | Platform statistics    |
| `POST`   | `/v1/admin/businesses/{id}/status` | Change business status |
| `DELETE` | `/v1/admin/businesses/{id}`        | Delete business        |
| `POST`   | `/v1/admin/businesses/bulk/status` | Bulk status update     |
| `GET`    | `/v1/admin/users`                  | List all users         |
| `POST`   | `/v1/admin/users/{id}/suspend`     | Suspend user           |

### 4.6 Legacy APIs (`/v1/business/*`)

These are older endpoints maintained for backward compatibility:

| Method   | Endpoint                   | Description       |
|----------|----------------------------|-------------------|
| `GET`    | `/v1/business`             | List businesses   |
| `GET`    | `/v1/business/stats`       | Statistics        |
| `POST`   | `/v1/business/register`    | Register (legacy) |
| `GET`    | `/v1/business/{id}`        | Get business      |
| `PUT`    | `/v1/business/{id}`        | Update business   |
| `DELETE` | `/v1/business/{id}`        | Delete business   |
| `POST`   | `/v1/business/{id}/status` | Change status     |
| `GET`    | `/v1/business/{id}/tools`  | Get tools         |
| `POST`   | `/v1/business/{id}/tools`  | Update tools      |

---

## 5. MongoDB Collections

### Database: `business-service`

| Collection      | Purpose                      | Primary Key   |
|-----------------|------------------------------|---------------|
| `businesses`    | Business profiles            | `business_id` |
| `users`         | User accounts                | `user_id`     |
| `sessions`      | Active sessions              | `session_id`  |
| `otp_codes`     | OTP verification             | `email`       |
| `tool_requests` | User tool requests           | `request_id`  |
| `documents`     | Document metadata            | `document_id` |
| `tools`         | Tool definitions (READ-ONLY) | `slug`        |

### Collection Schemas

#### `businesses`

```javascript
{
  _id: "kumar_law_mum_001",           // business_id
  business_name: "Kumar & Associates",
  domain: "legal",                     // For tool filtering
  subdomain: "litigation",             // For tool filtering
  category: "litigation",
  location: {
    city: "Mumbai",
    area: "Andheri West",
    address: "Office 501, Trade Center",
    pincode: "400053"
  },
  contact: {
    phone: "+919876543210",
    email: "kumar@lawfirm.in",
    website: "https://kumarlaw.in"
  },
  owner_name: "Advocate Kumar",
  owner_email: "kumar@lawfirm.in",
  status: "active",                    // draft, active, suspended
  tool_config: {
    custom_tools: [],
    disabled_tools: []
  },
  data_sources: {
    website_url: "https://kumarlaw.in",
    google_business_url: null,
    website_crawled: false,
    google_maps_synced: false,
    documents: []
  },
  plan: "starter",                     // starter, professional, enterprise
  created_at: ISODate("2026-01-15"),
  updated_at: ISODate("2026-01-15"),
  activated_at: ISODate("2026-01-15"),
  is_active: true
}
```

#### `users`

```javascript
{
  _id: "usr_abc123def456",             // user_id
  email: "kumar@lawfirm.in",
  password_hash: "bcrypt_hash",
  name: "Advocate Kumar",
  phone: "+919876543210",
  role: "business_owner",              // business_owner, admin, super_admin
  status: "active",                    // active, suspended, pending
  business_id: "kumar_law_mum_001",    // Linked business
  is_verified: true,
  created_at: ISODate("2026-01-15"),
  last_login: ISODate("2026-01-25")
}
```

#### `tools` (READ-ONLY - Owned by MCP Server)

```javascript
{
  _id: "precedent_finder",             // slug
  name: "Precedent Finder",
  slug: "precedent_finder",
  description: "Find relevant case precedents and judgments",
  short_description: "Find case precedents",
  category: "search",
  vertical: "legal",                   // legal, ca, all
  tier: "pro",                         // free, pro, enterprise
  icon: "scale",
  is_featured: true,
  enabled: true,
  display_order: 10,
  input_schema: { ... },
  output_schema: { ... },
  mcp_tool_name: "precedent_finder",   // Actual MCP tool name
  tags: ["precedent", "cases", "legal"],
  analytics: {
    total_executions: 1250,
    success_rate: 0.95,
    avg_latency_ms: 450
  },
  created_at: ISODate("2026-01-01"),
  updated_at: ISODate("2026-01-20")
}
```

#### `tool_requests`

```javascript
{
  _id: "req_abc123def456",             // request_id
  user_id: "usr_abc123",
  business_id: "kumar_law_mum_001",
  request_text: "I need a tool to track court hearing dates",
  use_case: "Managing multiple cases with different hearing dates",
  frequency: "daily",
  current_workaround: "Using Excel spreadsheet",
  status: "pending",                   // pending, approved, rejected, implemented
  upvotes: 15,
  upvoted_by: ["biz_001", "biz_002"],  // Business IDs that upvoted
  implemented_tool_id: null,
  created_at: ISODate("2026-01-20"),
  updated_at: ISODate("2026-01-25")
}
```

#### `documents`

```javascript
{
  _id: "doc_abc123def456",             // document_id
  business_id: "kumar_law_mum_001",
  filename: "contract_template.pdf",
  storage_key: "documents/kumar_law_mum_001/doc_abc123.pdf",
  mime_type: "application/pdf",
  size_bytes: 245760,
  url: "https://s3.../documents/...",
  status: "uploaded",                  // uploaded, processing, processed, failed
  created_at: ISODate("2026-01-25"),
  updated_at: ISODate("2026-01-25")
}
```

---

## 6. Service Dependencies

### External Dependencies

| Dependency        | Purpose             | Required         |
|-------------------|---------------------|------------------|
| **MongoDB Atlas** | Primary database    | ✅ Yes            |
| **AWS S3**        | Document storage    | ✅ Yes (or local) |
| **SMTP Server**   | Email notifications | ⚠️ Optional      |

### Python Dependencies

```
fastapi>=0.109.0
uvicorn>=0.27.0
pydantic>=2.5.0
pydantic-settings>=2.1.0
pymongo>=4.6.0
boto3>=1.34.0
python-jose>=3.3.0
passlib>=1.7.4
bcrypt>=4.1.0
httpx>=0.26.0
```

### Internal Dependencies (shared_layer)

| Module             | Purpose                            |
|--------------------|------------------------------------|
| `MongoDBAdapter`   | MongoDB connection and operations  |
| `StructuredLogger` | JSON structured logging            |
| `ExceptionHandler` | Centralized error handling         |
| `api_handler`      | Decorator for route error handling |

---

## 7. Integration with Other Services

### 7.1 Context Engine (`om-insights-context-engine`)

**Relationship:** Business Service does NOT call Context Engine directly.

**Data Flow:**

```
UI → Context Engine (for queries)
UI → Business Service (for business/auth/tools)
```

**Shared Data:**

- `business_id` - Used to identify business context
- `tools` collection - Context Engine reads tool definitions

**Contract:**

- Context Engine expects `business_id` in query requests
- Context Engine reads `tools` collection for available tools

### 7.2 MCP Server (`om-insights-mcp-servers`)

**Relationship:** MCP Server OWNS the `tools` collection.

**Data Flow:**

```
MCP Server → MongoDB (writes tool definitions)
Business Service → MongoDB (reads tool definitions)
```

**Contract:**

- MCP Server seeds and manages `tools` collection
- Business Service only READS from `tools` collection
- Tool schema must match expected format (see `tools` collection schema)

**Assumptions:**

1. MCP Server has seeded tools before Business Service reads them
2. Tool `slug` is unique and stable
3. Tool `vertical` matches business `domain` for filtering
4. Tool `tier` determines access (free, pro, enterprise)

### 7.3 Admin Portal UI (`om-insights-admin-portal-ui`)

**Relationship:** UI is the primary consumer of Business Service APIs.

**Data Flow:**

```
UI → Business Service (all business/auth operations)
UI → Context Engine (query interface only)
```

**Contract:**

- UI sends JWT token in `Authorization: Bearer <token>` header
- UI expects standard response format: `{ success: true, data: {...} }`
- UI handles error format: `{ success: false, error: { code, message } }`

### 7.4 File Processing Service (Future)

**Relationship:** Will process uploaded documents for RAG.

**Data Flow:**

```
Business Service → S3 (upload document)
Business Service → MongoDB (save metadata)
File Processing → S3 (read document)
File Processing → MongoDB (update status, save chunks)
Context Engine → MongoDB (read chunks for RAG)
```

**Assumptions:**

1. Documents are uploaded to S3 with key: `documents/{business_id}/{document_id}.{ext}`
2. Document metadata is in `documents` collection
3. File Processing will update `status` field after processing
4. Processed chunks will be stored in separate collection (TBD)

---

## 8. Configuration

### Environment Variables

```bash
# Environment
ENVIRONMENT=dev                        # dev, staging, prod
LOG_LEVEL=INFO
DEBUG=false
SERVICE_NAME=business-service

# MongoDB
MONGODB_URI=mongodb+srv://...
MONGODB_DATABASE=business-service

# JWT
JWT_SECRET_KEY=your-secret-key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=1440       # 24 hours
REFRESH_TOKEN_EXPIRE_DAYS=7

# OTP
OTP_LENGTH=6
OTP_EXPIRY_MINUTES=10
OTP_MAX_ATTEMPTS=3

# File Storage
FILE_STORAGE_TYPE=local                # local or s3
S3_BUCKET_NAME=ominsights-documents
LOCAL_UPLOAD_DIR=./uploads/documents

# AWS
AWS_REGION=ap-south-1
```

### Collection Names (Configurable)

```python
BUSINESSES_COLLECTION = "businesses"
USERS_COLLECTION = "users"
SESSIONS_COLLECTION = "sessions"
OTP_CODES_COLLECTION = "otp_codes"
```

---

## 9. Assumptions & Contracts

### 9.1 Tool Catalog Assumptions

| Assumption                     | Description                                                 |
|--------------------------------|-------------------------------------------------------------|
| **Tools seeded by MCP Server** | Business Service expects `tools` collection to be populated |
| **Tool slug is stable**        | Once created, tool slug should not change                   |
| **Vertical filtering**         | Tool `vertical` must match business `domain` or be "all"    |
| **Tier hierarchy**             | free < pro < enterprise (higher tiers include lower)        |

### 9.2 Authentication Contracts

| Contract                       | Description                                                        |
|--------------------------------|--------------------------------------------------------------------|
| **JWT in header**              | All authenticated endpoints expect `Authorization: Bearer <token>` |
| **Token contains user_id**     | JWT `sub` claim contains `user_id`                                 |
| **Token contains business_id** | JWT `business_id` claim (if user has business)                     |
| **Token expiry**               | Access token: 24 hours, Refresh token: 7 days                      |

### 9.3 Business Registration Contract

| Contract                 | Description                                 |
|--------------------------|---------------------------------------------|
| **Immediate activation** | Business status set to `active` immediately |
| **No enrichment**        | Website crawling/enrichment removed         |
| **Domain required**      | `domain` and `subdomain` must be provided   |
| **Phone required**       | `phone` is required for registration        |

### 9.4 Document Upload Contract

| Contract                | Description                                        |
|-------------------------|----------------------------------------------------|
| **Supported types**     | PDF, DOC, DOCX, TXT                                |
| **Max size**            | 10MB per file                                      |
| **Storage key format**  | `documents/{business_id}/{document_id}.{ext}`      |
| **Metadata in MongoDB** | Document metadata stored in `documents` collection |

### 9.5 Response Format Contract

**Success Response:**

```json
{
  "success": true,
  "message": "Optional message",
  "data": { ... }
}
```

**Error Response:**

```json
{
  "success": false,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human readable message"
  }
}
```

---

## 10. Security

### 10.1 Authentication

- **Password hashing:** bcrypt with salt
- **JWT tokens:** HS256 algorithm
- **Token refresh:** Refresh tokens stored in `sessions` collection
- **Session invalidation:** Logout invalidates refresh token

### 10.2 Authorization

| Role             | Permissions                                 |
|------------------|---------------------------------------------|
| `business_owner` | Own business CRUD, documents, tool requests |
| `admin`          | All businesses read, status changes         |
| `super_admin`    | All operations including user management    |

### 10.3 Data Protection

- **Business isolation:** Users can only access their own business
- **Document isolation:** Documents scoped to `business_id`
- **Tool request ownership:** Can only delete own pending requests

### 10.4 Rate Limiting

| Endpoint                   | Limit                     |
|----------------------------|---------------------------|
| `/auth/login`              | 5 attempts per 15 minutes |
| `/auth/resend-otp`         | 3 per hour                |
| `/businesses/me/documents` | 10 uploads per hour       |

---

## Appendix A: Status Transitions

```
┌─────────┐
│  DRAFT  │ ──────────────────────────────────────┐
└────┬────┘                                        │
     │ Registration Complete                       │
     ▼                                             │
┌─────────┐                                        │
│ ACTIVE  │ ◄─────────────────────────────────────┤
└────┬────┘                                        │
     │ Admin Suspend                               │
     ▼                                             │
┌───────────┐                                      │
│ SUSPENDED │ ─────────────────────────────────────┘
└───────────┘   Admin Reactivate
```

---

## Appendix B: Error Codes

| Code                        | HTTP Status | Description                 |
|-----------------------------|-------------|-----------------------------|
| `INVALID_CREDENTIALS`       | 401         | Wrong email/password        |
| `EMAIL_EXISTS`              | 409         | Email already registered    |
| `PHONE_EXISTS`              | 409         | Phone already registered    |
| `BUSINESS_EXISTS`           | 409         | Business already registered |
| `NO_BUSINESS`               | 404         | User has no business        |
| `BUSINESS_NOT_FOUND`        | 404         | Business ID not found       |
| `INVALID_STATUS_TRANSITION` | 400         | Invalid status change       |
| `INVALID_FILE_TYPE`         | 400         | Unsupported file type       |
| `FILE_TOO_LARGE`            | 400         | File exceeds size limit     |
| `RATE_LIMITED`              | 429         | Too many requests           |
| `ACCOUNT_SUSPENDED`         | 403         | Account is suspended        |

---

## Appendix C: Running Locally

```bash
# 1. Clone repository
cd om-insights-business-service

# 2. Create virtual environment
python -m venv venv
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set environment variables
cp .env.example .env
# Edit .env with your MongoDB URI, etc.

# 5. Run server
python app.py
# Server runs on http://localhost:8005

# 6. Access docs
open http://localhost:8005/docs
```

---

*Document maintained by OmInsights Engineering Team*