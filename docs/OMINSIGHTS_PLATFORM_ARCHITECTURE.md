# OmInsights Platform Architecture

> **Version:** 1.0  
> **Last Updated:** December 29, 2025  
> **Status:** Design Phase

## Executive Summary

OmInsights is a multi-tenant AI platform that modernizes SMB websites in India with intelligent chatbots. The platform enables coffee shops, restaurants, retail stores, and service businesses to deploy AI-powered customer assistants across multiple channels (WhatsApp, Web, etc.).

---

## Platform Overview

### Vision
Convert any SMB's static website into an intelligent, conversational experience without requiring technical expertise from business owners.

### Current State
- **Context Engine**: ✅ Exists (LLM orchestration)
- **MCP Server**: ✅ Exists (tool execution, multi-tenant)
- **Business Registry**: ⚠️ MongoDB collection (needs proper service)
- **Onboarding**: ❌ None
- **Channel Integration**: ❌ None
- **Admin UI**: ❌ None

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                         CHANNELS                                 │
│  WhatsApp │ Web Widget │ Instagram │ Voice (future)             │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    CHANNEL-GATEWAY                               │
│  • Receives messages from all channels                          │
│  • Maps channel_id → business_id                                │
│  • Normalizes message format                                    │
│  • Routes to Context Engine                                     │
│  • Handles delivery/failures                                    │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    CONTEXT-ENGINE                                │
│  • Session memory                                               │
│  • Tool selection                                               │
│  • LLM orchestration                                            │
│  • Response generation                                          │
└─────────────────────────┬───────────────────────────────────────┘
                          │
          ┌───────────────┴───────────────┐
          ▼                               ▼
┌─────────────────────┐   ┌─────────────────────────────────────┐
│     MCP-SERVER      │   │         BUSINESS-SERVICE            │
│  • Tool execution   │   │  • Business registration            │
│  • Data fetching    │   │  • Profile management               │
│  • Multi-tenant     │   │  • Verification (OTP)               │
│                     │   │  • Tool configuration               │
│  Reads from ────────┼───│  • Status lifecycle                 │
│  Business Service   │   │  • Source of Record                 │
└─────────────────────┘   └─────────────────────────────────────┘
                                          │
                                          ▼
                          ┌─────────────────────────────────────┐
                          │          ADMIN-PORTAL               │
                          │  • Business owner: register, edit   │
                          │  • Admin: manage, support, approve  │
                          └─────────────────────────────────────┘
```

---

## Repository Structure

```
ominsights/
├── context-engine/              ✅ EXISTS - LLM orchestration
├── mcp-server/                  ✅ EXISTS - Tool execution
│
├── business-service/            🆕 MUST BUILD (onboarding + SOR)
├── channel-gateway/             🆕 MUST BUILD (multi-channel)
└── admin-portal/                🆕 MUST BUILD (unified frontend)
```

---

## Service Specifications

### 1. MCP Server (✅ EXISTS)

**Purpose:** Execute tools for AI assistants in a multi-tenant environment.

**Current Capabilities:**
- Native MCP SDK integration (FastMCP)
- Layered tool architecture (Universal → Domain → Subdomain → Custom)
- Multi-tenant access control
- Pluggable data adapters (MongoDB, API, File)

**Tool Layers:**
```
tools/
├── universal/           # Layer 1: All businesses
│   ├── business_info    # Location, hours, contact
│   ├── search_faqs      # FAQ search
│   ├── get_policies     # Business policies
│   └── get_promotions   # Current offers
│
├── domains/             # Layer 2: Domain-specific
│   └── food_beverage/
│       └── search_menu  # Menu search with filters
│
├── subdomains/          # Layer 3: Subdomain-specific
│   └── food_beverage/
│       ├── cafe/
│       │   ├── wifi_info
│       │   └── loyalty_points
│       └── restaurant/
│           └── reservations
│
└── custom/              # Layer 4: Business-specific
```

**Key Files:**
- `mcp_server/app.py` - Entry point
- `mcp_server/tools/base.py` - BaseTool class
- `mcp_server/adapters/` - Data access layer
- `mcp_server/registry/` - Business & tool configuration

---

### 2. Business Service (🆕 MUST BUILD)

**Purpose:** Single source of truth for all business data and lifecycle management.

**Why Consolidated (Onboarding + SOR):**
- Same database (business data)
- Same domain experts
- Onboarding IS creating SOR records
- Splitting creates unnecessary API calls

**Responsibilities:**
- Business registration and onboarding
- Profile management (CRUD)
- WhatsApp number verification (OTP)
- Tool enable/disable per business
- Status lifecycle (Draft → Verified → Live)
- Data versioning and approval


**Proposed Structure:**
```
business-service/
├── api/
│   ├── onboarding/          # Registration, OTP, verification
│   │   ├── register.py      # POST /businesses/register
│   │   ├── verify_otp.py    # POST /businesses/verify-otp
│   │   └── complete.py      # POST /businesses/complete-setup
│   │
│   ├── profile/             # CRUD business data
│   │   ├── get.py           # GET /businesses/{id}
│   │   ├── update.py        # PUT /businesses/{id}
│   │   └── delete.py        # DELETE /businesses/{id}
│   │
│   ├── tools/               # Tool configuration
│   │   ├── list.py          # GET /businesses/{id}/tools
│   │   ├── enable.py        # POST /businesses/{id}/tools/enable
│   │   └── disable.py       # POST /businesses/{id}/tools/disable
│   │
│   └── status/              # Lifecycle management
│       ├── get.py           # GET /businesses/{id}/status
│       └── transition.py    # POST /businesses/{id}/status
│
├── models/
│   ├── business.py          # Business entity
│   ├── verification.py      # OTP, verification status
│   ├── subscription.py      # Plan, limits, billing
│   └── audit.py             # Change history
│
├── services/
│   ├── registration.py      # Registration logic
│   ├── verification.py      # OTP generation/validation
│   ├── tool_manager.py      # Tool enablement logic
│   └── status_machine.py    # State transitions
│
└── events/
    └── business_events.py   # BusinessCreated, BusinessVerified, etc.
```

**Business Status Lifecycle:**
```
┌─────────┐    ┌──────────┐    ┌────────┐    ┌──────┐
│  DRAFT  │───▶│ PENDING  │───▶│VERIFIED│───▶│ LIVE │
└─────────┘    └──────────┘    └────────┘    └──────┘
     │              │               │            │
     │              │               │            │
     ▼              ▼               ▼            ▼
┌─────────────────────────────────────────────────────┐
│                    SUSPENDED                         │
└─────────────────────────────────────────────────────┘
```

**Key APIs:**
| Endpoint | Method | Description |
|----------|--------|-------------|
| `/businesses/register` | POST | Start registration |
| `/businesses/verify-otp` | POST | Verify WhatsApp OTP |
| `/businesses/{id}` | GET | Get business profile |
| `/businesses/{id}` | PUT | Update business profile |
| `/businesses/{id}/tools` | GET | List enabled tools |
| `/businesses/{id}/status` | POST | Change status |

---

### 3. Channel Gateway (🆕 MUST BUILD)

**Purpose:** Unified message routing for all communication channels.

**Why Not Just "WhatsApp Gateway":**
- Avoid provider lock-in
- Future channels: Web widget, Instagram DM, Voice
- Single routing logic
- Consistent message format

**Responsibilities:**
- Receive messages from all channels
- Map channel_id → business_id
- Normalize message format
- Route to Context Engine
- Handle delivery status and failures
- Rate limiting per channel

**Proposed Structure:**
```
channel-gateway/
├── adapters/
│   ├── base.py              # Abstract channel adapter
│   ├── whatsapp/
│   │   ├── gupshup.py       # Gupshup integration
│   │   ├── webhook.py       # Incoming webhook handler
│   │   └── sender.py        # Outbound message sender
│   │
│   ├── web/
│   │   ├── websocket.py     # WebSocket for widget
│   │   └── rest.py          # REST fallback
│   │
│   └── instagram/           # Future
│       └── dm.py
│
├── router/
│   ├── message_router.py    # Route to Context Engine
│   ├── business_mapper.py   # channel_id → business_id
│   └── session_manager.py   # Conversation sessions
│
├── delivery/
│   ├── outbound.py          # Send responses back
│   ├── retry.py             # Retry failed deliveries
│   └── status.py            # Delivery status tracking
│
├── models/
│   ├── message.py           # Normalized message format
│   ├── channel.py           # Channel configuration
│   └── delivery.py          # Delivery status
│
└── middleware/
    ├── rate_limiter.py      # Per-channel rate limits
    └── validator.py         # Message validation
```

**Normalized Message Format:**
```python
@dataclass
class NormalizedMessage:
    message_id: str
    channel: str              # "whatsapp", "web", "instagram"
    channel_message_id: str   # Original message ID
    business_id: str
    sender_id: str            # Phone number, user ID, etc.
    content: str
    content_type: str         # "text", "image", "audio"
    timestamp: datetime
    metadata: Dict[str, Any]  # Channel-specific data
```

**WhatsApp (Gupshup) Integration:**
```python
# Webhook endpoint
POST /webhooks/whatsapp/gupshup

# Outbound
POST https://api.gupshup.io/sm/api/v1/msg
```

---

### 4. Admin Portal (🆕 MUST BUILD)

**Purpose:** Unified web interface for business owners and platform admins.

**Why Single Frontend:**
- Same tech stack
- Shared components
- Faster to build
- Business owners rarely need a "portal" - they need WhatsApp + simple web form

**Role-Based Views:**

| Role | Capabilities |
|------|-------------|
| **Business Owner** | Register, edit profile, view status, pause assistant |
| **Admin** | Manage all businesses, approve, support, configure tools |
| **Super Admin** | System config, user management, analytics |

**Proposed Structure:**
```
admin-portal/
├── src/
│   ├── pages/
│   │   ├── business/            # Business owner view
│   │   │   ├── register/        # Registration flow
│   │   │   ├── profile/         # Edit business info
│   │   │   ├── status/          # View status
│   │   │   └── settings/        # Pause/resume assistant
│   │   │
│   │   └── admin/               # Admin view
│   │       ├── businesses/      # List all businesses
│   │       ├── support/         # Support tickets
│   │       ├── tools/           # Tool management
│   │       └── analytics/       # Platform metrics
│   │
│   ├── components/
│   │   ├── forms/               # Shared form components
│   │   ├── tables/              # Data tables
│   │   └── layout/              # Navigation, sidebar
│   │
│   └── services/
│       ├── api.ts               # API client
│       └── auth.ts              # Authentication
│
└── public/
```

**Key Screens:**

1. **Registration Flow** (Business Owner)
   - Landing page
   - Business details form
   - WhatsApp verification
   - Data review & approve
   - Go live

2. **Business Dashboard** (Business Owner)
   - Status indicator
   - Quick edit
   - Pause/resume toggle
   - Basic analytics

3. **Admin Dashboard** (Admin)
   - Business list with filters
   - Approval queue
   - Support tickets
   - System health

---

## Data Flow

### Message Flow (WhatsApp → Response)

```
1. Customer sends WhatsApp message
   │
   ▼
2. Gupshup webhook → Channel Gateway
   │
   ▼
3. Channel Gateway normalizes message
   │  - Maps phone → business_id
   │  - Creates NormalizedMessage
   │
   ▼
4. Channel Gateway → Context Engine
   │
   ▼
5. Context Engine orchestrates
   │  - Loads session memory
   │  - Selects tools via MCP
   │  - Generates response
   │
   ▼
6. Context Engine → MCP Server (tool calls)
   │  - MCP Server checks access control
   │  - Executes tool
   │  - Returns data
   │
   ▼
7. Context Engine → Channel Gateway (response)
   │
   ▼
8. Channel Gateway → Gupshup → Customer
```

### Business Onboarding Flow

```
1. Business owner visits admin-portal
   │
   ▼
2. Fills registration form
   │  - Business name, domain, location
   │  - WhatsApp number
   │
   ▼
3. Admin Portal → Business Service
   │  - Creates business (status: DRAFT)
   │  - Sends OTP to WhatsApp
   │
   ▼
4. Business owner enters OTP
   │
   ▼
5. Business Service verifies OTP
   │  - Updates status: PENDING
   │
   ▼
6. Business owner uploads data
   │  - Menu, FAQs, policies
   │
   ▼
7. Admin reviews and approves
   │  - Updates status: VERIFIED
   │
   ▼
8. Business goes LIVE
   │  - MCP Server can now serve tools
   │  - Channel Gateway routes messages
```

---

## Priority & Roadmap

### Phase 1: Foundation (P0)

| Component | Priority | Reason |
|-----------|----------|--------|
| **business-service** | P0 | Can't onboard without it. Current business_registry is a hack. |
| **channel-gateway** | P0 | Can't receive WhatsApp messages without it. |

### Phase 2: User Interface (P1)

| Component | Priority | Reason |
|-----------|----------|--------|
| **admin-portal** | P1 | Can use Postman/scripts initially, but need UI soon. |

### Phase 3: Expansion (P2)

| Component | Priority | Reason |
|-----------|----------|--------|
| **Web widget** | P2 | After WhatsApp works, add web channel. |
| **Analytics** | P2 | Business insights and platform metrics. |

---

## Technical Decisions

### Why Native MCP SDK (Not FastAPI Wrapper)
- Direct protocol support
- Better tool registration
- Cleaner codebase
- Future-proof

### Why Layered Tool Architecture
- Scales to 100+ tools
- Domain-specific enablement
- Business-specific customization
- No code changes for new businesses

### Why Consolidated Business Service
- Single source of truth
- Simpler architecture
- Fewer API calls
- Easier to maintain

### Why Multi-Channel Gateway
- Provider flexibility
- Future expansion
- Consistent routing
- Single integration point

---

## Current Test Business

**Drunken Monkey (Hyderabad)**
- Business ID: `drunken_monkey_hyd_001`
- Domain: `food_beverage`
- Subdomain: `cafe`
- Data: Menu, FAQs, Policies, Promotions in MongoDB

**MongoDB Connection:**
```
URI: mongodb+srv://ominsights1:***@ominsightscluster1.x9cy7ib.mongodb.net/
Database: summarization
```

**MCP Endpoint:**
```
http://localhost:8000/sse
```

---

## Next Steps

1. **Design business-service API schema** - Define all endpoints and models
2. **Set up channel-gateway skeleton** - Gupshup webhook integration
3. **Create admin-portal wireframes** - Registration flow first
4. **Integrate services** - Connect all components

---

## Appendix

### A. Domain Registry

| Domain | Subdomains | Example Tools |
|--------|------------|---------------|
| food_beverage | cafe, restaurant, bar, cloud_kitchen | search_menu, reservations, wifi_info |
| retail | fashion, electronics, grocery | search_products, size_guide, inventory |
| healthcare | clinic, pharmacy, hospital | doctor_availability, appointments |
| services | salon, gym, professional | book_service, membership |

### B. Tool Access Control

Tools are enabled based on:
1. **Universal** - All businesses get these
2. **Domain** - Based on business domain
3. **Subdomain** - Based on business subdomain
4. **Custom** - Business-specific additions/exclusions

### C. Environment Variables

```bash
# MCP Server
MCP_TRANSPORT=sse
MCP_PORT=8000

# MongoDB
MONGODB_URI=mongodb+srv://...
MONGODB_DATABASE=summarization

# Business Service (future)
BUSINESS_SERVICE_URL=http://localhost:8001

# Channel Gateway (future)
GUPSHUP_API_KEY=xxx
GUPSHUP_APP_NAME=xxx
```

---

*Document maintained by OmInsights Engineering Team*


# OmInsights Test Credentials

> **Environment:** Development / Testing  
> **Last Updated:** December 30, 2025

---

## Admin Users

| Role | Email | Password | Access |
|------|-------|----------|--------|
| Super Admin | `admin@demo.ominsights.in` | `Demo@Admin123` | Full platform access |
| Admin | `support@demo.ominsights.in` | `Demo@Admin123` | Admin dashboard, business management |

---

## Business Owner Users

| Email | Password |
|-------|----------|
| `owner@demo.ominsights.in` | `Demo@Owner123` |
| `owner2@demo.ominsights.in` | `Demo@Owner123` |
| `owner3@demo.ominsights.in` | `Demo@Owner123` |
| `owner4@demo.ominsights.in` | `Demo@Owner123` |

---

## Usage

### Login to Admin Portal
```
URL: http://localhost:4200/login
```

### API Authentication
```bash
# Login as admin
curl -X POST "http://localhost:8005/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"email": "admin@demo.ominsights.in", "password": "Demo@Admin123"}'

# Login as business owner
curl -X POST "http://localhost:8005/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"email": "owner@demo.ominsights.in", "password": "Demo@Owner123"}'
```

---

## Notes

- These credentials are for **development/testing only**
- Do NOT use these in production
- All users are pre-seeded in MongoDB via `seed_test_data.py` script
