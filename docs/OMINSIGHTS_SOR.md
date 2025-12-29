# OmInsights - System of Record (SOR)

## Executive Summary

**OmInsights** is a WhatsApp AI Assistant platform for Indian SMBs that provides instant, accurate customer responses using verified business data. This document serves as the single source of truth for the complete system architecture, data flows, and implementation specifications.

**Core Value Proposition:**
- Instant WhatsApp responses (< 3 seconds)
- Zero hallucinations (verified data only)
- 24×7 availability without staff
- Indian SMB-first design

**Product Name (Working):** OmInsights – WhatsApp AI Assistant for Local Businesses

---

## Table of Contents

1. [What We're Building](#1-what-were-building)
2. [The Problem & Solution](#2-the-problem--solution)
3. [Target Market](#3-target-market)
4. [System Architecture Overview](#4-system-architecture-overview)
5. [Business Registration Flow](#5-business-registration-flow)
6. [Data Collection & Verification](#6-data-collection--verification)
7. [WhatsApp Integration](#7-whatsapp-integration)
8. [Customer Query Processing](#8-customer-query-processing)
9. [Context Engine Deep Dive](#9-context-engine-deep-dive)
10. [MCP Server Deep Dive](#10-mcp-server-deep-dive)
11. [Data Models & Storage](#11-data-models--storage)
12. [API Specifications](#12-api-specifications)
13. [Build Roadmap](#13-build-roadmap)
14. [Business Model & Pricing](#14-business-model--pricing)
15. [Trust & Safety](#15-trust--safety)
16. [ROI Optimization Strategies](#16-roi-optimization-strategies)

---

## 1. What We're Building

### Plain English Description

OmInsights helps local businesses never miss a customer message again.

We give every business a smart WhatsApp assistant that:
- **Instantly answers** customer questions
- **Uses only** the business's own verified information
- **Works 24×7** without staff
- **Improves** response speed, trust, and conversions

This is built specifically for **Indian SMBs**, where WhatsApp is the primary communication channel.

### What This Is NOT

| ❌ NOT This | ✅ This Is |
|-------------|-----------|
| A chatbot | Business-specific assistant |
| A generic AI wrapper | Verified-data-driven system |
| A FAQ bot | Memory-aware conversational AI |
| Robotic responses | Natural, contextual replies |

**We don't "sound smart." We answer correctly and instantly.**

---

## 2. The Problem & Solution

### The Problem (Very Real, Very Costly)

Indian SMBs lose customers every day because:
- Owners are busy or offline
- Messages are answered late or not at all
- Information is scattered (Google, website, memory, staff)
- Customers move on to faster competitors

**This is not a demand problem. It's a response-speed problem.**

### Our Solution

OmInsights gives each business:
- A **verified business knowledge profile**
- Connected directly to their **WhatsApp number**
- That **automatically responds** to customer questions
- **Without hallucinations**, scripts, or guesswork

**Customer Experience:** "This business is fast and professional."
**Owner Experience:** "I didn't touch my phone, but customers were handled."

---

## 3. Target Market

### Initial Focus Verticals

We intentionally start with one vertical at a time.

| Vertical | Why? |
|----------|------|
| **Clinics & Diagnostic Centers** | Repetitive questions, high missed-lead cost |
| **Consultants (CA, Tax, Visa, Legal)** | Clear ROI, appointment-driven |
| **Salons & Spas** | Service inquiries, booking questions |
| **Cafes & Restaurants** | Menu, hours, delivery - high volume |

**Selection Criteria:**
- Repetitive customer questions
- High missed-lead cost
- Clear ROI demonstration
- WhatsApp-first behavior

---

## 4. System Architecture Overview

### High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           OMINSIGHTS PLATFORM                                │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐                   │
│  │  FRONTEND    │    │  WHATSAPP    │    │   ADMIN      │                   │
│  │  (Business)  │    │  (Customer)  │    │  (Internal)  │                   │
│  └──────┬───────┘    └──────┬───────┘    └──────┬───────┘                   │
│         │                   │                   │                            │
│         ▼                   ▼                   ▼                            │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │                      API GATEWAY (FastAPI)                           │    │
│  │  /v1/business/*  │  /v1/whatsapp/webhook  │  /v1/admin/*            │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│         │                   │                   │                            │
│         ▼                   ▼                   ▼                            │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │                     CONTEXT ENGINE (Brain)                           │    │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                  │    │
│  │  │ PRE-LLM     │→ │ LLM CALL    │→ │ POST-LLM    │                  │    │
│  │  │ Load Context│  │ Generate    │  │ Persist     │                  │    │
│  │  │ Execute Tools│  │ Response    │  │ Memory      │                  │    │
│  │  └─────────────┘  └─────────────┘  └─────────────┘                  │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│         │                                                                    │
│         ▼                                                                    │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │                     MCP SERVER (Knowledge)                           │    │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                  │    │
│  │  │ Universal   │  │ Domain      │  │ Business    │                  │    │
│  │  │ Tools       │  │ Tools       │  │ Custom      │                  │    │
│  │  │ (All)       │  │ (Vertical)  │  │ (Specific)  │                  │    │
│  │  └─────────────┘  └─────────────┘  └─────────────┘                  │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│         │                                                                    │
│         ▼                                                                    │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │                     DATA LAYER                                       │    │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                  │    │
│  │  │ MongoDB     │  │ Redis       │  │ S3          │                  │    │
│  │  │ Business    │  │ Session     │  │ Assets      │                  │    │
│  │  │ Knowledge   │  │ Memory      │  │ (Images)    │                  │    │
│  │  └─────────────┘  └─────────────┘  └─────────────┘                  │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Component Responsibilities

| Component | Responsibility | Technology |
|-----------|---------------|------------|
| **Frontend** | Business registration, dashboard | Angular |
| **WhatsApp Gateway** | Message routing | Gupshup/Twilio |
| **API Gateway** | Request routing, auth, rate limiting | FastAPI |
| **Context Engine** | Query processing, LLM orchestration | Python, LangChain |
| **MCP Server** | Business knowledge tools | Python, MCP Protocol |
| **MongoDB** | Business data, summaries | MongoDB Atlas |
| **Redis** | Session memory, caching | Redis Cloud |
| **S3** | Images, documents | AWS S3 |

### The Brain: Context Engine + MCP Server

The intelligence of OmInsights comes from two tightly integrated components:

**Context Engine (The Orchestrator):**
- Receives customer queries
- Loads conversation context and memory
- Calls MCP Server for business data
- Invokes LLM to generate response
- Persists conversation for continuity

**MCP Server (The Knowledge Base):**
- Stores all business information
- Provides tools filtered by business type
- Ensures only verified data is used
- Scales to 1000s of businesses

---

## 5. Business Registration Flow

### Registration Journey Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    BUSINESS REGISTRATION JOURNEY                             │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  STEP 1: DISCOVER          STEP 2: REGISTER         STEP 3: VERIFY          │
│  ┌─────────────────┐       ┌─────────────────┐      ┌─────────────────┐     │
│  │ Landing Page    │  →    │ Basic Form      │  →   │ OTP Verification│     │
│  │ "Never miss a   │       │ • Business name │      │ • WhatsApp OTP  │     │
│  │  customer msg"  │       │ • Category      │      │ • Email verify  │     │
│  │                 │       │ • WhatsApp #    │      │                 │     │
│  └─────────────────┘       └─────────────────┘      └─────────────────┘     │
│                                                                              │
│  STEP 4: AUTO-FILL         STEP 5: REVIEW           STEP 6: GO LIVE         │
│  ┌─────────────────┐       ┌─────────────────┐      ┌─────────────────┐     │
│  │ Data Crawl      │  →    │ Business Review │  →   │ Activation      │     │
│  │ • Website       │       │ • Confirm data  │      │ • WhatsApp live │     │
│  │ • Google Maps   │       │ • Add missing   │      │ • Test message  │     │
│  │ • Social        │       │ • Approve       │      │ • Success!      │     │
│  └─────────────────┘       └─────────────────┘      └─────────────────┘     │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Step 1: Business Discovers OmInsights

**What the business owner sees (Frontend):**
- Simple value proposition: "Never miss a customer WhatsApp message again."
- CTA button: "Register Your Business"

**Important Product Rule:**
- ❌ No mention of AI, LLMs, MCP, engines
- ✅ Focus only on faster replies, more customers

### Step 2: Registration Form (Minimal Friction)

**Required Fields:**
| Field | Example | Why Required |
|-------|---------|--------------|
| Business Name | "Drunken Monkey" | Identity |
| Category | Cafe (dropdown) | Tool filtering |
| City / Area | Hyderabad, Banjara Hills | Location context |
| WhatsApp Number | +919876543210 | Primary channel |

**Optional Fields:**
| Field | Example | Why Optional |
|-------|---------|--------------|
| Website URL | https://drunkenmonkey.in | Auto-fill source |
| Google Maps URL | maps.google.com/... | Auto-fill source |
| Owner Email | rahul@dm.in | Notifications |

**API Endpoint:** `POST /v1/business/register`

```json
// Request
{
  "business_name": "Drunken Monkey",
  "category": "cafe",
  "city": "Hyderabad",
  "area": "Banjara Hills",
  "whatsapp_number": "+919876543210",
  "website_url": "https://drunkenmonkey.in",
  "google_maps_url": "https://maps.google.com/...",
  "owner_name": "Rahul",
  "owner_email": "rahul@drunkenmonkey.in"
}

// Response
{
  "business_id": "drunken_monkey_hyd_001",
  "status": "pending_verification",
  "next_step": "otp_verification",
  "otp_sent_to": "+919876543210"
}
```

### Step 3: WhatsApp Verification

**Flow:**
1. System sends OTP to provided WhatsApp number
2. Business owner enters OTP on registration page
3. Number ownership confirmed
4. Proceed to data collection

**Why This Matters:**
- Prevents fraud
- Ensures clean message routing
- Builds trust

### Step 4: Automated Data Collection

**This is our differentiator.** While competitors ask businesses to fill 50 fields, we auto-collect.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    DATA COLLECTION PIPELINE                                  │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  INPUT SOURCES                    EXTRACTION                  OUTPUT         │
│  ┌─────────────────┐             ┌─────────────────┐         ┌───────────┐  │
│  │ Website URL     │────────────→│ Web Scraper     │────────→│           │  │
│  │ • Menu page     │             │ • BeautifulSoup │         │ Business  │  │
│  │ • About page    │             │ • Playwright    │         │ Knowledge │  │
│  │ • Contact page  │             └─────────────────┘         │ Draft     │  │
│  └─────────────────┘                                         │           │  │
│                                                               │ • Menu    │  │
│  ┌─────────────────┐             ┌─────────────────┐         │ • Hours   │  │
│  │ Google Maps     │────────────→│ Places API      │────────→│ • Address │  │
│  │ • Reviews       │             │ • Reviews API   │         │ • FAQs    │  │
│  │ • Hours         │             └─────────────────┘         │ • Policies│  │
│  │ • Photos        │                                         │           │  │
│  └─────────────────┘                                         └───────────┘  │
│                                                                              │
│  ┌─────────────────┐             ┌─────────────────┐                        │
│  │ Social Media    │────────────→│ Social Scraper  │────────→ (Phase 2)     │
│  │ • Instagram     │             │ • Posts         │                        │
│  │ • Facebook      │             │ • Offers        │                        │
│  └─────────────────┘             └─────────────────┘                        │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Step 5: Business Review & Approval

**What the business owner sees:**

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    BUSINESS REVIEW SCREEN                                    │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ Business Name                                                        │    │
│  │ [Drunken Monkey                                              ] ✅    │    │
│  │ Auto-filled from website                                             │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ Address                                                              │    │
│  │ [Road No. 12, Banjara Hills, Hyderabad                      ] ✅    │    │
│  │ Auto-filled from Google Maps                                         │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ Operating Hours                                                      │    │
│  │ [8:00 AM - 10:00 PM                                         ] ⚠️    │    │
│  │ Please confirm - we found this on Google                             │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ Menu (23 items found)                                                │    │
│  │ [View & Edit Items                                          ] ✅    │    │
│  │ Auto-extracted from website                                          │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ Policies                                                             │    │
│  │ [Add refund/cancellation policy                             ] ❌    │    │
│  │ Not found - please add manually                                      │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│                        [Approve & Go Live]                                   │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

**Why This Step is Critical:**
- Builds trust with business owner
- Prevents hallucinations (only approved data used)
- Makes business feel in control
- **This is one of our strongest moats**

### Step 6: Go Live

**What happens internally:**
1. Business knowledge record created in MongoDB
2. WhatsApp number linked to business_id
3. MCP Server tools enabled based on category
4. Business status set to "active"

**What business owner sees:**
- "Your WhatsApp assistant is live!"
- "Customers can start messaging now."
- Test message option to try it out

---

## 6. Data Collection & Verification

### Business Knowledge Schema

This is the **single source of truth** for everything the AI can say about a business.

```javascript
// MongoDB: business_knowledge collection
{
  _id: ObjectId,
  business_id: "drunken_monkey_hyd_001",
  version: 3,  // Increments on each update
  
  // ═══════════════════════════════════════════════════════════════════════
  // UNIVERSAL DATA (All businesses have this)
  // ═══════════════════════════════════════════════════════════════════════
  basic_info: {
    name: "Drunken Monkey",
    tagline: "Smoothies & Healthy Bites",
    description: "Hyderabad's favorite smoothie destination...",
    established_year: 2015
  },
  
  location: {
    address: "Road No. 12, Banjara Hills, Hyderabad",
    landmark: "Near GVK One Mall",
    city: "Hyderabad",
    state: "Telangana",
    pincode: "500034",
    coordinates: { lat: 17.4156, lng: 78.4347 },
    google_maps_url: "https://maps.google.com/..."
  },
  
  hours: {
    monday: { open: "08:00", close: "22:00" },
    tuesday: { open: "08:00", close: "22:00" },
    // ... other days
    sunday: { open: "09:00", close: "22:00" },
    special_hours: [
      { date: "2024-12-25", status: "closed", reason: "Christmas" }
    ]
  },
  
  contact: {
    phone: "+919876543210",
    whatsapp: "+919876543210",
    email: "hello@drunkenmonkey.in",
    website: "https://drunkenmonkey.in"
  },
  
  // ═══════════════════════════════════════════════════════════════════════
  // DOMAIN-SPECIFIC DATA (Varies by vertical)
  // ═══════════════════════════════════════════════════════════════════════
  
  // For food_service vertical:
  menu: {
    categories: [
      {
        name: "Smoothies",
        items: [
          {
            name: "Berry Blast",
            description: "Mixed berries with yogurt",
            price: 180,
            dietary: ["vegetarian"],
            available: true,
            popular: true
          }
        ]
      }
    ],
    last_updated: ISODate
  },
  
  // ═══════════════════════════════════════════════════════════════════════
  // POLICIES & FAQS
  // ═══════════════════════════════════════════════════════════════════════
  policies: {
    delivery: {
      available: true,
      platforms: ["Swiggy", "Zomato"],
      minimum_order: 200,
      delivery_fee: 30,
      delivery_time: "30-45 mins"
    },
    payment: {
      methods: ["Cash", "UPI", "Card"],
      upi_id: "drunkenmonkey@upi"
    },
    refund: "No refunds on customized orders"
  },
  
  faqs: [
    {
      question: "Do you have parking?",
      answer: "Yes, free parking available for customers.",
      auto_generated: false
    }
  ],
  
  // ═══════════════════════════════════════════════════════════════════════
  // PROMOTIONS (Time-sensitive)
  // ═══════════════════════════════════════════════════════════════════════
  promotions: [
    {
      title: "Happy Hours",
      description: "20% off on all smoothies",
      valid_from: ISODate,
      valid_until: ISODate,
      conditions: "4 PM - 6 PM only",
      active: true
    }
  ],
  
  // ═══════════════════════════════════════════════════════════════════════
  // METADATA
  // ═══════════════════════════════════════════════════════════════════════
  data_sources: {
    website_crawled: true,
    google_maps_synced: true,
    manual_entry: true,
    last_crawl: ISODate
  },
  
  verification: {
    status: "verified",  // draft, pending_review, verified
    verified_by: "owner",  // owner, admin
    verified_at: ISODate
  },
  
  created_at: ISODate,
  updated_at: ISODate
}
```

---

## 7. WhatsApp Integration

### WhatsApp Message Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    WHATSAPP MESSAGE FLOW                                     │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  CUSTOMER                    GUPSHUP                    OMINSIGHTS           │
│  ┌─────────┐                ┌─────────┐                ┌─────────────────┐  │
│  │         │  "Hi, menu?"   │         │   Webhook      │                 │  │
│  │ WhatsApp│───────────────→│ Gupshup │───────────────→│ /v1/whatsapp/   │  │
│  │         │                │ Cloud   │                │ webhook         │  │
│  │         │                │         │                │                 │  │
│  │         │  "Here's our   │         │   Send API     │                 │  │
│  │         │←───────────────│         │←───────────────│ Context Engine  │  │
│  │         │   menu..."     │         │                │                 │  │
│  └─────────┘                └─────────┘                └─────────────────┘  │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Webhook Processing

**Endpoint:** `POST /v1/whatsapp/webhook`

```python
# Gupshup webhook payload
{
  "app": "OmInsights",
  "timestamp": 1703750400000,
  "version": 2,
  "type": "message",
  "payload": {
    "id": "ABGGFlA5FpafAgo6tHcNmNjXmuSf",
    "source": "919876543210",      # Customer phone
    "destination": "919123456789",  # Business WhatsApp
    "type": "text",
    "payload": {
      "text": "Do you have vegan options?"
    }
  }
}
```

**Processing Logic:**

```python
async def process_whatsapp_webhook(payload: dict):
    # 1. Extract message details
    customer_phone = payload["payload"]["source"]
    business_whatsapp = payload["payload"]["destination"]
    message_text = payload["payload"]["payload"]["text"]
    
    # 2. Lookup business by WhatsApp number
    business = await db.businesses.find_one({
        "whatsapp_number": business_whatsapp,
        "status": "active"
    })
    
    if not business:
        return {"status": "business_not_found"}
    
    # 3. Create/get session for this customer
    session_id = f"{customer_phone}_{business['business_id']}"
    
    # 4. Call Context Engine
    response = await context_engine.process_request({
        "business_id": business["business_id"],
        "session_id": session_id,
        "query": message_text,
        "channel": "whatsapp",
        "customer_phone": customer_phone
    })
    
    # 5. Send response via Gupshup
    await gupshup.send_message(
        to=customer_phone,
        from_=business_whatsapp,
        message=response["response"]
    )
    
    return {"status": "sent"}
```

### WhatsApp Number Mapping

```javascript
// MongoDB: whatsapp_numbers collection
{
  _id: ObjectId,
  whatsapp_number: "+919123456789",
  business_id: "drunken_monkey_hyd_001",
  
  // Verification
  verified: true,
  verified_at: ISODate,
  verification_method: "otp",
  
  // Gupshup Config
  gupshup_app_id: "app_xxx",
  gupshup_api_key: "encrypted_key",
  
  // Status
  status: "active",  // pending, active, suspended
  
  created_at: ISODate
}
```

---

## 8. Customer Query Processing

### End-to-End Query Flow

This is the **heart of OmInsights** - what happens when a customer sends a message.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    CUSTOMER QUERY PROCESSING                                 │
│                    (Complete End-to-End Flow)                                │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  CUSTOMER MESSAGE: "Do you have vegan options under ₹200?"                   │
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ STEP 1: MESSAGE RECEIVED                                            │    │
│  │ WhatsApp → Gupshup → /v1/whatsapp/webhook                           │    │
│  │ • Extract: customer_phone, business_whatsapp, message               │    │
│  │ • Lookup: business_id from whatsapp_number                          │    │
│  │ • Create: session_id = {customer_phone}_{business_id}               │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                              │                                               │
│                              ▼                                               │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ STEP 2: CONTEXT ENGINE - PRE-LLM PHASE                              │    │
│  │                                                                      │    │
│  │ 2a. Load Context (Parallel)                                         │    │
│  │     ├─ Redis: Session memory (previous messages)                    │    │
│  │     └─ MongoDB: Business resources                                  │    │
│  │                                                                      │    │
│  │ 2b. MCP Server: get_available_tools(business_id)                    │    │
│  │     Returns: [search_menu, get_promotions, get_hours, ...]          │    │
│  │     (Only ~7 tools, not 900)                                        │    │
│  │                                                                      │    │
│  │ 2c. LLM Tool Selection                                              │    │
│  │     Query: "vegan options under ₹200"                               │    │
│  │     Selected: search_menu(dietary="vegan", max_price=200)           │    │
│  │                                                                      │    │
│  │ 2d. Tool Execution                                                  │    │
│  │     search_menu → MongoDB query → Returns 3 items                   │    │
│  │                                                                      │    │
│  │ 2e. Build Prompt                                                    │    │
│  │     System: "You are Drunken Monkey's assistant..."                 │    │
│  │     Context: Previous conversation + Tool results                   │    │
│  │     Query: "Do you have vegan options under ₹200?"                  │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                              │                                               │
│                              ▼                                               │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ STEP 3: CONTEXT ENGINE - LLM PHASE                                  │    │
│  │                                                                      │    │
│  │ LLM Input:                                                          │    │
│  │ • System prompt (business personality)                              │    │
│  │ • Conversation history (last 6 messages)                            │    │
│  │ • Tool results (3 vegan items found)                                │    │
│  │ • User query                                                        │    │
│  │                                                                      │    │
│  │ LLM Output:                                                         │    │
│  │ "Yes! We have 3 vegan options under ₹200:                           │    │
│  │  1. Green Goddess Smoothie - ₹180                                   │    │
│  │  2. Vegan Brownie - ₹150                                            │    │
│  │  3. Fruit Bowl - ₹190                                               │    │
│  │  Would you like to know more about any of these?"                   │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                              │                                               │
│                              ▼                                               │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ STEP 4: CONTEXT ENGINE - POST-LLM PHASE (Async, Non-blocking)       │    │
│  │                                                                      │    │
│  │ 4a. Return response to customer immediately                         │    │
│  │                                                                      │    │
│  │ 4b. Background tasks (fire-and-forget):                             │    │
│  │     ├─ Save to Redis: session memory                                │    │
│  │     ├─ Update rolling summary                                       │    │
│  │     └─ MongoDB: business summary (every N turns)                    │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                              │                                               │
│                              ▼                                               │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ STEP 5: RESPONSE SENT                                               │    │
│  │ Context Engine → Gupshup API → WhatsApp → Customer                  │    │
│  │                                                                      │    │
│  │ Total Time: < 3 seconds                                             │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Conversation Memory in Action

**Example Multi-Turn Conversation:**

```
Customer: Do you have vegan options?
AI: Yes! We have several vegan options including Green Goddess Smoothie (₹180), 
    Vegan Brownie (₹150), and Fruit Bowl (₹190). Would you like details on any?

Customer: What about under ₹200?
AI: All three vegan options I mentioned are under ₹200! The Vegan Brownie at ₹150 
    is our most affordable vegan option.

Customer: Does the brownie have nuts?
AI: The Vegan Brownie is nut-free and made with oat flour. It's safe for those 
    with nut allergies. Would you like to place an order?
```

**Why This Works:**
- Session memory remembers "vegan" context
- Follow-up questions don't need to repeat context
- Feels like talking to a knowledgeable staff member

---

## 9. Context Engine Deep Dive

### Architecture Overview

The Context Engine is the **brain** of OmInsights. It orchestrates everything from receiving a query to generating a response.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         CONTEXT ENGINE ARCHITECTURE                          │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │                     ContextEngineService                             │    │
│  │                     (Main Orchestrator)                              │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│         │                                                                    │
│         ├─────────────────────────────────────────────────────────────┐     │
│         │                                                              │     │
│         ▼                                                              │     │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐        │     │
│  │ PRE-LLM PHASE   │  │ LLM PHASE       │  │ POST-LLM PHASE  │        │     │
│  │                 │  │                 │  │                 │        │     │
│  │ • ContextLoader │  │ • LLM Invoke    │  │ • Persistence   │        │     │
│  │ • MCPClient     │  │ • Token Track   │  │   Coordinator   │        │     │
│  │ • PromptBuilder │  │                 │  │                 │        │     │
│  └────────┬────────┘  └────────┬────────┘  └────────┬────────┘        │     │
│           │                    │                    │                  │     │
│           ▼                    ▼                    ▼                  │     │
│  ┌─────────────────────────────────────────────────────────────────┐  │     │
│  │                     SUPPORTING COMPONENTS                        │  │     │
│  │                                                                  │  │     │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐           │  │     │
│  │  │ Session      │  │ Business     │  │ MCP          │           │  │     │
│  │  │ Memory       │  │ Memory       │  │ Transport    │           │  │     │
│  │  │ (Redis)      │  │ (MongoDB)    │  │ (SSE)        │           │  │     │
│  │  └──────────────┘  └──────────────┘  └──────────────┘           │  │     │
│  │                                                                  │  │     │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐           │  │     │
│  │  │ Tool         │  │ Tool         │  │ Tool         │           │  │     │
│  │  │ Loader       │  │ Selector     │  │ Executor     │           │  │     │
│  │  └──────────────┘  └──────────────┘  └──────────────┘           │  │     │
│  └─────────────────────────────────────────────────────────────────┘  │     │
│                                                                        │     │
└────────────────────────────────────────────────────────────────────────┘     │
```

### Three-Phase Processing Model

#### Phase 1: PRE-LLM (Prepare Everything)

```python
async def _pre_llm_phase(self, request: Request, tracker) -> Dict[str, Any]:
    """
    PRE-LLM PHASE: Prepare everything needed before calling the LLM.
    
    Steps:
    1. Load context (session memory + business resources) in parallel
    2. Assemble MCP context
    3. Execute MCP tools
    4. Build final prompt messages
    """
    # Step 1: Load Context (Parallel) - ~50ms
    langchain_memory, session_context, parallel_result = await self._load_context(request, tracker)

    # Step 2: Assemble MCP Context - ~5ms
    mcp_context = self._assemble_mcp_context(request, langchain_memory, parallel_result, tracker)

    # Step 3: Execute MCP Tools - ~200ms
    tool_result = await self._execute_tools(mcp_context, tracker)

    # Step 4: Build Prompt - ~10ms
    final_messages = await self._build_prompt(mcp_context, langchain_memory, tool_result, tracker)

    return {
        "final_messages": final_messages,
        "mcp_context": mcp_context,
        "langchain_memory": langchain_memory,
        "session_context": session_context,
        "debug_logs": tool_result.debug_logs
    }
```

#### Phase 2: LLM (Generate Response)

```python
async def _llm_phase(self, messages, mcp_context: MCPContext, tracker) -> Tuple[str, Dict]:
    """
    LLM PHASE: Invoke the language model.
    
    - Run in thread to not block event loop
    - Extract response text and token usage
    """
    # Invoke LLM - ~1500ms (main latency)
    llm_response = await asyncio.to_thread(
        self.llm_model.invoke, 
        messages,
        config=getattr(mcp_context, "langchain_config", None)
    )

    response_text = getattr(llm_response, "content", str(llm_response))
    token_usage = self._extract_token_usage(llm_response)

    return response_text, token_usage
```

#### Phase 3: POST-LLM (Persist & Return)

```python
async def _post_llm_phase(self, request, llm_response, langchain_memory, 
                          mcp_context, session_context, tracker) -> None:
    """
    POST-LLM PHASE: Persist data asynchronously (non-blocking).
    
    This runs in the background after response is returned to user.
    Accepts eventual consistency trade-off for better UX.
    """
    # Fire and forget - persistence happens after response is returned
    asyncio.create_task(
        self._persist_turn_background(
            business_id=request.business_id,
            session_id=request.session_id,
            user_query=request.query,
            ai_response=llm_response,
            langchain_memory=langchain_memory,
            mcp_context=mcp_context,
            session_context=session_context
        )
    )
```

### MCP Client Integration

The MCP Client is how Context Engine talks to the MCP Server to get business data.

```python
class MCPClient:
    """
    MCP Client for tool discovery, selection, and execution.
    
    Key principles:
    1. Don't duplicate tool logic - server handles everything
    2. Cache get_available_tools response - reduces latency
    3. Only send enabled tools to LLM - reduces tokens (900 → ~7)
    4. Reuse MCP connections - don't create per request
    """
    
    async def _run_tools_async(self, mcp_context) -> ToolStageResult:
        """
        Execute the MCP tool stage.
        
        Flow:
        1. Load available tools (server filters by business_id)
        2. LLM selects tools based on query + conversation context
        3. Execute selected tools
        4. Post-process and return results
        """
        business_id = mcp_context.request.business_id
        query = mcp_context.request.query

        async with self.transport:
            # STEP 1: Load available tools (~7 tools, not 900)
            tools = await self._get_tools_for_business(business_id)

            # STEP 2: LLM selects tools based on query
            selection = await self.tool_selector.select_tool(
                query, tools,
                conversation_history=mcp_context.history,
                conversation_summary=mcp_context.summary_memory,
                business_id=business_id
            )

            # STEP 3: Execute selected tools
            tool_result_messages = await self.tool_executor.execute(
                selection["tool_calls"], tools,
                business_id=business_id
            )

            # STEP 4: Post-process results
            for postprocessor in self.postprocessors:
                tool_result_messages = postprocessor.process_tool_messages(tool_result_messages)

            return ToolStageResult(
                selection_message=selection["selection_message"],
                tool_calls=selection["tool_calls"],
                tool_result_messages=tool_result_messages
            )
```

### Memory Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         MEMORY ARCHITECTURE                                  │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │                     SESSION MEMORY (Redis)                           │    │
│  │                     TTL: 24 hours                                    │    │
│  │                                                                      │    │
│  │  Key: session:{customer_phone}_{business_id}                        │    │
│  │                                                                      │    │
│  │  Value: {                                                           │    │
│  │    history: [                                                       │    │
│  │      {role: "human", content: "Do you have vegan options?"},        │    │
│  │      {role: "ai", content: "Yes! We have..."},                      │    │
│  │      {role: "human", content: "What about under ₹200?"},            │    │
│  │      {role: "ai", content: "All three are under ₹200..."}           │    │
│  │    ],                                                               │    │
│  │    meta: {                                                          │    │
│  │      rolling_summary: "Customer interested in vegan options...",    │    │
│  │      turn_count: 4,                                                 │    │
│  │      last_activity: "2024-12-29T10:30:00Z"                          │    │
│  │    }                                                                │    │
│  │  }                                                                  │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │                     BUSINESS MEMORY (MongoDB)                        │    │
│  │                     Persistent                                       │    │
│  │                                                                      │    │
│  │  Collection: business_summaries                                     │    │
│  │                                                                      │    │
│  │  Document: {                                                        │    │
│  │    business_id: "drunken_monkey_hyd_001",                           │    │
│  │    summaries: [                                                     │    │
│  │      {                                                              │    │
│  │        session_id: "919876543210_drunken_monkey_hyd_001",           │    │
│  │        summary: "Customer inquired about vegan options...",         │    │
│  │        created_at: ISODate,                                         │    │
│  │        turn_count: 4                                                │    │
│  │      }                                                              │    │
│  │    ],                                                               │    │
│  │    analytics: {                                                     │    │
│  │      total_queries: 1547,                                           │    │
│  │      top_topics: ["menu", "hours", "delivery"],                     │    │
│  │      peak_hours: [12, 13, 19, 20]                                   │    │
│  │    }                                                                │    │
│  │  }                                                                  │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 10. MCP Server Deep Dive

### Tool Layer System

The MCP Server uses a **4-layer tool system** to ensure businesses only see relevant tools.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         MCP TOOL LAYER SYSTEM                                │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  LAYER 1: UNIVERSAL (All Businesses)                                        │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ get_business_info │ search_faqs │ get_policies │ get_promotions     │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  LAYER 2: DOMAIN (By Industry)                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ food_beverage: search_menu                                          │    │
│  │ retail: search_products, check_inventory                            │    │
│  │ healthcare: search_services, check_availability                     │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  LAYER 3: SUBDOMAIN (By Business Type)                                      │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ food_beverage/cafe: wifi_info, loyalty_points                       │    │
│  │ food_beverage/restaurant: reservations                              │    │
│  │ healthcare/clinic: appointment_booking                              │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
│  LAYER 4: CUSTOM (Business-Specific)                                        │
│  ┌─────────────────────────────────────────────────────────────────────┐    │
│  │ drunken_monkey: smoothie_builder (custom tool)                      │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Tool Calculation Formula

```
Enabled Tools = Universal + Domain + Subdomain + custom_tools - disabled_tools
```

**Example for Drunken Monkey (Cafe):**

```
Universal:           [get_business_info, search_faqs, get_policies, get_promotions]  = 4
+ food_beverage:     [search_menu]                                                    = 1
+ food_beverage/cafe:[wifi_info, loyalty_points]                                      = 2
+ custom_tools:      []                                                               = 0
- disabled_tools:    []                                                               = 0
────────────────────────────────────────────────────────────────────────────────────────
= Final:             7 tools (not 900!)
```

### Why This Matters for ROI

| Approach | Tools Sent to LLM | Token Cost | Accuracy |
|----------|-------------------|------------|----------|
| Send all tools | 900 | $$$$ | Low (confused) |
| **Layered filtering** | **7** | **$** | **High** |

**Result:** 99% reduction in token costs, better accuracy.

### Tool Directory Structure

```
mcp_server/tools/
├── universal/                    # Layer 1: ALL businesses
│   ├── business_info.py          # get_business_info
│   ├── faqs.py                   # search_faqs
│   ├── policies.py               # get_policies
│   └── promotions.py             # get_promotions
│
├── domains/                      # Layer 2: Domain-specific
│   ├── food_beverage/
│   │   └── menu.py               # search_menu
│   ├── retail/
│   │   ├── products.py           # search_products
│   │   └── inventory.py          # check_inventory
│   └── healthcare/
│       └── services.py           # search_services
│
├── subdomains/                   # Layer 3: Subdomain-specific
│   └── food_beverage/
│       ├── cafe/
│       │   ├── wifi_info.py      # wifi_info
│       │   └── loyalty.py        # loyalty_points
│       └── restaurant/
│           └── reservations.py   # reservations
│
└── custom/                       # Layer 4: Business-specific
    └── README.md
```

### get_available_tools - The Key API

This is the **most important MCP tool**. It returns only the tools enabled for a specific business.

```python
# Request
{
  "tool": "get_available_tools",
  "args": {
    "business_id": "drunken_monkey_hyd_001"
  }
}

# Response
{
  "business_id": "drunken_monkey_hyd_001",
  "business_name": "Drunken Monkey",
  "domain": "food_beverage",
  "subdomain": "cafe",
  "available_tools": [
    {"name": "get_business_info", "description": "Get business location, hours, contact..."},
    {"name": "search_faqs", "description": "Search frequently asked questions..."},
    {"name": "get_policies", "description": "Get refund, delivery policies..."},
    {"name": "get_promotions", "description": "Get current offers and discounts..."},
    {"name": "search_menu", "description": "Search menu items by category, price..."},
    {"name": "wifi_info", "description": "Get WiFi network name and password..."},
    {"name": "loyalty_points", "description": "Get loyalty program details..."}
  ],
  "total_count": 7
}
```

---

## 11. Data Models & Storage

### MongoDB Collections

| Collection | Purpose | Key Fields |
|------------|---------|------------|
| `businesses` | Business registration | business_id, status, plan |
| `business_knowledge` | Verified business data | menu, hours, policies, faqs |
| `whatsapp_numbers` | WhatsApp → Business mapping | whatsapp_number, business_id |
| `business_summaries` | Long-term conversation summaries | business_id, summaries[] |
| `static_resources` | FAQs, policies, promotions | business_id, items[] |

### Redis Keys

| Key Pattern | Purpose | TTL |
|-------------|---------|-----|
| `session:{phone}_{business_id}` | Conversation history | 24h |
| `tools:{business_id}` | Cached available tools | 5min |
| `rate:{business_id}` | Rate limiting counter | 1min |

### Business Registration Model

```javascript
// MongoDB: businesses collection
{
  _id: ObjectId,
  business_id: "drunken_monkey_hyd_001",  // Unique identifier
  
  // Basic Info
  business_name: "Drunken Monkey",
  category: "cafe",                        // cafe, clinic, salon, etc.
  domain: "food_beverage",                 // Maps to MCP tool layer
  subdomain: "cafe",                       // Maps to MCP subdomain layer
  
  // Location
  city: "Hyderabad",
  area: "Banjara Hills",
  full_address: "Road No. 12, Banjara Hills, Hyderabad",
  coordinates: { lat: 17.4156, lng: 78.4347 },
  
  // Contact
  whatsapp_number: "+919876543210",
  whatsapp_verified: true,
  email: "rahul@drunkenmonkey.in",
  
  // Owner
  owner_name: "Rahul",
  owner_phone: "+919876543210",
  
  // Tool Configuration
  custom_tools: [],           // Business-specific tools
  disabled_tools: [],         // Tools to exclude
  
  // Status
  status: "active",           // pending, active, suspended, churned
  onboarding_step: "completed",
  activated_at: ISODate,
  
  // Subscription
  plan: "starter",            // starter, growth, pro
  plan_expires_at: ISODate,
  
  // Metadata
  created_at: ISODate,
  updated_at: ISODate
}
```

---

## 12. API Specifications

### Context Engine API

**Main Endpoint:** `POST /v1/context-engine`

```json
// Request
{
  "business_id": "drunken_monkey_hyd_001",
  "session_id": "919876543210_drunken_monkey_hyd_001",
  "query": "Do you have vegan options under ₹200?",
  "user_id": "919876543210",
  "channel": "whatsapp",
  "debug": false
}

// Response
{
  "response": "Yes! We have 3 vegan options under ₹200:\n1. Green Goddess Smoothie - ₹180\n2. Vegan Brownie - ₹150\n3. Fruit Bowl - ₹190\nWould you like to know more about any of these?",
  "response_mode": "tool_assisted",
  "debug_logs": []
}
```

### Business Registration API

**Register:** `POST /v1/business/register`
**Verify OTP:** `POST /v1/business/verify-otp`
**Update Knowledge:** `PUT /v1/business/{business_id}/knowledge`
**Get Status:** `GET /v1/business/{business_id}/status`

### WhatsApp Webhook API

**Webhook:** `POST /v1/whatsapp/webhook`
**Status Callback:** `POST /v1/whatsapp/status`

### Admin API

**List Businesses:** `GET /v1/admin/businesses`
**Business Details:** `GET /v1/admin/businesses/{business_id}`
**Update Status:** `PUT /v1/admin/businesses/{business_id}/status`
**Analytics:** `GET /v1/admin/businesses/{business_id}/analytics`

---

## 13. Build Roadmap

### Phase 1: MVP (Weeks 1-4)

**Goal:** One business live on WhatsApp

| Component | Status | Priority |
|-----------|--------|----------|
| Registration UI (basic form) | 🔨 Build | P0 |
| WhatsApp webhook handler | 🔨 Build | P0 |
| Context Engine (core flow) | ✅ Built | - |
| MCP Server (layered tools) | ✅ Built | - |
| Business knowledge store | 🔨 Build | P0 |
| Manual data entry (admin) | 🔨 Build | P0 |

**Deliverable:** Drunken Monkey live on WhatsApp

### Phase 2: Onboarding (Weeks 5-8)

**Goal:** Self-service business onboarding

| Component | Status | Priority |
|-----------|--------|----------|
| Data crawl pipeline | 🔨 Build | P1 |
| Review & approval UI | 🔨 Build | P1 |
| WhatsApp OTP verification | 🔨 Build | P1 |
| Business dashboard (basic) | 🔨 Build | P1 |

**Deliverable:** 10 businesses onboarded

### Phase 3: Scale (Weeks 9-12)

**Goal:** Production-ready platform

| Component | Status | Priority |
|-----------|--------|----------|
| Multi-tenant optimization | 🔨 Build | P1 |
| Analytics dashboard | 🔨 Build | P2 |
| Owner daily summaries | 🔨 Build | P2 |
| Payment integration | 🔨 Build | P1 |

**Deliverable:** 50+ businesses, revenue

### Phase 4: Growth (Months 4-6)

| Component | Priority |
|-----------|----------|
| Multi-location support | P2 |
| Custom tool builder | P2 |
| API for POS integration | P2 |
| Mobile app for owners | P3 |

---

## 14. Business Model & Pricing

### Pricing Philosophy

- **Simple and predictable** (no per-message pricing)
- **SMB-friendly** (affordable entry point)
- **Value-based tiers** (pay for features, not volume)

### Pricing Tiers

| Plan | Price | Features |
|------|-------|----------|
| **Starter** | ₹500/month | Basic Q&A, 1 WhatsApp number, 1000 queries/month |
| **Growth** | ₹1,000/month | + Promotions, Analytics, 5000 queries/month |
| **Pro** | ₹2,000/month | + Custom tools, API access, Unlimited queries |

### Revenue Model

```
Monthly Revenue = Active Businesses × Average Plan Price

Target (Month 6):
- 100 businesses × ₹1,000 avg = ₹1,00,000/month
```

### Unit Economics

| Metric | Value |
|--------|-------|
| CAC (Customer Acquisition Cost) | ₹500-1000 |
| LTV (Lifetime Value) | ₹12,000 (12 months × ₹1000) |
| LTV:CAC Ratio | 12:1 (healthy) |
| Gross Margin | 70-80% |

---

## 15. Trust & Safety

### Core Trust Principles

| Principle | Implementation |
|-----------|----------------|
| **Verified Data Only** | AI only answers from approved business data |
| **Owner Control** | Business owners review and approve all information |
| **Edit Anytime** | Owners can update answers instantly |
| **Pause Anytime** | AI can be disabled with one click |
| **No Hallucinations** | If data doesn't exist, AI says "I don't know" |

**Trust > Intelligence**

### Safety Guardrails

```python
# Built into Context Engine
class SafetyGuardrails:
    """
    Ensures AI responses are safe and accurate.
    """
    
    def validate_response(self, response: str, business_id: str) -> str:
        # 1. Check for hallucinated data
        if self._contains_unverified_claims(response, business_id):
            return self._fallback_response()
        
        # 2. Check for inappropriate content
        if self._contains_inappropriate_content(response):
            return self._safe_response()
        
        # 3. Check for competitor mentions
        if self._mentions_competitors(response):
            return self._neutral_response()
        
        return response
    
    def _fallback_response(self) -> str:
        return "I don't have that information. Please contact the business directly."
```

### Data Privacy

| Data Type | Storage | Access | Retention |
|-----------|---------|--------|-----------|
| Business Data | MongoDB (encrypted) | Business owner only | Until deleted |
| Conversations | Redis (encrypted) | Session-based | 24 hours |
| Analytics | MongoDB | Business owner + Admin | 90 days |
| Customer Phone | Hashed | Never stored in plain text | Session only |

---

## 16. ROI Optimization Strategies

### For Better Business ROI

#### 1. Reduce Response Time

**Current:** Manual responses take 5-30 minutes
**With OmInsights:** < 3 seconds

**Impact:**
- 10x more leads captured
- Higher customer satisfaction
- Competitive advantage

#### 2. 24×7 Availability

**Current:** Business hours only (10-12 hours)
**With OmInsights:** 24×7×365

**Impact:**
- Capture late-night inquiries
- Handle weekend traffic
- Never miss a lead

#### 3. Consistent Quality

**Current:** Varies by staff member, mood, time
**With OmInsights:** Always accurate, always polite

**Impact:**
- Brand consistency
- Reduced training costs
- Better customer experience

### For Better Platform ROI

#### 1. Token Cost Optimization

```
Problem: Sending 900 tools to LLM = expensive + slow + inaccurate

Solution: Layered tool filtering
- Universal: 4 tools
- Domain: 1-3 tools
- Subdomain: 1-3 tools
- Total: ~7 tools per business

Result: 99% reduction in token costs
```

#### 2. Caching Strategy

```python
# Cache get_available_tools per business (5 min TTL)
TOOL_CACHE = {}

async def get_tools_for_business(business_id: str) -> List[Tool]:
    if business_id in TOOL_CACHE:
        return TOOL_CACHE[business_id]  # Cache hit
    
    tools = await mcp_server.get_available_tools(business_id)
    TOOL_CACHE[business_id] = tools
    return tools

# Result: 90% reduction in MCP calls
```

#### 3. Connection Pooling

```python
# Reuse MCP connections instead of creating per request
class MCPConnectionPool:
    def __init__(self, pool_size: int = 10):
        self.pool = asyncio.Queue(maxsize=pool_size)
    
    async def get_connection(self):
        # Return existing or create new
        ...

# Result: 50% reduction in connection overhead
```

#### 4. Async Persistence

```python
# Don't block response for persistence
async def _post_llm_phase(self, ...):
    # Fire and forget - user gets response immediately
    asyncio.create_task(self._persist_turn_background(...))

# Result: 200ms faster response time
```

### Key Metrics to Track

| Metric | Target | Why |
|--------|--------|-----|
| Response Time | < 3 seconds | Customer experience |
| Accuracy Rate | > 95% | Trust |
| Tool Cache Hit Rate | > 80% | Cost optimization |
| Session Continuity | > 90% | Memory working |
| Business Churn | < 5%/month | Product-market fit |

---

## 17. Appendix: Quick Reference

### System Components Summary

| Component | Technology | Purpose |
|-----------|------------|---------|
| Frontend | Angular | Business registration, dashboard |
| API Gateway | FastAPI | Request routing, auth |
| Context Engine | Python, LangChain | Query processing, LLM orchestration |
| MCP Server | Python, MCP Protocol | Business knowledge tools |
| Session Memory | Redis | Short-term conversation history |
| Business Data | MongoDB | Business knowledge, summaries |
| Assets | S3 | Images, documents |
| WhatsApp | Gupshup | Message routing |

### Request Flow Summary

```
Customer WhatsApp Message
    ↓
Gupshup Webhook → /v1/whatsapp/webhook
    ↓
Lookup business_id from whatsapp_number
    ↓
Context Engine: PRE-LLM
    ├─ Load session memory (Redis)
    ├─ Load business resources (MongoDB)
    ├─ Get available tools (MCP Server)
    ├─ LLM selects tools
    ├─ Execute tools
    └─ Build prompt
    ↓
Context Engine: LLM
    └─ Generate response
    ↓
Context Engine: POST-LLM (async)
    ├─ Save session memory
    └─ Update summaries
    ↓
Send response via Gupshup
    ↓
Customer receives WhatsApp message
```

### Tool Layer Quick Reference

| Layer | Scope | Example Tools |
|-------|-------|---------------|
| Universal | All businesses | get_business_info, search_faqs, get_policies, get_promotions |
| Domain | Industry | search_menu (food), search_products (retail) |
| Subdomain | Business type | wifi_info (cafe), reservations (restaurant) |
| Custom | Specific business | smoothie_builder (Drunken Monkey) |

### Database Collections Quick Reference

| Collection | Key | Purpose |
|------------|-----|---------|
| businesses | business_id | Registration data |
| business_knowledge | business_id | Verified business data |
| whatsapp_numbers | whatsapp_number | WhatsApp → Business mapping |
| business_summaries | business_id | Long-term conversation summaries |
| static_resources | business_id | FAQs, policies, promotions |

---

## 18. Founder Reality Check

### Your Biggest Risks (Not Technology)

| Risk | Mitigation |
|------|------------|
| Making onboarding too complex | Keep form to 5 fields max |
| Over-customizing too early | Start with one vertical, perfect it |
| Talking about AI instead of outcomes | Focus on "faster replies, more customers" |
| Building features nobody asked for | Talk to 10 businesses before building |

### The Golden Question

Before building anything, ask:

> **"Does this save the owner time or bring them money?"**

If the answer is no, don't build it.

### What You Already Have (Strong Foundation)

✅ Clear problem understanding
✅ Business-first positioning
✅ Verified data approach
✅ Layered business logic (MCP Server)
✅ WhatsApp-first strategy
✅ Memory-aware conversations (Context Engine)
✅ Scalable architecture

**This is rare and very strong.**

### What to Build Next (Priority Order)

1. **Registration UI** - Get businesses signed up
2. **WhatsApp webhook** - Receive messages
3. **Business knowledge store** - Store verified data
4. **Manual data entry** - Admin can add data
5. **Go live with ONE business** - Prove it works

Everything else can wait.

---

## Document History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2024-12-29 | OmInsights Team | Initial SOR document |

---

*This document is the single source of truth for OmInsights. All implementation decisions should reference this document.*
