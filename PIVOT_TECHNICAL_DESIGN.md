# Business Service - Pivot Reference

> **Purpose:** Decision document for pivot alignment  
> **Not:** Code specification (that lives in code)

---

## Why This Repo Exists

**Business Service is the data backbone of OmInsights.**

It handles everything about the user that isn't AI/query related:

- Who they are (identity, profile)
- What they can do (subscription tier, tool access)
- What they have (documents metadata)
- What they want (tool requests)

**One sentence:** "If it's about the user's account, it's Business Service. If it's about answering their question, it's
Context Engine."

---

## Position in the Startup

```
┌─────────────────────────────────────────────────────────────────┐
│                     OmInsights Architecture                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│                        Admin Portal (UI)                         │
│                              │                                   │
│              ┌───────────────┼───────────────┐                  │
│              │               │               │                  │
│              ▼               ▼               ▼                  │
│     ┌─────────────┐   ┌───────────┐   ┌─────────────┐          │
│     │  BUSINESS   │   │   FILE    │   │   CONTEXT   │          │
│     │  SERVICE    │   │  SERVICE  │   │   ENGINE    │          │
│     │             │   │   (TBD)   │   │             │          │
│     │ "Who/What"  │   │ "Upload"  │   │  "Answer"   │          │
│     └─────────────┘   └───────────┘   └──────┬──────┘          │
│                                              │                  │
│                                              ▼                  │
│                                       ┌───────────┐            │
│                                       │    MCP    │            │
│                                       │  SERVER   │            │
│                                       │  "Tools"  │            │
│                                       └───────────┘            │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Key Decisions Made

### Decision 1: No Context Engine Dependency

**What:** Business Service does NOT call Context Engine. Ever.

**Why:**

- Lambda deployment - each service must be independent
- Clear ownership - data vs intelligence
- Simpler debugging - query fails? Context Engine. Auth fails? Business Service.
- Cost efficient - no chained Lambda invocations

**Trade-off accepted:** UI makes two separate calls (Business Service for data, Context Engine for queries) instead of
one unified call.

### Decision 2: No File Processing

**What:** Business Service only stores document metadata. Upload, parsing, chunking, embedding = separate File Service (
TBD).

**Why:**

- File processing is heavy, async, different scaling needs
- Business Service should be fast (Lambda cold start matters)
- Separation allows different tech choices for file processing

**Trade-off accepted:** Need to build/design File Service separately.

### Decision 3: Read-Only Query Access

**What:** Business Service can READ queries collection but doesn't WRITE to it. Context Engine writes query results
directly.

**Why:**

- Context Engine already has MongoDB access (for semantic cache)
- Avoids extra hop: Context Engine → Business Service → MongoDB
- Keeps query processing self-contained

**Trade-off accepted:** Two services write to same database (need clear collection ownership).

### Decision 4: Tool Config, Not Tool Execution

**What:** Business Service tells UI which tools are available. It does NOT execute tools.

**Why:**

- Tool execution = AI/MCP territory
- Business Service just manages the "menu" (what's available based on tier)
- Keeps Business Service simple and fast

---

## What Business Service Owns

| Collection        | Owns (Write)            | Reads      |
|-------------------|-------------------------|------------|
| `users`           | ✅ Profile, subscription | ✅          |
| `tools`           | ✅ Admin seed data       | ✅          |
| `tool_requests`   | ✅ User submissions      | ✅          |
| `documents`       | ❌ (File Service)        | ✅ Metadata |
| `document_chunks` | ❌ (File Service)        | ❌          |
| `queries`         | ❌ (Context Engine)      | ✅ History  |

---

## API Responsibilities

| Endpoint Group       | Purpose                             |
|----------------------|-------------------------------------|
| `/v1/auth/*`         | Login, register, JWT tokens         |
| `/v1/professional/*` | Onboarding, profile management      |
| `/v1/documents/*`    | List, get, delete document metadata |
| `/v1/tools/*`        | Available tools, tool requests      |
| `/v1/subscription/*` | Tier management, upgrade            |
| `/v1/queries/*`      | Query history (read-only)           |

**NOT here:**

- File upload → File Service
- Query submission → Context Engine directly
- Tool execution → MCP Server via Context Engine

---

## Constraints We Accepted

1. **Lambda-first:** Must be stateless, fast cold start, no long-running processes
2. **No service-to-service calls:** Business Service doesn't call other services
3. **MongoDB only:** Single database, shared across services with clear ownership
4. **India-first:** Razorpay for payments, INR pricing

---

## Future Considerations

| Topic             | Current State           | Future                     |
|-------------------|-------------------------|----------------------------|
| IAM/Multi-user    | Single user per account | Add team/employee access   |
| Audit logs        | Not implemented         | Add for compliance         |
| Data export       | Not implemented         | GDPR/user data portability |
| API rate limiting | Basic                   | Per-tier limits            |

---

## Code-to-README Mapping

| This Document Says   | Code Location                              |
|----------------------|--------------------------------------------|
| Auth handling        | `services/auth_service.py`, `api/v1/auth/` |
| Professional profile | `services/professional_service.py`         |
| Document metadata    | `services/document_metadata_service.py`    |
| Tool configuration   | `services/tool_config_service.py`          |
| Subscriptions        | `services/subscription_service.py`         |
| User model           | `models/user.py`                           |

---

## Summary

**Business Service = User's account data**

- Fast, simple, Lambda-ready
- No AI, no file processing, no query execution
- Source of truth for: users, subscriptions, tool config, tool requests
- Reads from: documents (metadata), queries (history)