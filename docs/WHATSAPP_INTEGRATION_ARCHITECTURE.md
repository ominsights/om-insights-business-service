# WhatsApp Integration Architecture

## Overview

OmInsights provides AI-powered customer support for businesses via WhatsApp. This document explains how the WhatsApp integration works, the technical flow, and the onboarding process for businesses.

---

## MVP Limitation

> ⚠️ **For MVP, OmInsights only supports businesses with WhatsApp Business App numbers.**
> 
> Personal WhatsApp numbers are NOT supported. Business owners must:
> 1. Have a dedicated phone number for their business
> 2. Have WhatsApp Business App installed (green icon, not regular WhatsApp)
> 3. Have their business profile set up in the app
>
> This ensures smoother onboarding and compliance with Meta's policies.

---

## Two WhatsApp Use Cases in OmInsights

| Use Case | Purpose | Number Used | Direction |
|----------|---------|-------------|-----------|
| **OTP Verification** | Verify business owner during registration | OmInsights platform number | One-way (OmInsights → Business Owner) |
| **AI Assistant** | Handle customer queries for businesses | Business's own WhatsApp number | Two-way (Customer ↔ Business via OmInsights) |

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           OMINSIGHTS PLATFORM                                │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────┐     ┌──────────────┐     ┌──────────────┐                │
│  │   Business   │     │   Webhook    │     │     AI       │                │
│  │   Service    │     │   Handler    │     │   Service    │                │
│  │              │     │              │     │              │                │
│  │ - Register   │     │ - Receive    │     │ - Generate   │                │
│  │ - Verify OTP │     │ - Route      │     │   Response   │                │
│  │ - Manage     │     │ - Respond    │     │ - Context    │                │
│  └──────────────┘     └──────────────┘     └──────────────┘                │
│         │                    ▲                    │                         │
│         │                    │                    │                         │
│         ▼                    │                    ▼                         │
│  ┌─────────────────────────────────────────────────────────┐               │
│  │                      MongoDB                             │               │
│  │  ┌─────────────┐  ┌───────────────┐  ┌───────────────┐  │               │
│  │  │ businesses  │  │ phone_mapping │  │conversations  │  │               │
│  │  └─────────────┘  └───────────────┘  └───────────────┘  │               │
│  └─────────────────────────────────────────────────────────┘               │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    │ HTTPS
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           GUPSHUP (BSP)                                      │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐             │
│  │  App: ominsight │  │ App: drunken_   │  │ App: pizza_     │             │
│  │  (Platform OTP) │  │     monkey      │  │     palace      │             │
│  │                 │  │                 │  │                 │             │
│  │  Number:        │  │  Number:        │  │  Number:        │             │
│  │  +91-XXXXXXXXXX │  │  +91-9876543210 │  │  +91-9123456789 │             │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘             │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    │ WhatsApp Business API
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                        META (WhatsApp Servers)                               │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           END USERS                                          │
│                                                                              │
│  ┌─────────────────┐              ┌─────────────────┐                       │
│  │ Business Owner  │              │    Customer     │                       │
│  │ (Receives OTP)  │              │ (Chats with AI) │                       │
│  └─────────────────┘              └─────────────────┘                       │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Flow 1: OTP Verification (Business Registration)

This is a simple one-way flow using OmInsights' platform number.

```
┌─────────────┐      ┌─────────────┐      ┌─────────────┐      ┌─────────────┐
│  Business   │      │  OmInsights │      │   Gupshup   │      │  Business   │
│   Owner     │      │   Backend   │      │     API     │      │   Owner's   │
│  (Browser)  │      │             │      │             │      │  WhatsApp   │
└──────┬──────┘      └──────┬──────┘      └──────┬──────┘      └──────┬──────┘
       │                    │                    │                    │
       │  1. Register       │                    │                    │
       │  business with     │                    │                    │
       │  phone number      │                    │                    │
       │───────────────────>│                    │                    │
       │                    │                    │                    │
       │                    │  2. Generate OTP   │                    │
       │                    │  Store in DB       │                    │
       │                    │                    │                    │
       │                    │  3. Send OTP via   │                    │
       │                    │  Gupshup API       │                    │
       │                    │───────────────────>│                    │
       │                    │                    │                    │
       │                    │                    │  4. WhatsApp       │
       │                    │                    │  message with OTP  │
       │                    │                    │───────────────────>│
       │                    │                    │                    │
       │  5. Enter OTP      │                    │                    │
       │───────────────────>│                    │                    │
       │                    │                    │                    │
       │                    │  6. Verify OTP     │                    │
       │                    │  Mark verified     │                    │
       │                    │                    │                    │
       │  7. Success!       │                    │                    │
       │<───────────────────│                    │                    │
       │                    │                    │                    │
```

**Configuration Required:**
- OmInsights Gupshup App: `om insight`
- OmInsights Platform Number: Registered with Gupshup
- API Key: Stored in `.env`

---

## Flow 2: AI Assistant (Customer Queries)

This is the two-way flow where customers message a business and AI responds.

```
┌─────────────┐      ┌─────────────┐      ┌─────────────┐      ┌─────────────┐
│  Customer   │      │    Meta     │      │   Gupshup   │      │  OmInsights │
│  WhatsApp   │      │  (WhatsApp) │      │   Servers   │      │   Backend   │
└──────┬──────┘      └──────┬──────┘      └──────┬──────┘      └──────┬──────┘
       │                    │                    │                    │
       │  1. "Hi, what's    │                    │                    │
       │  your menu?"       │                    │                    │
       │  TO: +91-9876543210│                    │                    │
       │  (Drunken Monkey)  │                    │                    │
       │───────────────────>│                    │                    │
       │                    │                    │                    │
       │                    │  2. Route to BSP   │                    │
       │                    │  (Number registered│                    │
       │                    │   with Gupshup)    │                    │
       │                    │───────────────────>│                    │
       │                    │                    │                    │
       │                    │                    │  3. Webhook POST   │
       │                    │                    │  to OmInsights     │
       │                    │                    │───────────────────>│
       │                    │                    │                    │
       │                    │                    │                    │  4. Lookup business
       │                    │                    │                    │  by phone number
       │                    │                    │                    │
       │                    │                    │                    │  5. Load business
       │                    │                    │                    │  context (menu, etc)
       │                    │                    │                    │
       │                    │                    │                    │  6. AI generates
       │                    │                    │                    │  response
       │                    │                    │                    │
       │                    │                    │  7. Send response  │
       │                    │                    │  via Gupshup API   │
       │                    │                    │<───────────────────│
       │                    │                    │                    │
       │                    │  8. Deliver to     │                    │
       │                    │  customer          │                    │
       │                    │<───────────────────│                    │
       │                    │                    │                    │
       │  9. "Here's our    │                    │                    │
       │  menu: Coffee..."  │                    │                    │
       │<───────────────────│                    │                    │
       │                    │                    │                    │
```

---

## Owner Dashboard: Conversation Management

Business owners can view all customer conversations and take over from AI when needed.

### Dashboard Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  OmInsights Dashboard - Drunken Monkey                                       │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  CONVERSATIONS                          │  CHAT: John (+91-8765432109)       │
│  ─────────────────                      │  ────────────────────────────────  │
│                                         │                                    │
│  🟢 John (+91-876...)      2 min ago   │  John: Hi, do you have vegan       │
│     "Do you have vegan options?"        │        options?                    │
│     [AI Handling]                       │                                    │
│                                         │  🤖 AI: Yes! We have several       │
│  🟡 Sarah (+91-987...)     15 min ago  │        vegan options including...  │
│     "I want to complain about..."       │                                    │
│     [Owner Takeover]                    │  John: What about gluten-free?     │
│                                         │                                    │
│  🟢 Mike (+91-654...)      1 hour ago  │  🤖 AI: We have gluten-free        │
│     "Thanks for the info!"              │        bread available for...      │
│     [AI Handling]                       │                                    │
│                                         │  ─────────────────────────────────  │
│  🔵 Priya (+91-543...)     3 hours ago │                                    │
│     [Resolved]                          │  [Take Over from AI]  [Mark Done]  │
│                                         │                                    │
│                                         │  [Type message...          ] [Send]│
└─────────────────────────────────────────────────────────────────────────────┘

Legend:
🟢 AI Handling    - AI is responding to this conversation
🟡 Owner Takeover - Owner has taken control, AI paused
🔵 Resolved       - Conversation marked as complete
```

### Conversation Modes

| Mode | Who Responds | When to Use |
|------|--------------|-------------|
| **AI Mode** (default) | AI responds automatically | Normal queries (menu, hours, etc.) |
| **Manual Mode** | Owner responds via dashboard | Complaints, complex orders, VIP customers |

### How Owner Takeover Works

```
Normal Flow (AI Handles Everything):
════════════════════════════════════

Customer sends "What's your menu?"
         │
         ▼
    ┌─────────┐     ┌─────────┐     ┌─────────┐
    │ Webhook │ ──▶ │   AI    │ ──▶ │ Gupshup │ ──▶ Customer gets reply
    │ Handler │     │ Service │     │   API   │
    └─────────┘     └─────────┘     └─────────┘


Owner Takeover Flow:
════════════════════

Customer sends "I have a complaint about my order"
         │
         ▼
    ┌─────────┐     ┌─────────┐     ┌─────────┐
    │ Webhook │ ──▶ │   AI    │ ──▶ │ Gupshup │ ──▶ Customer gets AI reply
    │ Handler │     │ Service │     │   API   │     "I'm sorry to hear that..."
    └─────────┘     └─────────┘     └─────────┘
                          │
                          ▼
              Owner sees conversation in dashboard
              Owner clicks [Take Over from AI]
                          │
                          ▼
              Conversation mode = "manual"
              AI stops responding to this chat
                          │
                          ▼
Customer sends "The coffee was cold"
         │
         ▼
    ┌─────────┐
    │ Webhook │ ──▶ Message stored, Owner notified
    │ Handler │     (AI does NOT respond)
    └─────────┘
                          │
                          ▼
              Owner sees new message in dashboard
              Owner types: "I'm so sorry! Please come back
                           for a free coffee on us."
              Owner clicks [Send]
                          │
                          ▼
                    ┌─────────┐
                    │ Gupshup │ ──▶ Customer gets owner's reply
                    │   API   │
                    └─────────┘
                          │
                          ▼
              Owner clicks [Hand Back to AI]
              Conversation mode = "ai"
              AI resumes handling this chat
```

### Conversation Data Model

```javascript
// conversations collection
{
  "_id": ObjectId("..."),
  "business_id": "drunken_monkey_001",
  "customer_phone": "+918765432109",
  "customer_name": "John",              // From WhatsApp profile
  
  // Conversation Control
  "mode": "ai",                         // "ai" or "manual"
  "taken_over_by": null,                // owner_id when in manual mode
  "taken_over_at": null,                // timestamp of takeover
  
  // Message History
  "messages": [
    {
      "id": "msg_001",
      "direction": "inbound",           // customer → business
      "content": "Hi, do you have vegan options?",
      "timestamp": ISODate("2024-01-15T10:30:00Z"),
      "sender_type": "customer"
    },
    {
      "id": "msg_002",
      "direction": "outbound",          // business → customer
      "content": "Yes! We have several vegan options including...",
      "timestamp": ISODate("2024-01-15T10:30:05Z"),
      "sender_type": "ai",              // "ai" or "owner"
      "ai_model": "gpt-4"               // track which model responded
    },
    {
      "id": "msg_003",
      "direction": "outbound",
      "content": "I'm the owner. Let me personally help you...",
      "timestamp": ISODate("2024-01-15T10:35:00Z"),
      "sender_type": "owner",
      "owner_id": "owner_123"
    }
  ],
  
  // Status
  "status": "active",                   // active, resolved, archived
  "resolved_at": null,
  "resolved_by": null,                  // "ai" or owner_id
  
  // Metadata
  "message_count": 3,
  "last_message_at": ISODate("2024-01-15T10:35:00Z"),
  "created_at": ISODate("2024-01-15T10:30:00Z"),
  "updated_at": ISODate("2024-01-15T10:35:00Z")
}
```

### Webhook Handler with Takeover Support

```python
@app.post("/webhook/whatsapp")
async def handle_whatsapp_message(request: dict):
    """
    Handle incoming WhatsApp messages.
    Routes to AI or notifies owner based on conversation mode.
    """
    customer_phone = request["payload"]["source"]
    business_phone = request["payload"]["destination"]
    message_text = request["payload"]["payload"]["text"]
    customer_name = request["payload"]["sender"].get("name", "Customer")
    
    # 1. Identify business from phone number
    mapping = await phone_mapping.find_one({"phone_number": business_phone})
    if not mapping:
        logger.error(f"Unknown business number: {business_phone}")
        return {"status": "error", "message": "Unknown business"}
    
    business = await businesses.find_one({"business_id": mapping["business_id"]})
    
    # 2. Find or create conversation
    conversation = await conversations.find_one({
        "business_id": mapping["business_id"],
        "customer_phone": customer_phone,
        "status": "active"
    })
    
    if not conversation:
        conversation = {
            "business_id": mapping["business_id"],
            "customer_phone": customer_phone,
            "customer_name": customer_name,
            "mode": "ai",
            "messages": [],
            "status": "active",
            "created_at": datetime.utcnow()
        }
        await conversations.insert_one(conversation)
    
    # 3. Store incoming message
    new_message = {
        "id": str(uuid4()),
        "direction": "inbound",
        "content": message_text,
        "timestamp": datetime.utcnow(),
        "sender_type": "customer"
    }
    await conversations.update_one(
        {"_id": conversation["_id"]},
        {"$push": {"messages": new_message}}
    )
    
    # 4. Check conversation mode
    if conversation["mode"] == "manual":
        # Owner is handling - notify them, don't auto-reply
        await notify_owner_new_message(
            owner_id=business["owner_id"],
            conversation_id=conversation["_id"],
            message=message_text
        )
        logger.info(f"Owner notified for manual conversation {conversation['_id']}")
        return {"status": "ok", "action": "owner_notified"}
    
    else:  # mode == "ai"
        # AI generates and sends response
        ai_response = await ai_service.generate_response(
            message=message_text,
            business_context=business,
            conversation_history=conversation["messages"]
        )
        
        # Store AI response
        ai_message = {
            "id": str(uuid4()),
            "direction": "outbound",
            "content": ai_response,
            "timestamp": datetime.utcnow(),
            "sender_type": "ai"
        }
        await conversations.update_one(
            {"_id": conversation["_id"]},
            {"$push": {"messages": ai_message}}
        )
        
        # Send via Gupshup
        await gupshup_adapter.send_message(
            source=business_phone,
            destination=customer_phone,
            message=ai_response,
            app_name=mapping["gupshup_app_name"]
        )
        
        logger.info(f"AI responded to conversation {conversation['_id']}")
        return {"status": "ok", "action": "ai_responded"}
```

### Owner Dashboard API Endpoints

```python
# Get all conversations for a business
@app.get("/api/businesses/{business_id}/conversations")
async def list_conversations(business_id: str, status: str = "active"):
    """List all conversations for owner's dashboard."""
    conversations = await db.conversations.find({
        "business_id": business_id,
        "status": status
    }).sort("last_message_at", -1).to_list(100)
    return conversations

# Get single conversation with full history
@app.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str):
    """Get conversation details with all messages."""
    return await db.conversations.find_one({"_id": ObjectId(conversation_id)})

# Owner takes over conversation
@app.post("/api/conversations/{conversation_id}/takeover")
async def takeover_conversation(conversation_id: str, owner_id: str):
    """Owner takes control from AI."""
    await db.conversations.update_one(
        {"_id": ObjectId(conversation_id)},
        {
            "$set": {
                "mode": "manual",
                "taken_over_by": owner_id,
                "taken_over_at": datetime.utcnow()
            }
        }
    )
    return {"status": "taken_over", "mode": "manual"}

# Owner sends manual reply
@app.post("/api/conversations/{conversation_id}/reply")
async def send_owner_reply(conversation_id: str, message: str, owner_id: str):
    """Owner sends a manual reply to customer."""
    conversation = await db.conversations.find_one({"_id": ObjectId(conversation_id)})
    mapping = await db.phone_mapping.find_one({"business_id": conversation["business_id"]})
    
    # Store owner's message
    owner_message = {
        "id": str(uuid4()),
        "direction": "outbound",
        "content": message,
        "timestamp": datetime.utcnow(),
        "sender_type": "owner",
        "owner_id": owner_id
    }
    await db.conversations.update_one(
        {"_id": ObjectId(conversation_id)},
        {"$push": {"messages": owner_message}}
    )
    
    # Send via Gupshup
    await gupshup_adapter.send_message(
        source=mapping["phone_number"],
        destination=conversation["customer_phone"],
        message=message,
        app_name=mapping["gupshup_app_name"]
    )
    
    return {"status": "sent"}

# Owner hands back to AI
@app.post("/api/conversations/{conversation_id}/handback")
async def handback_to_ai(conversation_id: str):
    """Owner hands conversation back to AI."""
    await db.conversations.update_one(
        {"_id": ObjectId(conversation_id)},
        {
            "$set": {
                "mode": "ai",
                "taken_over_by": None,
                "taken_over_at": None
            }
        }
    )
    return {"status": "ai_resumed", "mode": "ai"}

# Mark conversation as resolved
@app.post("/api/conversations/{conversation_id}/resolve")
async def resolve_conversation(conversation_id: str, resolved_by: str):
    """Mark conversation as resolved."""
    await db.conversations.update_one(
        {"_id": ObjectId(conversation_id)},
        {
            "$set": {
                "status": "resolved",
                "resolved_at": datetime.utcnow(),
                "resolved_by": resolved_by
            }
        }
    )
    return {"status": "resolved"}
```

### Key Features for Business Owners

| Feature | Description |
|---------|-------------|
| **Real-time View** | See all customer conversations as they happen |
| **AI Transparency** | See exactly what AI responded to each query |
| **One-click Takeover** | Instantly take control from AI |
| **Manual Reply** | Type and send messages directly to customers |
| **Hand Back to AI** | Return control to AI when done |
| **Conversation History** | Full history of all messages (AI + manual) |
| **Status Tracking** | Active, resolved, archived conversations |
| **Notifications** | Get notified when customers need attention |

### When Should Owners Take Over?

| Scenario | Recommendation |
|----------|----------------|
| Menu questions, hours, location | Let AI handle ✅ |
| Simple order inquiries | Let AI handle ✅ |
| Complaints | Owner takeover 🟡 |
| Complex custom orders | Owner takeover 🟡 |
| VIP/regular customers | Owner takeover 🟡 |
| Refund requests | Owner takeover 🟡 |
| AI gives wrong info | Owner takeover + correct 🟡 |

---

## Webhook Payload Example

When a customer messages a business, Gupshup sends this to OmInsights:

```json
{
  "app": "drunken_monkey",
  "timestamp": 1703856000000,
  "version": 2,
  "type": "message",
  "payload": {
    "id": "ABGGFlA5Fpa",
    "source": "918765432109",
    "destination": "919876543210",
    "type": "text",
    "payload": {
      "text": "Hi, what's your menu?"
    },
    "sender": {
      "phone": "918765432109",
      "name": "John Doe"
    }
  }
}
```

**Key Fields:**
- `destination`: Business's WhatsApp number → Used to identify which business
- `source`: Customer's phone number → Used to send response back
- `payload.text`: The actual message → Sent to AI for processing

---

## Business Onboarding: WhatsApp Number Registration

### Requirement: Business WhatsApp Numbers Only

To simplify the integration and ensure compliance, OmInsights **only accepts WhatsApp Business App numbers** (not personal WhatsApp numbers).

**Why this restriction?**
1. Business numbers are already verified by Meta
2. Business owners expect to use it for business purposes
3. Easier migration to WhatsApp Business API
4. Clearer separation from personal use

---

### Onboarding Flow for Business Owners

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    BUSINESS ONBOARDING JOURNEY                               │
└─────────────────────────────────────────────────────────────────────────────┘

Step 1: Prerequisites (Business Owner Does This BEFORE Signing Up)
═══════════════════════════════════════════════════════════════════

   ┌─────────────────────────────────────────────────────────────┐
   │  Business owner must have:                                   │
   │                                                              │
   │  ✅ A dedicated phone number for business                    │
   │  ✅ WhatsApp Business App installed on that number           │
   │  ✅ Business profile set up in WhatsApp Business App         │
   │  ✅ Access to receive SMS/calls on that number               │
   │                                                              │
   │  ❌ NOT a personal WhatsApp number                           │
   │  ❌ NOT a number they use for personal chats                 │
   └─────────────────────────────────────────────────────────────┘


Step 2: Sign Up on OmInsights Platform
══════════════════════════════════════

   Business Owner                         OmInsights
        │                                      │
        │  1. Enter business details           │
        │  - Business name                     │
        │  - WhatsApp Business number          │
        │  - Owner's personal number (for OTP) │
        │─────────────────────────────────────>│
        │                                      │
        │                                      │  2. Validate:
        │                                      │  - Number format
        │                                      │  - Not already registered
        │                                      │
        │  3. Send OTP to owner's              │
        │  personal number                     │
        │<─────────────────────────────────────│
        │                                      │
        │  4. Enter OTP                        │
        │─────────────────────────────────────>│
        │                                      │
        │                                      │  5. Create business record
        │                                      │  Status: PENDING_WHATSAPP_SETUP
        │                                      │
        │  6. Success! Next: WhatsApp Setup    │
        │<─────────────────────────────────────│


Step 3: WhatsApp Business API Migration (THE KEY STEP)
══════════════════════════════════════════════════════

This is where the business's WhatsApp number gets connected to OmInsights.

   ┌─────────────────────────────────────────────────────────────┐
   │                    ⚠️  CRITICAL CHANGE  ⚠️                   │
   │                                                              │
   │  After this step, the business owner will NO LONGER be      │
   │  able to use WhatsApp Business App on this number.          │
   │                                                              │
   │  BEFORE (WhatsApp Business App):                            │
   │  ┌─────────────────────────────────────────────────────┐    │
   │  │ 📱 Owner sees messages on phone                      │    │
   │  │ 📱 Owner replies manually via app                    │    │
   │  │ 📱 Owner has full control on phone                   │    │
   │  └─────────────────────────────────────────────────────┘    │
   │                                                              │
   │  AFTER (WhatsApp Business API via OmInsights):              │
   │  ┌─────────────────────────────────────────────────────┐    │
   │  │ ❌ WhatsApp app shows "registered with Business API" │    │
   │  │ ❌ Owner CANNOT see messages on phone app            │    │
   │  │ ❌ Owner CANNOT reply via phone app                  │    │
   │  │                                                      │    │
   │  │ ✅ All messages go to OmInsights via webhook         │    │
   │  │ ✅ AI responds automatically                         │    │
   │  │ ✅ Owner views/replies via OmInsights dashboard      │    │
   │  └─────────────────────────────────────────────────────┘    │
   │                                                              │
   │  WHY? WhatsApp has two mutually exclusive modes:            │
   │  - App Mode: Messages → Phone App                           │
   │  - API Mode: Messages → Webhook/API                         │
   │  You cannot have both. It's one or the other.               │
   │                                                              │
   │  The business owner MUST understand and consent to this.    │
   └─────────────────────────────────────────────────────────────┘

   Business Owner                OmInsights              Gupshup
        │                            │                      │
        │  1. Click "Connect         │                      │
        │  WhatsApp"                 │                      │
        │───────────────────────────>│                      │
        │                            │                      │
        │                            │  2. Create Gupshup   │
        │                            │  App for business    │
        │                            │─────────────────────>│
        │                            │                      │
        │                            │  3. App created      │
        │                            │  App ID returned     │
        │                            │<─────────────────────│
        │                            │                      │
        │  4. Redirect to Gupshup    │                      │
        │  Embedded Signup           │                      │
        │<───────────────────────────│                      │
        │                            │                      │
        │  ┌─────────────────────────────────────────────┐  │
        │  │  Gupshup Embedded Signup Flow:              │  │
        │  │                                             │  │
        │  │  a. Enter WhatsApp Business number         │  │
        │  │  b. Receive OTP on that number             │  │
        │  │  c. Enter OTP to verify ownership          │  │
        │  │  d. Accept terms & conditions              │  │
        │  │  e. Number migrated to Business API        │  │
        │  └─────────────────────────────────────────────┘  │
        │                            │                      │
        │  5. Signup complete        │                      │
        │  Redirect back to          │                      │
        │  OmInsights                │                      │
        │───────────────────────────>│                      │
        │                            │                      │
        │                            │  6. Configure        │
        │                            │  webhook URL         │
        │                            │─────────────────────>│
        │                            │                      │
        │                            │  7. Store mapping:   │
        │                            │  phone → business_id │
        │                            │  + gupshup_app_name  │
        │                            │                      │
        │  8. All set! AI Assistant  │                      │
        │  is now active             │                      │
        │<───────────────────────────│                      │
        │                            │                      │


Step 4: Go Live
═══════════════

   ┌─────────────────────────────────────────────────────────────┐
   │  Business is now live!                                       │
   │                                                              │
   │  ✅ Customers can message the business WhatsApp number       │
   │  ✅ AI Assistant responds automatically                      │
   │  ✅ Business owner can monitor via OmInsights dashboard      │
   │  ✅ Business owner can take over conversations if needed     │
   └─────────────────────────────────────────────────────────────┘
```

---

## Gupshup App Creation: Technical Details

### Option A: Manual Creation (Current - For Testing)

1. Log into Gupshup Dashboard (https://www.gupshup.io/developer/home)
2. Go to WhatsApp → Create App
3. Enter:
   - App Name: `{business_slug}` (e.g., `drunken_monkey`)
   - Phone Number: Business's WhatsApp number
4. Complete phone verification
5. Set webhook URL: `https://api.ominsights.com/webhook/whatsapp/{app_name}`
6. Copy App credentials and store in OmInsights DB

**Time Required:** 10-15 minutes per business
**Suitable For:** Early stage, < 50 businesses

### Option B: Gupshup Partner API (Recommended for Scale)

Gupshup provides APIs for partners to programmatically:
- Create apps
- Onboard numbers
- Configure webhooks

```python
# Example: Create Gupshup App via API (Partner API)
import httpx

async def create_gupshup_app(business_name: str, phone_number: str):
    """
    Create a Gupshup app for a business.
    Requires Gupshup Partner API access.
    """
    response = await httpx.post(
        "https://partner.gupshup.io/partner/app/create",
        headers={
            "Authorization": f"Bearer {GUPSHUP_PARTNER_TOKEN}",
            "Content-Type": "application/json"
        },
        json={
            "appName": business_name.lower().replace(" ", "_"),
            "phone": phone_number,
            "webhookUrl": f"https://api.ominsights.com/webhook/whatsapp",
            "webhookEvents": ["message", "message-event"]
        }
    )
    return response.json()
```

**Requirements for Partner API:**
- Apply for Gupshup Partner Program
- Sign partnership agreement
- Get Partner API credentials
- Minimum volume commitments may apply

**Time Required:** Automated (seconds per business)
**Suitable For:** Scale, > 50 businesses

### Option C: Gupshup Embedded Signup (Best UX)

Gupshup provides an embedded signup flow that can be integrated into your platform:

```html
<!-- Embed in OmInsights onboarding page -->
<script src="https://www.gupshup.io/embedded-signup/sdk.js"></script>

<button onclick="launchGupshupSignup()">Connect WhatsApp</button>

<script>
function launchGupshupSignup() {
    GupshupEmbeddedSignup.launch({
        partnerId: "YOUR_PARTNER_ID",
        callbackUrl: "https://api.ominsights.com/callback/gupshup",
        prefillData: {
            businessName: "Drunken Monkey",
            phone: "+919876543210"
        }
    });
}
</script>
```

**Benefits:**
- Business owner completes verification themselves
- OmInsights doesn't handle sensitive verification
- Automatic webhook configuration
- Best compliance (business owner consents directly)

---

## Complexity Assessment

### For OmInsights (Platform)

| Task | Complexity | One-Time or Per Business | Notes |
|------|------------|-------------------------|-------|
| Gupshup Account Setup | Low | One-time | Already done |
| Partner API Access | Medium | One-time | Apply to Gupshup |
| Webhook Handler | Medium | One-time | Build once |
| Phone Mapping Logic | Low | One-time | Already have collection |
| App Creation (Manual) | Low | Per business | 10-15 min each |
| App Creation (API) | Low | Per business | Automated |
| Embedded Signup Integration | Medium | One-time | Best long-term |

### For Business Owner

| Task | Complexity | Time | Notes |
|------|------------|------|-------|
| Have WhatsApp Business App | Low | Already done | Prerequisite |
| Sign up on OmInsights | Low | 5 min | Standard form |
| Verify phone ownership | Low | 2 min | OTP |
| Connect WhatsApp (Embedded) | Low | 5 min | Guided flow |
| **Total** | **Low** | **~12 min** | |

---

## Compliance Checklist

### Meta/WhatsApp Requirements

| Requirement | How OmInsights Handles It |
|-------------|--------------------------|
| Business Verification | Business owner verifies via Gupshup/Meta |
| Opt-in for messages | Customer initiates conversation |
| 24-hour response window | AI responds immediately |
| No spam | Only respond to customer queries |
| Data privacy | Store minimal data, follow GDPR |
| Message templates | Only needed for proactive messages |

### Gupshup Requirements

| Requirement | How OmInsights Handles It |
|-------------|--------------------------|
| Valid API credentials | Stored securely in environment |
| Webhook HTTPS | Use HTTPS endpoints only |
| Respond to webhooks | Return 200 OK within 5 seconds |
| Handle rate limits | Implement retry with backoff |

---

## Database Schema Updates

### phone_mapping Collection (Updated)

```javascript
{
  "_id": ObjectId("..."),
  "phone_number": "+919876543210",        // Business WhatsApp number
  "business_id": "drunken_monkey_001",    // Reference to businesses collection
  
  // NEW: Gupshup Integration Fields
  "gupshup_app_name": "drunken_monkey",   // Gupshup app identifier
  "gupshup_app_id": "abc123",             // Gupshup app ID
  "whatsapp_status": "active",            // active, pending, suspended
  "connected_at": ISODate("..."),         // When WhatsApp was connected
  
  // Existing fields
  "verified": true,
  "created_at": ISODate("..."),
  "updated_at": ISODate("...")
}
```

### businesses Collection (Add Field)

```javascript
{
  // ... existing fields ...
  
  // NEW: WhatsApp Integration Status
  "whatsapp_integration": {
    "status": "active",                   // none, pending, active, suspended
    "connected_number": "+919876543210",
    "connected_at": ISODate("..."),
    "gupshup_app_name": "drunken_monkey"
  }
}
```

---

## Recommended Implementation Phases

### Phase 1: Manual Onboarding (Now)
- Manually create Gupshup apps for early businesses
- Build webhook handler
- Test end-to-end flow
- **Timeline:** 1-2 weeks

### Phase 2: Semi-Automated (Month 2)
- Apply for Gupshup Partner API
- Build admin tool for app creation
- Streamline onboarding
- **Timeline:** 2-3 weeks

### Phase 3: Self-Service (Month 3+)
- Integrate Gupshup Embedded Signup
- Fully automated onboarding
- Business owner self-service
- **Timeline:** 2-4 weeks

---

## Summary

| Aspect | Approach |
|--------|----------|
| **OTP Verification** | OmInsights platform number (already working) |
| **AI Assistant** | Each business has own number, managed by OmInsights |
| **Number Requirement** | WhatsApp Business App numbers only |
| **Gupshup Setup** | One OmInsights account, multiple apps |
| **Onboarding Complexity** | Low for business owners (~12 min) |
| **Compliance** | Handled via Gupshup + Meta verification |
| **Scale Strategy** | Manual → Partner API → Embedded Signup |
