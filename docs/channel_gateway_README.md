# Channel Gateway

WhatsApp message routing service for the OmInsights platform.

## What is OmInsights?

OmInsights is a WhatsApp AI Assistant platform for Indian SMBs that provides instant, accurate customer responses using verified business data.

**Core Value Proposition:**
- Instant WhatsApp responses (< 3 seconds)
- Zero hallucinations (verified data only)
- 24×7 availability without staff
- Indian SMB-first design

## What Channel Gateway Does

Channel Gateway is the **message routing layer** that connects customers on WhatsApp to the AI-powered Context Engine. It handles:

1. **Receiving** incoming WhatsApp messages via Gupshup webhooks
2. **Mapping** the business WhatsApp number to the correct business profile
3. **Routing** messages to Context Engine for AI processing
4. **Delivering** AI responses back to customers via WhatsApp

```
┌──────────────┐     ┌─────────────┐     ┌─────────────────┐     ┌────────────────┐
│   Customer   │────▶│   Gupshup   │────▶│ Channel Gateway │────▶│ Context Engine │
│  (WhatsApp)  │◀────│   (Cloud)   │◀────│   (This Repo)   │◀────│    (Brain)     │
└──────────────┘     └─────────────┘     └─────────────────┘     └────────────────┘
```

## Message Flow

When a customer sends "Do you have vegan options?" to a business WhatsApp:

1. **Gupshup** receives the message and sends webhook to Channel Gateway
2. **Channel Gateway** looks up which business owns that WhatsApp number
3. **Context Engine** processes the query using business-specific AI tools
4. **Channel Gateway** sends the AI response back via Gupshup
5. **Customer** receives: "Yes! We have Green Goddess Smoothie (₹180), Vegan Brownie (₹150)..."

Total time: < 3 seconds

## Quick Start

```bash
# 1. Install dependencies
uv pip install -r requirements.txt

# 2. Configure environment
cp .env.example .env
# Edit .env with your credentials

# 3. Seed test data (optional)
python scripts/seed_phone_mapping.py

# 4. Run server
uvicorn app:app --port 8002 --reload
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/whatsapp/webhook` | Receive incoming WhatsApp messages from Gupshup |
| POST | `/v1/whatsapp/status` | Receive delivery status callbacks |
| GET | `/health` | Health check |
| GET | `/version` | Version info |

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `MONGODB_URI` | MongoDB connection string | Required |
| `MONGODB_DATABASE` | Database name | `summarization` |
| `GUPSHUP_API_KEY` | Gupshup API key | Required |
| `GUPSHUP_APP_NAME` | Gupshup app name | `OmInsights` |
| `CONTEXT_ENGINE_URL` | Context Engine URL | `http://localhost:8000` |
| `PORT` | Server port | `8002` |

## Architecture

Channel Gateway is part of the OmInsights platform:

```
ominsights/
├── context-engine/      # AI orchestration (LLM + tools)
├── mcp-server/          # Business knowledge tools
├── channel-gateway/     # This repo - message routing
├── business-service/    # Business registration & data
└── admin-portal/        # Web UI for businesses
```

### Key Design Decisions

1. **Separate from Context Engine** - Clean separation allows independent scaling and future multi-channel support
2. **Phone → Business Mapping** - Uses MongoDB to map WhatsApp numbers to business IDs
3. **Session Management** - Creates session IDs (`{customer_phone}_{business_id}`) for conversation continuity
4. **Async Processing** - Non-blocking webhook handling for fast response times

## Project Structure

```
channel_gateway/
├── api/
│   ├── routes.py              # API endpoints
│   └── dependencies.py        # Dependency injection
├── models/
│   └── requests.py            # Pydantic models
├── repositories/
│   └── phone_mapping_repository.py  # Phone → Business lookup
├── services/
│   ├── webhook_service.py     # Core message processing
│   ├── gupshup_service.py     # WhatsApp sending via Gupshup
│   └── context_engine_client.py  # Context Engine API client
├── scripts/
│   └── seed_phone_mapping.py  # Test data seeding
├── tests/
├── app.py                     # FastAPI application
└── .env                       # Environment config
```

## Testing

```bash
# Run all tests
pytest tests/ -v

# Run with real MongoDB
pytest tests/test_real_integration.py -v
```

## Future Roadmap

- [ ] Web widget channel support
- [ ] Instagram DM integration
- [ ] Rate limiting per business
- [ ] Delivery status tracking & retry logic
- [ ] Message analytics

## Related Documentation

See the `/docs` folder for:
- `OMINSIGHTS_SOR.md` - Complete system specification
- `OMINSIGHTS_PLATFORM_ARCHITECTURE.md` - Platform architecture
- `BUSINESS_GUIDE.md` - Business owner guide
