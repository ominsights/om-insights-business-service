# Business Enrichment System - Design Document

## Overview

The Business Enrichment System automatically gathers, processes, and enriches business information from multiple sources (website, Google Business, uploaded documents) to create a comprehensive business profile for the AI assistant.

---

## Status Flow

```
┌─────────┐    ┌───────────┐    ┌────────────────┐    ┌──────────┐    ┌──────┐
│  DRAFT  │ → │ ENRICHING │ → │ PENDING_REVIEW │ → │ VERIFIED │ → │ LIVE │
└─────────┘    └───────────┘    └────────────────┘    └──────────┘    └──────┘
     │              │                   │                  │             │
     │              │                   │                  │             │
  Created      AI crawling         User reviews       Data saved    WhatsApp
  minimal      in progress         AI suggestions     to context    active
  data                             edits & submits    engine
```

### Status Definitions

| Status | Description | Triggered By |
|--------|-------------|--------------|
| `draft` | Business just registered, minimal data | User clicks "Register" |
| `enriching` | AI is crawling and processing data | Automatic after registration |
| `pending_review` | AI data ready, waiting for user review | Enrichment completes |
| `verified` | User reviewed and submitted data | User clicks "Submit for Review" |
| `live` | Business is active, AI assistant serving | Admin approval or auto (configurable) |

---

## Data Sources

| Source | Data Extracted | Required |
|--------|----------------|----------|
| **Website URL** | Description, menu/services, contact, about | ✅ Yes |
| **Google Business URL** | Hours, reviews, photos, address, phone | ✅ Yes |
| **Uploaded Documents** | Menu items, price lists, FAQs | ❌ Optional |
| **User Input** | Business name, domain, location, WhatsApp | ✅ Yes |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           FRONTEND (Angular)                                 │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────────┐   ┌──────────────────┐   ┌──────────────────┐        │
│  │   Registration   │   │    Dashboard     │   │   Review Page    │        │
│  │      Form        │   │  (with status)   │   │  (edit AI data)  │        │
│  └────────┬─────────┘   └────────┬─────────┘   └────────┬─────────┘        │
│           │                      │                      │                   │
└───────────┼──────────────────────┼──────────────────────┼───────────────────┘
            │                      │                      │
            ▼                      ▼                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                        BUSINESS SERVICE (FastAPI)                            │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                         API ENDPOINTS                                │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │  POST /v1/businesses/register     → Create business, trigger enrich │   │
│  │  GET  /v1/businesses/me           → Get business with status        │   │
│  │  GET  /v1/businesses/me/enrichment → Get AI-generated data          │   │
│  │  PUT  /v1/businesses/me/enrichment → Submit reviewed data           │   │
│  │  POST /v1/businesses/me/go-live   → Change status to LIVE           │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                      │                                      │
│                                      ▼                                      │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                    ENRICHMENT MODULE (Independent)                   │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │  enrichment/                                                         │   │
│  │  ├── __init__.py                                                     │   │
│  │  ├── orchestrator.py    ← Coordinates all enrichment tasks          │   │
│  │  ├── crawler.py         ← Crawl4AI website crawler                  │   │
│  │  ├── google_parser.py   ← Parse Google Business page                │   │
│  │  ├── document_parser.py ← Extract from PDFs (PyMuPDF)               │   │
│  │  ├── ai_enricher.py     ← LLM generates description, FAQs           │   │
│  │  ├── models.py          ← Pydantic models for enrichment data       │   │
│  │  └── tasks.py           ← Background task definitions               │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
                                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                              MONGODB                                         │
├─────────────────────────────────────────────────────────────────────────────┤
│  businesses collection (updated schema)                                      │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## PART 1: FRONTEND (Angular Admin Portal)

### 1.1 Registration Form Updates

**File:** `admin-portal/src/app/features/owner/business-register/business-register.component.ts`

#### Updated Form Fields

```typescript
// Step 1: Business Info
business_name: string      // Required, min 2 chars
domain: string             // Required, from BUSINESS_DOMAINS
subdomain: string          // Required, from selected domain
city: string               // Required
area: string               // Required
address: string            // Optional

// Step 2: Data Sources (NEW)
website_url: string        // Required, valid URL
google_business_url: string // Required, must be google.com/maps or google.com/search URL
documents: File[]          // Optional, max 5 files, PDF/images only

// Step 3: Contact Info
whatsapp_number: string    // Required, 10 digits
email: string              // Optional
owner_name: string         // Required
```

#### Validation Rules

| Field | Validation |
|-------|------------|
| `website_url` | Required, valid URL format, must be reachable |
| `google_business_url` | Required, must contain `google.com/maps` or `google.com/search` |
| `documents` | Optional, max 5 files, max 10MB each, PDF/PNG/JPG only |

#### UI Changes

**Step 2: Data Sources (New Step)**
```
┌─────────────────────────────────────────────────────────────────┐
│  Help us learn about your business                              │
│                                                                 │
│  Website URL *                                                  │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ https://elysiumstudiosuites.com                         │   │
│  └─────────────────────────────────────────────────────────┘   │
│  We'll extract your menu, services, and business info           │
│                                                                 │
│  Google Business Link *                                         │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ https://google.com/search?q=elysium+studio+suites       │   │
│  └─────────────────────────────────────────────────────────┘   │
│  We'll get your hours, reviews, and photos                      │
│                                                                 │
│  Upload Documents (Optional)                                    │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  📄 menu.pdf                              ✕              │   │
│  │  📄 price-list.pdf                        ✕              │   │
│  │  + Add more files                                        │   │
│  └─────────────────────────────────────────────────────────┘   │
│  Menu, price list, brochures - helps AI answer better           │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

#### API Request Format

```typescript
// POST /v1/businesses/register
// Content-Type: multipart/form-data

{
  // Basic Info
  "business_name": "Elysium Studio Suites",
  "domain": "hospitality",
  "subdomain": "hotel",
  "city": "Hyderabad",
  "area": "Madhapur",
  "address": "Plot 123, Hitech City",
  
  // Data Sources
  "website_url": "https://elysiumstudiosuites.com",
  "google_business_url": "https://google.com/search?q=elysium+studio+suites+madhapur",
  "documents": [File, File],  // multipart files
  
  // Contact
  "whatsapp_number": "+919876543210",
  "email": "info@elysiumstudiosuites.com",
  "owner_name": "Yaswanth Muppala"
}
```

---

### 1.2 Dashboard Updates

**File:** `admin-portal/src/app/features/owner/owner-dashboard/owner-dashboard.component.ts`

#### Status-Based UI

**When status = `draft` or `enriching`:**
```
┌─────────────────────────────────────────────────────────────────┐
│  🔄 Setting up your AI Assistant...                             │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  ████████████░░░░░░░░░░░░░░░░░░  40%                    │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ✓ Crawling website...                                          │
│  ✓ Fetching Google Business data...                             │
│  ○ Processing documents...                                      │
│  ○ Generating AI content...                                     │
│                                                                 │
│  This usually takes 2-5 minutes. You can leave and come back.   │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

**When status = `pending_review`:**
```
┌─────────────────────────────────────────────────────────────────┐
│  ✅ AI Setup Complete! Review your business profile             │
│                                                                 │
│  We've gathered information about your business.                │
│  Please review and make any corrections before going live.      │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  Review & Edit Profile                              →    │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

**When status = `verified`:**
```
┌─────────────────────────────────────────────────────────────────┐
│  🎉 Your profile is verified! Ready to go live.                 │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  Go Live Now                                        →    │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

**When status = `live`:**
```
(Current dashboard with stats, conversations, etc.)
```

#### Polling Logic

```typescript
// Poll every 5 seconds while status is 'enriching'
ngOnInit() {
  this.loadBusiness();
}

loadBusiness() {
  this.businessService.getMyBusiness().subscribe(business => {
    this.business.set(business);
    
    if (business.status === 'enriching') {
      // Poll every 5 seconds
      setTimeout(() => this.loadBusiness(), 5000);
    }
  });
}
```

---

### 1.3 Review Page (New Component)

**File:** `admin-portal/src/app/features/owner/business-review/business-review.component.ts`

**Route:** `/my/business/review`

#### UI Layout

```
┌─────────────────────────────────────────────────────────────────┐
│  Review Your Business Profile                                    │
│  Make any corrections before your AI assistant goes live         │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  BUSINESS DESCRIPTION                                    [Edit]  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Elysium Studio Suites is a premium boutique hotel       │    │
│  │ located in the heart of Madhapur, Hyderabad. We offer   │    │
│  │ luxurious studio apartments with modern amenities...    │    │
│  └─────────────────────────────────────────────────────────┘    │
│  🤖 AI Confidence: 92%                                           │
│                                                                  │
│  ─────────────────────────────────────────────────────────────  │
│                                                                  │
│  OPERATING HOURS                                         [Edit]  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Monday - Sunday: 24 hours (Check-in: 2 PM)              │    │
│  └─────────────────────────────────────────────────────────┘    │
│  📍 Source: Google Business                                      │
│                                                                  │
│  ─────────────────────────────────────────────────────────────  │
│                                                                  │
│  SERVICES / AMENITIES                                    [Edit]  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ ✓ Free WiFi          ✓ Air Conditioning                 │    │
│  │ ✓ Room Service       ✓ Parking                          │    │
│  │ ✓ 24/7 Reception     ✓ Housekeeping                     │    │
│  │ + Add more                                               │    │
│  └─────────────────────────────────────────────────────────┘    │
│  📍 Source: Website                                              │
│                                                                  │
│  ─────────────────────────────────────────────────────────────  │
│                                                                  │
│  SUGGESTED FAQs                                          [Edit]  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Q: What is the check-in time?                           │    │
│  │ A: Check-in is at 2 PM, check-out is at 11 AM.          │    │
│  │                                                          │    │
│  │ Q: Is parking available?                                 │    │
│  │ A: Yes, free parking is available for guests.           │    │
│  │                                                          │    │
│  │ Q: Do you have WiFi?                                     │    │
│  │ A: Yes, complimentary high-speed WiFi in all rooms.     │    │
│  │                                                          │    │
│  │ + Add FAQ                                                │    │
│  └─────────────────────────────────────────────────────────┘    │
│  🤖 AI Generated based on your business type                     │
│                                                                  │
│  ─────────────────────────────────────────────────────────────  │
│                                                                  │
│  PHOTOS                                                  [Edit]  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ [img1] [img2] [img3] [img4] [+ Add]                     │    │
│  └─────────────────────────────────────────────────────────┘    │
│  📍 Source: Google Business                                      │
│                                                                  │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌─────────────────┐  ┌─────────────────────────────────────┐   │
│  │  Save Draft     │  │  Submit for Verification        →   │   │
│  └─────────────────┘  └─────────────────────────────────────┘   │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

#### API Calls

```typescript
// Load enrichment data
GET /v1/businesses/me/enrichment
Response: {
  "success": true,
  "data": {
    "status": "completed",
    "ai_data": {
      "description": "...",
      "hours": {...},
      "services": [...],
      "faqs": [...],
      "photos": [...],
      "confidence_scores": {
        "description": 0.92,
        "hours": 0.98,
        "services": 0.85
      }
    },
    "sources": {
      "website": { "url": "...", "crawled_at": "..." },
      "google": { "url": "...", "parsed_at": "..." },
      "documents": [...]
    }
  }
}

// Submit reviewed data
PUT /v1/businesses/me/enrichment
Request: {
  "description": "...",  // User-edited
  "hours": {...},
  "services": [...],
  "faqs": [...],
  "photos": [...]
}
Response: {
  "success": true,
  "message": "Profile submitted for verification",
  "data": {
    "status": "verified"  // or "pending_review" if admin approval needed
  }
}
```

---

### 1.4 New Files to Create (Frontend)

| File | Purpose |
|------|---------|
| `business-review/business-review.component.ts` | Review page component |
| `business-review/business-review.component.html` | Review page template |
| `core/services/enrichment.service.ts` | API calls for enrichment |
| `core/models/enrichment.model.ts` | TypeScript interfaces |
| `shared/components/file-upload/` | Reusable file upload component |

---

## PART 2: BACKEND (Business Service - FastAPI)

### 2.1 Database Schema Updates

**Collection:** `businesses`

```python
# Updated Business Document Schema
{
    "_id": ObjectId,
    "business_id": "biz_xxx",
    "business_name": "Elysium Studio Suites",
    
    # Classification
    "domain": "hospitality",
    "subdomain": "hotel",
    
    # Location
    "location": {
        "city": "Hyderabad",
        "area": "Madhapur",
        "address": "Plot 123, Hitech City",
        "pincode": "500081",
        "coordinates": { "lat": 17.4485, "lng": 78.3908 }
    },
    
    # Contact
    "contact": {
        "whatsapp": "+919876543210",
        "phone": "+919876543210",
        "email": "info@elysiumstudiosuites.com"
    },
    
    # Owner
    "owner_id": "user_xxx",
    "owner_name": "Yaswanth Muppala",
    
    # STATUS (Updated)
    "status": "draft|enriching|pending_review|verified|live|suspended",
    
    # DATA SOURCES (New)
    "data_sources": {
        "website_url": "https://elysiumstudiosuites.com",
        "google_business_url": "https://google.com/search?q=...",
        "documents": [
            {
                "document_id": "doc_xxx",
                "filename": "menu.pdf",
                "url": "s3://bucket/documents/doc_xxx.pdf",
                "uploaded_at": "2024-01-15T10:30:00Z"
            }
        ]
    },
    
    # ENRICHMENT (New)
    "enrichment": {
        "status": "pending|in_progress|completed|failed",
        "started_at": "2024-01-15T10:30:00Z",
        "completed_at": "2024-01-15T10:35:00Z",
        "error": null,
        
        # AI-generated data (for review)
        "ai_data": {
            "description": "Elysium Studio Suites is a premium...",
            "hours": {
                "monday": { "open": "00:00", "close": "23:59", "is_24h": true },
                "tuesday": { "open": "00:00", "close": "23:59", "is_24h": true },
                # ... other days
            },
            "services": [
                { "name": "Free WiFi", "description": "High-speed internet" },
                { "name": "Room Service", "description": "24/7 available" }
            ],
            "menu_items": [
                { "name": "Continental Breakfast", "price": 500, "category": "Breakfast" }
            ],
            "faqs": [
                { "question": "What is check-in time?", "answer": "Check-in is at 2 PM" }
            ],
            "photos": [
                { "url": "https://...", "caption": "Lobby", "source": "google" }
            ],
            "reviews_summary": {
                "average_rating": 4.5,
                "total_reviews": 128,
                "highlights": ["Clean rooms", "Great location", "Friendly staff"]
            },
            "confidence_scores": {
                "description": 0.92,
                "hours": 0.98,
                "services": 0.85,
                "faqs": 0.78
            }
        },
        
        # Source metadata
        "crawl_results": {
            "website": {
                "url": "https://elysiumstudiosuites.com",
                "crawled_at": "2024-01-15T10:31:00Z",
                "pages_crawled": 5,
                "status": "success"
            },
            "google": {
                "url": "https://google.com/search?q=...",
                "parsed_at": "2024-01-15T10:32:00Z",
                "status": "success"
            },
            "documents": [
                {
                    "document_id": "doc_xxx",
                    "parsed_at": "2024-01-15T10:33:00Z",
                    "pages": 3,
                    "status": "success"
                }
            ]
        }
    },
    
    # VERIFIED DATA (User-approved, used by context engine)
    "verified_data": {
        "description": "...",
        "hours": {...},
        "services": [...],
        "menu_items": [...],
        "faqs": [...],
        "photos": [...],
        "verified_at": "2024-01-15T11:00:00Z"
    },
    
    # Tool configuration
    "tool_config": {
        "custom_tools": [],
        "disabled_tools": []
    },
    
    # Metadata
    "plan": "free|starter|growth|pro",
    "is_active": true,
    "created_at": "2024-01-15T10:30:00Z",
    "updated_at": "2024-01-15T11:00:00Z",
    "activated_at": null,
    "deleted_at": null
}
```

---

### 2.2 API Endpoints

#### 2.2.1 Register Business (Updated)

```
POST /v1/businesses/register
Content-Type: multipart/form-data
Authorization: Bearer <token>
```

**Request:**
```
business_name: Elysium Studio Suites
domain: hospitality
subdomain: hotel
city: Hyderabad
area: Madhapur
address: Plot 123, Hitech City
website_url: https://elysiumstudiosuites.com
google_business_url: https://google.com/search?q=elysium+studio+suites
whatsapp_number: +919876543210
email: info@elysiumstudiosuites.com
owner_name: Yaswanth Muppala
documents: [file1.pdf, file2.pdf]  (multipart)
```

**Response (201 Created):**
```json
{
    "success": true,
    "message": "Business registered. AI enrichment started.",
    "data": {
        "business_id": "biz_xxx",
        "business_name": "Elysium Studio Suites",
        "status": "enriching",
        "enrichment": {
            "status": "in_progress",
            "estimated_time_seconds": 180
        },
        "access_token": "eyJ...",
        "refresh_token": "eyJ..."
    }
}
```

**Backend Logic:**
1. Validate all required fields
2. Create business document with `status: "draft"`
3. Upload documents to S3 (if any)
4. Update status to `"enriching"`
5. Trigger async enrichment task
6. Generate new JWT with business_id
7. Return response immediately (don't wait for enrichment)

---

#### 2.2.2 Get My Business (Updated)

```
GET /v1/businesses/me
Authorization: Bearer <token>
```

**Response:**
```json
{
    "success": true,
    "data": {
        "business_id": "biz_xxx",
        "business_name": "Elysium Studio Suites",
        "domain": "hospitality",
        "subdomain": "hotel",
        "status": "enriching",
        "location": {...},
        "contact": {...},
        "data_sources": {
            "website_url": "https://...",
            "google_business_url": "https://...",
            "documents": [...]
        },
        "enrichment": {
            "status": "in_progress",
            "started_at": "2024-01-15T10:30:00Z",
            "progress": {
                "website_crawl": "completed",
                "google_parse": "in_progress",
                "document_parse": "pending",
                "ai_generation": "pending"
            }
        },
        "created_at": "2024-01-15T10:30:00Z"
    }
}
```

---

#### 2.2.3 Get Enrichment Data (New)

```
GET /v1/businesses/me/enrichment
Authorization: Bearer <token>
```

**Response (when completed):**
```json
{
    "success": true,
    "data": {
        "status": "completed",
        "completed_at": "2024-01-15T10:35:00Z",
        "ai_data": {
            "description": "Elysium Studio Suites is a premium boutique hotel...",
            "hours": {
                "monday": { "open": "00:00", "close": "23:59", "is_24h": true },
                "tuesday": { "open": "00:00", "close": "23:59", "is_24h": true }
            },
            "services": [
                { "name": "Free WiFi", "description": "High-speed internet in all rooms" },
                { "name": "Room Service", "description": "Available 24/7" }
            ],
            "menu_items": [],
            "faqs": [
                { 
                    "question": "What is the check-in time?", 
                    "answer": "Check-in is at 2 PM, check-out is at 11 AM." 
                },
                { 
                    "question": "Is parking available?", 
                    "answer": "Yes, free parking is available for all guests." 
                }
            ],
            "photos": [
                { "url": "https://...", "caption": "Hotel Exterior", "source": "google" }
            ],
            "reviews_summary": {
                "average_rating": 4.5,
                "total_reviews": 128,
                "highlights": ["Clean rooms", "Great location"]
            },
            "confidence_scores": {
                "description": 0.92,
                "hours": 0.98,
                "services": 0.85,
                "faqs": 0.78
            }
        },
        "sources": {
            "website": {
                "url": "https://elysiumstudiosuites.com",
                "crawled_at": "2024-01-15T10:31:00Z",
                "pages_crawled": 5
            },
            "google": {
                "url": "https://google.com/search?q=...",
                "parsed_at": "2024-01-15T10:32:00Z"
            },
            "documents": [
                { "filename": "menu.pdf", "parsed_at": "2024-01-15T10:33:00Z" }
            ]
        }
    }
}
```

**Response (when in progress):**
```json
{
    "success": true,
    "data": {
        "status": "in_progress",
        "started_at": "2024-01-15T10:30:00Z",
        "progress": {
            "website_crawl": { "status": "completed", "completed_at": "..." },
            "google_parse": { "status": "in_progress" },
            "document_parse": { "status": "pending" },
            "ai_generation": { "status": "pending" }
        },
        "estimated_remaining_seconds": 120
    }
}
```

---

#### 2.2.4 Submit Reviewed Data (New)

```
PUT /v1/businesses/me/enrichment
Authorization: Bearer <token>
Content-Type: application/json
```

**Request:**
```json
{
    "description": "Elysium Studio Suites is a premium boutique hotel...",
    "hours": {
        "monday": { "open": "00:00", "close": "23:59", "is_24h": true }
    },
    "services": [
        { "name": "Free WiFi", "description": "High-speed internet" }
    ],
    "menu_items": [],
    "faqs": [
        { "question": "What is check-in time?", "answer": "2 PM" }
    ],
    "photos": [
        { "url": "https://...", "caption": "Lobby" }
    ]
}
```

**Response:**
```json
{
    "success": true,
    "message": "Profile verified successfully",
    "data": {
        "business_id": "biz_xxx",
        "status": "verified",
        "verified_at": "2024-01-15T11:00:00Z"
    }
}
```

**Backend Logic:**
1. Validate submitted data
2. Save to `verified_data` field
3. Update status to `"verified"`
4. Sync to context engine (if applicable)

---

#### 2.2.5 Go Live (New)

```
POST /v1/businesses/me/go-live
Authorization: Bearer <token>
```

**Response:**
```json
{
    "success": true,
    "message": "Your business is now live!",
    "data": {
        "business_id": "biz_xxx",
        "status": "live",
        "activated_at": "2024-01-15T11:05:00Z",
        "whatsapp_number": "+919876543210"
    }
}
```

**Backend Logic:**
1. Verify business has `verified_data`
2. Update status to `"live"`
3. Set `activated_at` timestamp
4. Trigger WhatsApp webhook setup (if needed)

---

### 2.3 Enrichment Module Structure

```
business-service/
├── app/
│   ├── api/
│   │   └── v1/
│   │       └── businesses.py      # Updated endpoints
│   ├── services/
│   │   └── business_service.py    # Updated service
│   │
│   └── enrichment/                # NEW MODULE (Independent)
│       ├── __init__.py
│       ├── models.py              # Pydantic models
│       ├── orchestrator.py        # Main coordinator
│       ├── crawler.py             # Website crawler (Crawl4AI)
│       ├── google_parser.py       # Google Business parser
│       ├── document_parser.py     # PDF/image parser
│       ├── ai_enricher.py         # LLM content generation
│       ├── tasks.py               # Background tasks
│       └── config.py              # Enrichment settings
```

---

### 2.4 Enrichment Module Details

#### 2.4.1 Models (`enrichment/models.py`)

```python
from pydantic import BaseModel, HttpUrl
from typing import Optional, List, Dict
from datetime import datetime
from enum import Enum

class EnrichmentStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"

class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"

class ServiceItem(BaseModel):
    name: str
    description: Optional[str] = None
    price: Optional[float] = None
    category: Optional[str] = None

class MenuItem(BaseModel):
    name: str
    description: Optional[str] = None
    price: Optional[float] = None
    category: Optional[str] = None
    is_vegetarian: Optional[bool] = None
    is_available: bool = True

class FAQ(BaseModel):
    question: str
    answer: str
    category: Optional[str] = None

class Photo(BaseModel):
    url: str
    caption: Optional[str] = None
    source: str  # "website", "google", "uploaded"

class OperatingHours(BaseModel):
    open: str  # "09:00"
    close: str  # "22:00"
    is_24h: bool = False
    is_closed: bool = False

class ReviewsSummary(BaseModel):
    average_rating: Optional[float] = None
    total_reviews: int = 0
    highlights: List[str] = []

class AIGeneratedData(BaseModel):
    description: Optional[str] = None
    hours: Optional[Dict[str, OperatingHours]] = None
    services: List[ServiceItem] = []
    menu_items: List[MenuItem] = []
    faqs: List[FAQ] = []
    photos: List[Photo] = []
    reviews_summary: Optional[ReviewsSummary] = None
    confidence_scores: Dict[str, float] = {}

class CrawlResult(BaseModel):
    url: str
    status: TaskStatus
    crawled_at: Optional[datetime] = None
    pages_crawled: int = 0
    raw_content: Optional[str] = None
    error: Optional[str] = None

class EnrichmentProgress(BaseModel):
    website_crawl: TaskStatus = TaskStatus.PENDING
    google_parse: TaskStatus = TaskStatus.PENDING
    document_parse: TaskStatus = TaskStatus.PENDING
    ai_generation: TaskStatus = TaskStatus.PENDING

class EnrichmentResult(BaseModel):
    status: EnrichmentStatus
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    progress: EnrichmentProgress
    ai_data: Optional[AIGeneratedData] = None
    crawl_results: Dict[str, CrawlResult] = {}
    error: Optional[str] = None
```

---

#### 2.4.2 Orchestrator (`enrichment/orchestrator.py`)

```python
"""
Enrichment Orchestrator
Coordinates all enrichment tasks for a business
"""

import asyncio
from datetime import datetime
from typing import Optional
import logging

from .models import (
    EnrichmentStatus, TaskStatus, EnrichmentResult, 
    EnrichmentProgress, AIGeneratedData, CrawlResult
)
from .crawler import WebsiteCrawler
from .google_parser import GoogleBusinessParser
from .document_parser import DocumentParser
from .ai_enricher import AIEnricher

logger = logging.getLogger(__name__)

class EnrichmentOrchestrator:
    """
    Orchestrates the enrichment process for a business.
    
    Flow:
    1. Crawl website (parallel)
    2. Parse Google Business (parallel)
    3. Parse uploaded documents (parallel)
    4. Generate AI content (after all sources collected)
    5. Save results
    """
    
    def __init__(
        self,
        website_crawler: WebsiteCrawler,
        google_parser: GoogleBusinessParser,
        document_parser: DocumentParser,
        ai_enricher: AIEnricher
    ):
        self.website_crawler = website_crawler
        self.google_parser = google_parser
        self.document_parser = document_parser
        self.ai_enricher = ai_enricher
    
    async def enrich_business(
        self,
        business_id: str,
        website_url: str,
        google_url: str,
        document_urls: list[str],
        domain: str,
        subdomain: str,
        business_name: str
    ) -> EnrichmentResult:
        """
        Main enrichment entry point.
        Runs all enrichment tasks and returns consolidated result.
        """
        result = EnrichmentResult(
            status=EnrichmentStatus.IN_PROGRESS,
            started_at=datetime.utcnow(),
            progress=EnrichmentProgress()
        )
        
        try:
            # Step 1: Crawl all sources in parallel
            logger.info(f"Starting enrichment for business {business_id}")
            
            website_task = self._crawl_website(website_url)
            google_task = self._parse_google(google_url)
            docs_task = self._parse_documents(document_urls)
            
            website_result, google_result, docs_result = await asyncio.gather(
                website_task, google_task, docs_task,
                return_exceptions=True
            )
            
            # Update progress
            result.progress.website_crawl = self._get_task_status(website_result)
            result.progress.google_parse = self._get_task_status(google_result)
            result.progress.document_parse = self._get_task_status(docs_result)
            
            # Store crawl results
            result.crawl_results = {
                "website": website_result if not isinstance(website_result, Exception) else None,
                "google": google_result if not isinstance(google_result, Exception) else None,
                "documents": docs_result if not isinstance(docs_result, Exception) else None
            }
            
            # Step 2: Generate AI content
            result.progress.ai_generation = TaskStatus.IN_PROGRESS
            
            ai_data = await self.ai_enricher.generate_content(
                website_data=website_result if not isinstance(website_result, Exception) else None,
                google_data=google_result if not isinstance(google_result, Exception) else None,
                document_data=docs_result if not isinstance(docs_result, Exception) else None,
                domain=domain,
                subdomain=subdomain,
                business_name=business_name
            )
            
            result.ai_data = ai_data
            result.progress.ai_generation = TaskStatus.COMPLETED
            
            # Mark as completed
            result.status = EnrichmentStatus.COMPLETED
            result.completed_at = datetime.utcnow()
            
            logger.info(f"Enrichment completed for business {business_id}")
            
        except Exception as e:
            logger.error(f"Enrichment failed for business {business_id}: {e}")
            result.status = EnrichmentStatus.FAILED
            result.error = str(e)
        
        return result
    
    async def _crawl_website(self, url: str) -> CrawlResult:
        """Crawl website and extract content"""
        return await self.website_crawler.crawl(url)
    
    async def _parse_google(self, url: str) -> CrawlResult:
        """Parse Google Business page"""
        return await self.google_parser.parse(url)
    
    async def _parse_documents(self, urls: list[str]) -> list[dict]:
        """Parse uploaded documents"""
        if not urls:
            return []
        return await self.document_parser.parse_all(urls)
    
    def _get_task_status(self, result) -> TaskStatus:
        if isinstance(result, Exception):
            return TaskStatus.FAILED
        if result is None:
            return TaskStatus.SKIPPED
        return TaskStatus.COMPLETED
```

---

#### 2.4.3 Website Crawler (`enrichment/crawler.py`)

```python
"""
Website Crawler using Crawl4AI
Extracts business information from websites
"""

import asyncio
from typing import Optional
from datetime import datetime
import logging

# Crawl4AI - https://github.com/unclecode/crawl4ai
from crawl4ai import AsyncWebCrawler
from crawl4ai.extraction_strategy import LLMExtractionStrategy

from .models import CrawlResult, TaskStatus

logger = logging.getLogger(__name__)

class WebsiteCrawler:
    """
    Crawls business websites and extracts relevant information.
    Uses Crawl4AI for LLM-optimized content extraction.
    """
    
    def __init__(self, max_pages: int = 10, timeout: int = 30):
        self.max_pages = max_pages
        self.timeout = timeout
    
    async def crawl(self, url: str) -> CrawlResult:
        """
        Crawl a website and extract business information.
        
        Args:
            url: Website URL to crawl
            
        Returns:
            CrawlResult with extracted content
        """
        result = CrawlResult(
            url=url,
            status=TaskStatus.IN_PROGRESS,
            crawled_at=datetime.utcnow()
        )
        
        try:
            async with AsyncWebCrawler(verbose=False) as crawler:
                # Crawl main page
                page_result = await crawler.arun(
                    url=url,
                    timeout=self.timeout
                )
                
                if page_result.success:
                    result.raw_content = page_result.markdown
                    result.pages_crawled = 1
                    result.status = TaskStatus.COMPLETED
                    
                    # Try to crawl important subpages
                    subpages = self._find_important_pages(page_result)
                    for subpage_url in subpages[:self.max_pages - 1]:
                        try:
                            sub_result = await crawler.arun(
                                url=subpage_url,
                                timeout=self.timeout
                            )
                            if sub_result.success:
                                result.raw_content += f"\n\n---PAGE: {subpage_url}---\n\n"
                                result.raw_content += sub_result.markdown
                                result.pages_crawled += 1
                        except Exception as e:
                            logger.warning(f"Failed to crawl subpage {subpage_url}: {e}")
                else:
                    result.status = TaskStatus.FAILED
                    result.error = "Failed to crawl main page"
                    
        except Exception as e:
            logger.error(f"Website crawl failed for {url}: {e}")
            result.status = TaskStatus.FAILED
            result.error = str(e)
        
        return result
    
    def _find_important_pages(self, page_result) -> list[str]:
        """
        Find important subpages to crawl (menu, about, contact, services)
        """
        important_keywords = [
            'menu', 'food', 'services', 'about', 'contact',
            'rooms', 'amenities', 'facilities', 'pricing', 'rates'
        ]
        
        links = []
        # Extract links from page and filter by keywords
        # Implementation depends on Crawl4AI's link extraction
        
        return links
```

---

#### 2.4.4 Google Business Parser (`enrichment/google_parser.py`)

```python
"""
Google Business Page Parser
Extracts business info from Google search/maps results
"""

import re
from typing import Optional, Dict
from datetime import datetime
import logging

import httpx
from bs4 import BeautifulSoup

from .models import CrawlResult, TaskStatus, OperatingHours, ReviewsSummary

logger = logging.getLogger(__name__)

class GoogleBusinessParser:
    """
    Parses Google Business information from search results page.
    Extracts hours, reviews, photos, and contact info.
    """
    
    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
    
    async def parse(self, url: str) -> CrawlResult:
        """
        Parse Google Business page and extract information.
        
        Args:
            url: Google search or maps URL
            
        Returns:
            CrawlResult with extracted business data
        """
        result = CrawlResult(
            url=url,
            status=TaskStatus.IN_PROGRESS,
            crawled_at=datetime.utcnow()
        )
        
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(url, headers=self.headers)
                response.raise_for_status()
                
                html = response.text
                soup = BeautifulSoup(html, 'html.parser')
                
                # Extract structured data
                extracted = {
                    "hours": self._extract_hours(soup),
                    "rating": self._extract_rating(soup),
                    "reviews_count": self._extract_reviews_count(soup),
                    "address": self._extract_address(soup),
                    "phone": self._extract_phone(soup),
                    "photos": self._extract_photos(soup),
                    "highlights": self._extract_highlights(soup)
                }
                
                result.raw_content = str(extracted)
                result.status = TaskStatus.COMPLETED
                
        except Exception as e:
            logger.error(f"Google parse failed for {url}: {e}")
            result.status = TaskStatus.FAILED
            result.error = str(e)
        
        return result
    
    def _extract_hours(self, soup: BeautifulSoup) -> Optional[Dict]:
        """Extract operating hours from Google Business"""
        # Implementation: Parse hours from Google's HTML structure
        # This varies based on Google's current HTML format
        pass
    
    def _extract_rating(self, soup: BeautifulSoup) -> Optional[float]:
        """Extract average rating"""
        pass
    
    def _extract_reviews_count(self, soup: BeautifulSoup) -> int:
        """Extract total review count"""
        pass
    
    def _extract_address(self, soup: BeautifulSoup) -> Optional[str]:
        """Extract business address"""
        pass
    
    def _extract_phone(self, soup: BeautifulSoup) -> Optional[str]:
        """Extract phone number"""
        pass
    
    def _extract_photos(self, soup: BeautifulSoup) -> list[str]:
        """Extract photo URLs"""
        pass
    
    def _extract_highlights(self, soup: BeautifulSoup) -> list[str]:
        """Extract review highlights/keywords"""
        pass
```

---

#### 2.4.5 AI Enricher (`enrichment/ai_enricher.py`)

```python
"""
AI Content Enricher
Uses LLM to generate business description, FAQs, and enhance data
"""

from typing import Optional, Dict, List
import logging
import json

from .models import (
    AIGeneratedData, FAQ, ServiceItem, MenuItem,
    CrawlResult, OperatingHours, ReviewsSummary
)

logger = logging.getLogger(__name__)

# Domain-specific FAQ templates
DOMAIN_FAQ_TEMPLATES = {
    "hospitality": {
        "hotel": [
            "What is the check-in and check-out time?",
            "Is parking available?",
            "Do you have WiFi?",
            "Is breakfast included?",
            "Do you allow pets?",
            "What payment methods do you accept?"
        ]
    },
    "food_beverage": {
        "cafe": [
            "What are your opening hours?",
            "Do you have WiFi?",
            "Do you take reservations?",
            "Do you have vegan options?",
            "Is there outdoor seating?",
            "Do you offer delivery?"
        ],
        "restaurant": [
            "What are your opening hours?",
            "Do you take reservations?",
            "Do you have vegetarian options?",
            "Is there parking?",
            "Do you offer home delivery?",
            "What cuisines do you serve?"
        ]
    },
    # ... more domains
}

class AIEnricher:
    """
    Uses LLM to generate and enhance business content.
    """
    
    def __init__(self, llm_client):
        """
        Args:
            llm_client: LLM client (OpenAI, Claude, etc.)
        """
        self.llm = llm_client
    
    async def generate_content(
        self,
        website_data: Optional[CrawlResult],
        google_data: Optional[CrawlResult],
        document_data: Optional[list],
        domain: str,
        subdomain: str,
        business_name: str
    ) -> AIGeneratedData:
        """
        Generate AI content from crawled data.
        
        Returns:
            AIGeneratedData with description, FAQs, etc.
        """
        result = AIGeneratedData()
        
        # Combine all source content
        context = self._build_context(
            website_data, google_data, document_data,
            domain, subdomain, business_name
        )
        
        # Generate description
        result.description = await self._generate_description(context, business_name)
        result.confidence_scores["description"] = 0.9  # Placeholder
        
        # Extract/enhance services
        result.services = await self._extract_services(context, domain, subdomain)
        result.confidence_scores["services"] = 0.85
        
        # Extract menu items (if applicable)
        if domain == "food_beverage":
            result.menu_items = await self._extract_menu(context)
            result.confidence_scores["menu_items"] = 0.8
        
        # Generate FAQs
        result.faqs = await self._generate_faqs(context, domain, subdomain, business_name)
        result.confidence_scores["faqs"] = 0.75
        
        # Extract hours from Google data
        if google_data and google_data.raw_content:
            result.hours = self._parse_hours(google_data.raw_content)
            result.confidence_scores["hours"] = 0.95
        
        # Extract photos
        result.photos = self._extract_photos(website_data, google_data)
        
        # Extract reviews summary
        if google_data:
            result.reviews_summary = self._parse_reviews(google_data.raw_content)
        
        return result
    
    def _build_context(self, website_data, google_data, document_data, domain, subdomain, business_name) -> str:
        """Build context string from all sources"""
        parts = [f"Business: {business_name}", f"Type: {domain} / {subdomain}"]
        
        if website_data and website_data.raw_content:
            parts.append(f"Website Content:\n{website_data.raw_content[:5000]}")
        
        if google_data and google_data.raw_content:
            parts.append(f"Google Business Data:\n{google_data.raw_content}")
        
        if document_data:
            for doc in document_data:
                parts.append(f"Document ({doc.get('filename', 'unknown')}):\n{doc.get('content', '')[:2000]}")
        
        return "\n\n".join(parts)
    
    async def _generate_description(self, context: str, business_name: str) -> str:
        """Generate business description using LLM"""
        prompt = f"""
        Based on the following information, write a professional 2-3 sentence description 
        for {business_name}. Focus on what makes this business unique and what customers 
        can expect.
        
        {context}
        
        Description:
        """
        
        response = await self.llm.generate(prompt)
        return response.strip()
    
    async def _generate_faqs(self, context: str, domain: str, subdomain: str, business_name: str) -> List[FAQ]:
        """Generate FAQs based on domain and extracted content"""
        # Get domain-specific questions
        template_questions = DOMAIN_FAQ_TEMPLATES.get(domain, {}).get(subdomain, [])
        
        prompt = f"""
        Based on the following business information, generate answers for these FAQs.
        If the information is not available, provide a reasonable default answer.
        
        Business: {business_name}
        
        {context}
        
        Questions to answer:
        {json.dumps(template_questions)}
        
        Return as JSON array: [{{"question": "...", "answer": "..."}}]
        """
        
        response = await self.llm.generate(prompt)
        
        try:
            faqs_data = json.loads(response)
            return [FAQ(**faq) for faq in faqs_data]
        except:
            return []
    
    async def _extract_services(self, context: str, domain: str, subdomain: str) -> List[ServiceItem]:
        """Extract services/amenities from content"""
        prompt = f"""
        Extract all services, amenities, or features offered by this business.
        
        {context}
        
        Return as JSON array: [{{"name": "...", "description": "..."}}]
        """
        
        response = await self.llm.generate(prompt)
        
        try:
            services_data = json.loads(response)
            return [ServiceItem(**s) for s in services_data]
        except:
            return []
    
    async def _extract_menu(self, context: str) -> List[MenuItem]:
        """Extract menu items from content"""
        # Similar implementation
        pass
    
    def _parse_hours(self, google_content: str) -> Dict[str, OperatingHours]:
        """Parse operating hours from Google data"""
        # Implementation
        pass
    
    def _extract_photos(self, website_data, google_data) -> list:
        """Extract photo URLs from sources"""
        # Implementation
        pass
    
    def _parse_reviews(self, google_content: str) -> ReviewsSummary:
        """Parse reviews summary from Google data"""
        # Implementation
        pass
```

---

### 2.5 Background Task Processing

#### Option A: Simple Threading (For MVP)

```python
# enrichment/tasks.py
import asyncio
import threading
from typing import Callable

def run_enrichment_async(business_id: str, enrichment_func: Callable):
    """
    Run enrichment in background thread.
    Simple approach for MVP - no external dependencies.
    """
    def _run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(enrichment_func(business_id))
        finally:
            loop.close()
    
    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
```

#### Option B: Celery (For Production Scale)

```python
# enrichment/tasks.py
from celery import Celery

celery_app = Celery('enrichment', broker='redis://localhost:6379/0')

@celery_app.task
def enrich_business_task(business_id: str, website_url: str, google_url: str, ...):
    """Celery task for business enrichment"""
    # Run enrichment
    pass
```

**Recommendation:** Start with Option A (threading) for MVP, migrate to Celery when scaling.

---

### 2.6 File Upload Handling

#### For MVP: Local Storage

```python
# app/services/file_service.py
import os
import uuid
from pathlib import Path

UPLOAD_DIR = Path("uploads/documents")

async def save_uploaded_file(file: UploadFile, business_id: str) -> str:
    """Save uploaded file and return path"""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    
    file_id = str(uuid.uuid4())
    ext = Path(file.filename).suffix
    filename = f"{business_id}_{file_id}{ext}"
    filepath = UPLOAD_DIR / filename
    
    content = await file.read()
    with open(filepath, "wb") as f:
        f.write(content)
    
    return str(filepath)
```

#### For Production: S3

```python
# app/services/file_service.py
import boto3
import uuid

s3_client = boto3.client('s3')
BUCKET_NAME = "ominsights-documents"

async def save_uploaded_file(file: UploadFile, business_id: str) -> str:
    """Upload file to S3 and return URL"""
    file_id = str(uuid.uuid4())
    ext = Path(file.filename).suffix
    key = f"documents/{business_id}/{file_id}{ext}"
    
    content = await file.read()
    s3_client.put_object(Bucket=BUCKET_NAME, Key=key, Body=content)
    
    return f"s3://{BUCKET_NAME}/{key}"
```

---

## PART 3: IMPLEMENTATION CHECKLIST

### Phase 1: Backend Foundation
- [ ] Update Business model with new fields (data_sources, enrichment, verified_data)
- [ ] Create enrichment module structure
- [ ] Implement basic orchestrator
- [ ] Update `/businesses/register` endpoint
- [ ] Add `/businesses/me/enrichment` endpoint
- [ ] Add `/businesses/me/enrichment` PUT endpoint
- [ ] Add `/businesses/me/go-live` endpoint

### Phase 2: Enrichment Implementation
- [ ] Implement WebsiteCrawler with Crawl4AI
- [ ] Implement GoogleBusinessParser
- [ ] Implement DocumentParser (PDF extraction)
- [ ] Implement AIEnricher with LLM integration
- [ ] Add background task processing
- [ ] Add file upload handling

### Phase 3: Frontend Updates
- [ ] Update registration form (add website URL, Google URL, file upload)
- [ ] Update form validation
- [ ] Update dashboard with status-based UI
- [ ] Create Review page component
- [ ] Add polling for enrichment status
- [ ] Add Go Live functionality

### Phase 4: Testing & Polish
- [ ] Test full flow end-to-end
- [ ] Handle edge cases (crawl failures, timeouts)
- [ ] Add error handling and retry logic
- [ ] Add logging and monitoring
- [ ] Performance optimization

---

## Dependencies to Install

### Backend (Python)
```bash
# Crawling
pip install crawl4ai
pip install httpx
pip install beautifulsoup4

# Document parsing
pip install pymupdf  # For PDF
pip install pillow   # For images

# File handling
pip install python-multipart  # For file uploads

# Optional: Background tasks
pip install celery
pip install redis
```

### Frontend (Angular)
```bash
# No new dependencies needed
# Using built-in Angular features
```

---

## Configuration

### Environment Variables (Backend)

```env
# LLM settings (OpenAI)
OPENAI_API_KEY=sk-proj-xxx

# Enrichment settings
ENRICHMENT_TIMEOUT_SECONDS=300
ENRICHMENT_MAX_PAGES=10
ENRICHMENT_MAX_FILE_SIZE_MB=10

# File storage (S3 preferred, local fallback)
FILE_STORAGE_TYPE=s3  # or "local"
S3_BUCKET_NAME=ominsights-documents
AWS_REGION=ap-south-1
AWS_ACCESS_KEY_ID=xxx
AWS_SECRET_ACCESS_KEY=xxx

# Local storage fallback
LOCAL_UPLOAD_DIR=./uploads/documents
```

---

## Error Handling

### Enrichment Failures

| Scenario | Handling |
|----------|----------|
| Website unreachable | Mark website_crawl as failed, continue with other sources |
| Google page blocked | Mark google_parse as failed, continue with other sources |
| All sources fail | Set enrichment status to "failed", allow manual retry |
| LLM timeout | Retry up to 3 times, then fail |
| Partial data | Generate what's possible, mark confidence as low |

### User Experience

- If enrichment fails, show user-friendly message
- Allow manual data entry as fallback
- Provide "Retry Enrichment" button
- Show which sources succeeded/failed

---

## Future Enhancements

1. **Real-time progress updates** via WebSocket
2. **Scheduled re-enrichment** to keep data fresh
3. **Multi-language support** for content generation
4. **Image analysis** for menu/photo extraction
5. **Competitor analysis** from Google search results
6. **Review sentiment analysis**
7. **Auto-suggest improvements** based on successful businesses

---

## Implementation Decisions (Finalized)

| Decision | Choice | Notes |
|----------|--------|-------|
| **LLM** | OpenAI GPT-4 | Using `OPENAI_API_KEY` env var |
| **File Storage** | S3 (with local fallback) | Use S3 if available, else local |
| **Background Tasks** | Simple Threading | No Celery for MVP |
| **Admin Approval** | Auto-verify | `verified` → `live` automatic |

### Status Flow (Simplified)
```
draft → enriching → pending_review → verified → live (auto)
                                         ↓
                              (No admin approval needed)
```

---

*Document Version: 1.0*
*Last Updated: December 30, 2024*
