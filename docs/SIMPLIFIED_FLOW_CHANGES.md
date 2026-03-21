# Simplified Business Registration Flow

**Date:** January 2026  
**Status:** Implemented

## Overview

The business registration flow has been simplified to provide immediate access to AI tools after registration. The
previous multi-step enrichment process has been removed.

## Old Flow (Deprecated)

```
Register → Enriching (crawl website) → Pending Review → Verified → Live
```

**Problems with old flow:**

- Too many steps before users could use the product
- Website crawling was unreliable and slow (2-5 minutes)
- Users felt stuck during "enriching" state
- Complex state management in UI and backend
- Not all businesses have websites

## New Flow (Current)

```
Register → Active (immediate access to Query Interface + Tools)
```

**Benefits:**

- Users get value immediately
- Simpler UX - no waiting states
- Reduced complexity in codebase
- Better conversion (less drop-off)

---

## Changes Made

### Frontend (Angular Admin Portal)

#### 1. Business Registration Component

**File:** `admin-portal/src/app/features/owner/business-register/business-register.component.ts`

- Simplified to 3 steps: Business Info → Contact → Review
- Removed required `website_url` and `google_business_url` fields
- Website is now optional
- Removed file upload section

#### 2. Owner Dashboard Component

**File:** `admin-portal/src/app/features/owner/owner-dashboard/owner-dashboard.component.ts`

- Removed `enriching`, `pending_review`, `verified` status handling
- Shows Query Interface + Tool Catalog immediately for any business
- Removed enrichment polling logic
- Removed EnrichmentService dependency
- Removed stats (moved to Analytics page)
- Simplified to: No Business → Has Business (show tools)

#### 3. Business Model

**File:** `admin-portal/src/app/core/models/business.model.ts`

- Added `ACTIVE` as primary status
- Updated `BUSINESS_DOMAINS` to focus on Legal and CA verticals
- Updated `STATUS_CONFIGS` with simplified transitions

---

### Backend (Business Service)

#### 1. Registration Endpoint

**File:** `api/v1/user/routes.py`

- Removed `EnrichmentService` dependency
- Business status set to `active` immediately after creation
- Response returns `status: "active"` and `next_step: "dashboard"`
- Website URL stored but not processed

#### 2. API Router

**File:** `api/v1/router.py`

- Removed enrichment router import and inclusion
- Only auth, user, and admin routes remain

#### 3. Dependencies

**File:** `api/dependencies.py`

- Removed `EnrichmentService` from ServiceContainer
- Removed `get_enrichment_service()` function

#### 4. Request Models

**File:** `models/requests.py`

- Made `website_url` and `google_business_url` optional
- Updated examples to use Legal vertical
- Updated `RegisterBusinessResponse` for simplified flow

#### 5. Business Status Enum

**File:** `models/business.py`

```python
class BusinessStatus(str, Enum):
    DRAFT = "draft"      # Initial state (brief)
    ACTIVE = "active"    # PRIMARY STATE - business can use tools
    SUSPENDED = "suspended"  # Admin suspended
    
    # DEPRECATED - kept for backward compatibility
    ENRICHING = "enriching"
    PENDING_REVIEW = "pending_review"
    VERIFIED = "verified"
    LIVE = "live"  # Alias for ACTIVE
```

---

## Deleted Files

### Enrichment Module (Entire folder)

- `enrichment/__init__.py`
- `enrichment/ai_enricher.py`
- `enrichment/config.py`
- `enrichment/crawler.py`
- `enrichment/document_parser.py`
- `enrichment/file_storage.py`
- `enrichment/google_parser.py`
- `enrichment/models.py`
- `enrichment/orchestrator.py`

### Enrichment Routes

- `api/v1/enrichment/__init__.py`
- `api/v1/enrichment/routes.py`

### Enrichment Service

- `services/enrichment_service.py`

### Test Scripts

- `scripts/test_enrichment.py`

---

## API Changes

### POST /v1/businesses/register

**Old Response:**

```json
{
  "success": true,
  "data": {
    "business_id": "kumar_law_mum_001",
    "status": "enriching",
    "next_step": "enrichment",
    "otp_sent_to": "9876543210"
  }
}
```

**New Response:**

```json
{
  "success": true,
  "message": "Welcome! Your business is ready. Start using AI tools now.",
  "data": {
    "business_id": "kumar_law_mum_001",
    "status": "active",
    "next_step": "dashboard",
    "access_token": "...",
    "refresh_token": "...",
    "token_type": "Bearer"
  }
}
```

### Removed Endpoints

- `GET /v1/businesses/me/enrichment` - No longer needed
- `PUT /v1/businesses/me/enrichment` - No longer needed
- `POST /v1/businesses/me/go-live` - No longer needed
- `POST /v1/businesses/me/enrichment/retry` - No longer needed
- `POST /v1/businesses/me/documents` - Moved to future feature

---

## Database Changes

### Business Collection

No schema changes required. The `status` field now primarily uses:

- `active` - Business is ready to use tools
- `suspended` - Business is suspended

### Migration (Optional)

To clean up legacy statuses:

```javascript
// MongoDB shell
db.businesses.updateMany(
  { status: { $in: ["enriching", "pending_review", "verified", "live", "draft"] } },
  { $set: { status: "active" } }
)
```

---

## Testing

### Manual Test Flow

1. Create new user account
2. Register business with minimal info (name, domain, subdomain, city, area, phone, email)
3. Verify redirect to dashboard
4. Confirm Query Interface and Tool Catalog are visible
5. Test a query to ensure tools work

---

## Future Considerations

1. **Document Upload:** Add as optional feature in business settings (not during registration)
2. **Website Sync:** Add optional "Sync from Website" feature for businesses that want it
3. **Progressive Enhancement:** Load additional business data in background after registration