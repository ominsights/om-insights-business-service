# UI Integration Guide - Business Service APIs

> **Version:** 1.0.0  
> **Last Updated:** January 2026  
> **Purpose:** Guide for Admin Portal UI to integrate with Business Service APIs

---

## Overview

This document describes the Business Service APIs that the Admin Portal UI should use. It covers:

1. What's available and working
2. What's new (tool requests, tool catalog)
3. What UI needs to change
4. API contracts with examples

**Primary Verticals:** Legal (Lawyers) and CA (Chartered Accountants)

These are professionals who benefit most from RAG + customized tools:

- Lawyers: Document search, precedent finder, contract analyzer, draft generator
- CAs: GST lookup, income tax lookup, compliance tracker, financial analyzer

---

## Architecture Reminder

```
┌─────────────────────────────────────────────────────────────────┐
│                        ADMIN PORTAL UI                           │
│                                                                  │
│   Calls Business Service for:     Calls Context Engine for:     │
│   • Auth (login, register)        • Query execution              │
│   • Business profile              • (Direct call, not proxied)   │
│   • Tool catalog                                                 │
│   • Tool requests                                                │
│   • Documents (metadata)                                         │
└─────────────────────────────────────────────────────────────────┘
```

**Key Point:** UI calls Context Engine DIRECTLY for queries, not through Business Service.

---

## Base URLs

| Service          | Local                   | Production                      |
|------------------|-------------------------|---------------------------------|
| Business Service | `http://localhost:8005` | `https://api.ominsights.in`     |
| Context Engine   | `http://localhost:8000` | `https://context.ominsights.in` |

---

## Authentication

All authenticated endpoints require JWT token in header:

```
Authorization: Bearer <access_token>
```

Token is obtained from `/v1/auth/login` response.

---

## API Endpoints - What's Available

### 1. Authentication (Existing - No Changes)

| Endpoint            | Method | Auth | Description          |
|---------------------|--------|------|----------------------|
| `/v1/auth/register` | POST   | No   | Register new user    |
| `/v1/auth/login`    | POST   | No   | Login, get tokens    |
| `/v1/auth/refresh`  | POST   | No   | Refresh access token |
| `/v1/auth/me`       | GET    | Yes  | Get current user     |
| `/v1/auth/logout`   | POST   | No   | Invalidate session   |

### 2. Business Management (Existing - No Changes)

| Endpoint                      | Method | Auth | Description           |
|-------------------------------|--------|------|-----------------------|
| `/v1/businesses/register`     | POST   | Yes  | Register business     |
| `/v1/businesses/me`           | GET    | Yes  | Get my business       |
| `/v1/businesses/me`           | PUT    | Yes  | Update my business    |
| `/v1/businesses/me/tools`     | GET    | Yes  | Get tool config (old) |
| `/v1/businesses/me/analytics` | GET    | Yes  | Get analytics         |

### 3. Tool Requests (NEW)

| Endpoint                                   | Method | Auth | Description            |
|--------------------------------------------|--------|------|------------------------|
| `/v1/businesses/me/tool-requests`          | POST   | Yes  | Submit tool request    |
| `/v1/businesses/me/tool-requests`          | GET    | Yes  | List my requests       |
| `/v1/businesses/me/tool-requests/{id}`     | GET    | Yes  | Get request details    |
| `/v1/businesses/me/tool-requests/{id}`     | DELETE | Yes  | Delete pending request |
| `/v1/businesses/tool-requests/discover`    | GET    | Yes  | Discover all requests  |
| `/v1/businesses/tool-requests/{id}/upvote` | POST   | Yes  | Upvote a request       |
| `/v1/businesses/tool-requests/{id}/upvote` | DELETE | Yes  | Remove upvote          |

### 4. Tool Catalog (NEW)

| Endpoint                                | Method | Auth | Description         |
|-----------------------------------------|--------|------|---------------------|
| `/v1/businesses/me/tool-catalog`        | GET    | Yes  | Get available tools |
| `/v1/businesses/me/tool-catalog/{slug}` | GET    | Yes  | Get tool details    |

---

## NEW API Details

### Tool Request - Submit

**POST** `/v1/businesses/me/tool-requests`

Submit a request for a new tool.

**Request:**

```json
{
  "request_text": "I need a tool to compare two contracts and highlight differences",
  "use_case": "I often need to compare old and new versions of contracts",
  "frequency": "weekly",
  "current_workaround": "I manually read both and make notes. Takes 2-3 hours."
}
```

**Response:**

```json
{
  "success": true,
  "message": "Tool request submitted successfully. We'll review it soon!",
  "data": {
    "request_id": "req_abc123def456",
    "business_id": "biz_xyz789",
    "request_text": "I need a tool to compare two contracts...",
    "use_case": "I often need to compare...",
    "frequency": "weekly",
    "current_workaround": "I manually read both...",
    "status": "pending",
    "upvotes": 0,
    "has_upvoted": false,
    "created_at": "2026-01-25T10:30:00Z",
    "implemented_tool_id": null
  }
}
```

**Validation:**

- `request_text`: Required, 10-1000 characters
- `use_case`: Optional, max 500 characters
- `frequency`: Optional, one of: daily, weekly, monthly, occasionally
- `current_workaround`: Optional, max 500 characters

---

### Tool Request - List My Requests

**GET** `/v1/businesses/me/tool-requests?status=pending&page=1&page_size=20`

**Query Parameters:**

- `status`: Filter by status (pending, reviewing, approved, rejected, implemented)
- `page`: Page number (default: 1)
- `page_size`: Items per page (default: 20, max: 50)

**Response:**

```json
{
  "success": true,
  "requests": [
    {
      "request_id": "req_abc123",
      "business_id": "biz_xyz789",
      "request_text": "I need a tool to...",
      "status": "pending",
      "upvotes": 5,
      "has_upvoted": false,
      "created_at": "2026-01-25T10:30:00Z"
    }
  ],
  "total": 3,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

### Tool Request - Discover (See Others' Requests)

**GET** `/v1/businesses/tool-requests/discover?page=1&page_size=20`

Shows pending requests from ALL businesses, sorted by upvotes.
Use this to let users discover and upvote requests they also want.

**Response:** Same format as "List My Requests"

---

### Tool Request - Upvote

**POST** `/v1/businesses/tool-requests/{request_id}/upvote`

Upvote a tool request (can't upvote your own).

**Response:**

```json
{
  "success": true,
  "message": "Upvote added!",
  "data": {
    "request_id": "req_abc123",
    "upvotes": 6,
    "has_upvoted": true
  }
}
```

**Errors:**

- `400 ALREADY_UPVOTED`: Already upvoted this request
- `400 INVALID_OPERATION`: Can't upvote your own request

---

### Tool Request - Remove Upvote

**DELETE** `/v1/businesses/tool-requests/{request_id}/upvote`

Remove your upvote from a request.

---

### Tool Catalog - Get All Tools

**GET** `/v1/businesses/me/tool-catalog?category=search`

Get all available tools for the business.

**Query Parameters:**

- `category`: Filter by category (search, analysis, info, generation)

**Response:**

```json
{
  "success": true,
  "tools": [
    {
      "tool_id": "tool_document_search",
      "name": "Document Search",
      "slug": "document_search",
      "description": "Search across all your uploaded documents using natural language",
      "short_description": "Search your documents",
      "category": "search",
      "tier": "free",
      "icon": "search",
      "is_featured": true,
      "available": true,
      "tags": ["search", "documents", "semantic"]
    },
    {
      "tool_id": "tool_precedent_finder",
      "name": "Precedent Finder",
      "slug": "precedent_finder",
      "description": "Find relevant case precedents and judgments",
      "short_description": "Find case precedents",
      "category": "search",
      "tier": "pro",
      "icon": "scale",
      "is_featured": true,
      "available": false,
      "tags": ["precedent", "cases", "legal"]
    }
  ],
  "business_tier": "free",
  "business_domain": "legal",
  "total_available": 3,
  "total_locked": 6
}
```

**Key Fields:**

- `available`: Whether the business can use this tool (based on tier)
- `tier`: Tool's tier requirement (free, pro, enterprise)
- `business_tier`: Current business's tier

---

### Tool Catalog - Get Tool Details

**GET** `/v1/businesses/me/tool-catalog/{tool_slug}`

Get detailed information about a specific tool.

**Response:**

```json
{
  "success": true,
  "tool": {
    "tool_id": "tool_document_search",
    "name": "Document Search",
    "slug": "document_search",
    "description": "Search across all your uploaded documents using natural language",
    "short_description": "Search your documents",
    "category": "search",
    "tier": "free",
    "icon": "search",
    "is_featured": true,
    "available": true,
    "tags": ["search", "documents", "semantic"],
    "input_schema": {
      "type": "object",
      "properties": {
        "query": {"type": "string", "description": "What to search for"},
        "limit": {"type": "integer", "description": "Maximum results"}
      },
      "required": ["query"]
    },
    "output_schema": {},
    "analytics": {
      "total_executions": 15420,
      "success_rate": 0.97,
      "avg_latency_ms": 450
    }
  }
}
```

---

## UI Changes Required

### 1. Dashboard Changes

**Add Query Interface:**

- Add a query input box at the top of dashboard
- Show available tools as selectable chips/cards
- Call Context Engine directly for query execution

**Add "Request a Tool" Link:**

- Small link/button: "Missing a tool? Request one"
- Opens tool request form modal

**Add Recent Queries Section:**

- Show last 5 queries (from Context Engine)
- Quick re-run capability

### 2. Review Flow Changes

**Add Tool Request Form:**

- During business review step, show: "What tools would help your business?"
- Form fields:
    - What tool do you need? (required)
    - How would you use it? (optional)
    - How often? (dropdown: daily/weekly/monthly/occasionally)
    - What do you do currently? (optional)

### 3. New Tool Catalog Section

**Option A:** Add as new nav item "Tools"
**Option B:** Add as section in Dashboard

**Features:**

- Grid of tool cards
- Filter by category
- Show locked tools with "Pro" badge
- Click to see tool details

### 4. Tool Request Discovery (Optional - Phase 2)

- Page to see all pending requests
- Upvote button on each
- Sort by upvotes

---

## Context Engine Integration

For query execution, UI calls Context Engine directly:

**POST** `http://localhost:8000/v1/query`

```json
{
  "business_id": "biz_xyz789",
  "session_id": "sess_abc123",
  "query": "Do you have vegan options under ₹200?",
  "tools": ["search_menu"]
}
```

**Response:**

```json
{
  "success": true,
  "response": "Yes! We have 3 vegan options under ₹200...",
  "tools_used": ["search_menu"],
  "sources": [...],
  "route": "full_pipeline",
  "latency_ms": 2500
}
```

---

## Error Handling

All errors follow this format:

```json
{
  "detail": {
    "code": "ERROR_CODE",
    "message": "Human readable message"
  }
}
```

**Common Error Codes:**

- `NO_BUSINESS`: User hasn't registered a business
- `BUSINESS_NOT_FOUND`: Business doesn't exist
- `NOT_FOUND`: Resource not found
- `INVALID_REQUEST`: Validation failed
- `ALREADY_UPVOTED`: Already upvoted this request
- `INVALID_OPERATION`: Operation not allowed

---

## TypeScript Types for UI

```typescript
// Tool Request
interface ToolRequest {
  request_id: string;
  business_id: string;
  request_text: string;
  use_case?: string;
  frequency?: 'daily' | 'weekly' | 'monthly' | 'occasionally';
  current_workaround?: string;
  status: 'pending' | 'reviewing' | 'approved' | 'rejected' | 'implemented';
  upvotes: number;
  has_upvoted: boolean;
  created_at: string;
  implemented_tool_id?: string;
}

interface CreateToolRequestInput {
  request_text: string;
  use_case?: string;
  frequency?: string;
  current_workaround?: string;
}

// Tool Catalog
interface Tool {
  tool_id: string;
  name: string;
  slug: string;
  description: string;
  short_description: string;
  category: string;
  tier: 'free' | 'pro' | 'enterprise';
  icon: string;
  is_featured: boolean;
  available: boolean;
  tags: string[];
}

interface ToolCatalogResponse {
  success: boolean;
  tools: Tool[];
  business_tier: string;
  business_domain: string;
  total_available: number;
  total_locked: number;
}

// List Response
interface ToolRequestListResponse {
  success: boolean;
  requests: ToolRequest[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}
```

---

## Migration Notes

### Routes Being Deprecated

The `/v1/pivot/*` routes are being deprecated. Use these instead:

| Old Route             | New Route                        |
|-----------------------|----------------------------------|
| `/v1/pivot/tools`     | `/v1/businesses/me/tool-catalog` |
| `/v1/pivot/documents` | Keep for now (TODO)              |
| `/v1/pivot/usage`     | Keep for now (TODO)              |

### UI Service Updates

Update Angular services to use new endpoints:

```typescript
// OLD (pivot.service.ts)
getToolCatalog() {
  return this.http.get('/v1/pivot/tools');
}

// NEW (business.service.ts or tool.service.ts)
getToolCatalog(category?: string) {
  const params = category ? { category } : {};
  return this.http.get('/v1/businesses/me/tool-catalog', { params });
}
```

---

## Summary

**What's New:**

1. Tool Request API - Submit, list, upvote tool requests
2. Tool Catalog API - Get tools from MongoDB (not hardcoded)

**What UI Needs to Do:**

1. Add query interface to Dashboard
2. Add tool request form (in Review flow + Dashboard)
3. Add tool catalog display
4. Update services to use new endpoints

**What's NOT Changing:**

1. Auth flow
2. Business registration flow
3. Enrichment flow
4. Analytics

---

*Document Status: READY FOR UI IMPLEMENTATION*

---

## UI Implementation Status

> **Updated:** January 25, 2026

### What's Been Built

#### 1. New Angular Services

| Service        | File                             | Purpose                      |
|----------------|----------------------------------|------------------------------|
| `ToolService`  | `core/services/tool.service.ts`  | Tool catalog & tool requests |
| `QueryService` | `core/services/query.service.ts` | Context Engine queries       |

#### 2. New Angular Models

| Model                       | File                        | Purpose          |
|-----------------------------|-----------------------------|------------------|
| `Tool`, `ToolRequest`, etc. | `core/models/tool.model.ts` | Type definitions |

#### 3. New Shared Components

| Component                  | File                                   | Purpose                      |
|----------------------------|----------------------------------------|------------------------------|
| `QueryInterfaceComponent`  | `shared/components/query-interface/`   | AI query input on dashboard  |
| `ToolCatalogComponent`     | `shared/components/tool-catalog/`      | Display available tools      |
| `ToolRequestFormComponent` | `shared/components/tool-request-form/` | Modal form for tool requests |

#### 4. Updated Components

| Component                 | Changes                                                  |
|---------------------------|----------------------------------------------------------|
| `OwnerDashboardComponent` | Added Query Interface, Tool Catalog, Tool Request button |
| `BusinessReviewComponent` | Added Tool Request section during review flow            |

### Environment Configuration

AI query calls should use the authenticated Business Service API:

```typescript
apiUrl: 'http://localhost:8005/v1'
```

Do not ship Context Engine service credentials in Angular environment files. The UI calls `/v1/query`; Business Service validates the JWT, injects trusted business/user context, and signs the Context Engine request server-side.

Added feature flags:

```typescript
features: {
  queryInterface: true,
  toolRequests: true,
}
```

---

## Component Usage

### Query Interface

The Query Interface is displayed on the dashboard when business is LIVE:

```html
<app-query-interface [businessId]="business()?.business_id || ''"></app-query-interface>
```

Features:

- Natural language query input
- Tool selection chips
- Response display with latency
- Query history (last 3)

### Tool Catalog

Displays available tools with tier badges:

```html
<app-tool-catalog 
  (requestTool)="showToolRequestForm.set(true)"
  (toolSelected)="onToolSelected($event)"
></app-tool-catalog>
```

Features:

- Grid of tool cards
- Category filtering
- Tier badges (free/pro/enterprise)
- Locked tool indicators
- "Request a Tool" link

### Tool Request Form

Modal form for submitting tool requests:

```html
@if (showToolRequestForm()) {
  <app-tool-request-form
    (close)="showToolRequestForm.set(false)"
    (submitted)="onToolRequestSubmitted()"
  ></app-tool-request-form>
}
```

Form fields:

- What tool do you need? (required, 10-1000 chars)
- How would you use it? (optional)
- How often? (dropdown: daily/weekly/monthly/occasionally)
- What do you do currently? (optional)

---

## Data Flow

### Query Flow (Dashboard → Context Engine)

```
User types query
    ↓
QueryInterfaceComponent
    ↓
QueryService.executeQuery()
    ↓
POST http://localhost:8000/v1/query
    ↓
Response displayed in UI
```

### Tool Request Flow (UI → Business Service)

```
User clicks "Request a Tool"
    ↓
ToolRequestFormComponent opens
    ↓
User fills form, submits
    ↓
ToolService.createToolRequest()
    ↓
POST /v1/businesses/me/tool-requests
    ↓
Success toast, modal closes
```

### Tool Catalog Flow (UI → Business Service)

```
Dashboard loads
    ↓
ToolCatalogComponent.ngOnInit()
    ↓
ToolService.getToolCatalog()
    ↓
GET /v1/businesses/me/tool-catalog
    ↓
Tools displayed in grid
```

---

## Next Steps

### Phase 1 (Current) ✅

- [x] Backend: Tool Request API
- [x] Backend: Tool Catalog API
- [x] UI: Query Interface component
- [x] UI: Tool Catalog component
- [x] UI: Tool Request Form component
- [x] UI: Dashboard integration
- [x] UI: Review flow integration

### Phase 2 (TODO)

- [ ] Tool Request Discovery page (see/upvote others' requests)
- [ ] Tool Details modal
- [ ] Query history persistence
- [ ] Document upload integration

### Phase 3 (Future)

- [ ] Real-time query streaming
- [ ] Tool usage analytics
- [ ] Custom tool configuration

---

*Document Status: IMPLEMENTATION COMPLETE - READY FOR TESTING*
