# OmInsights Business Service

> **Version:** 1.0.0  
> **Status:** P0 - Foundation  
> **Deployment:** AWS Lambda + API Gateway

## Overview

The Business Service is the **single source of truth** for all business data and lifecycle management in OmInsights. It handles business registration, verification, profile management, and tool configuration.

## Why This Service Exists

Previously, business data was managed through a hack in `mcp_server/registry/business_registry.py`. This service consolidates:
- Business registration & onboarding
- WhatsApp OTP verification
- Profile management (CRUD)
- Tool enable/disable per business
- Status lifecycle management

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    BUSINESS SERVICE (Lambda)                     │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  API Gateway                                                     │
│      │                                                           │
│      ▼                                                           │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │  Lambda Function: ominsights-business-service            │    │
│  │  Runtime: Python 3.11                                    │    │
│  │  Memory: 256MB | Timeout: 15s                            │    │
│  └─────────────────────────────────────────────────────────┘    │
│           │                                                      │
│           ▼                                                      │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │                    MongoDB Atlas                         │    │
│  │  Collections:                                            │    │
│  │  - businesses (Business profiles)                        │    │
│  │  - verifications (OTP records)                           │    │
│  │  - phone_mapping (Phone → Business lookup)               │    │
│  └─────────────────────────────────────────────────────────┘    │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

## Key Design Decisions

### MongoDB for Everything
We use MongoDB for all data storage (instead of DynamoDB for phone mapping) because:
- **Single database** to manage and monitor
- **Better UI visibility** via MongoDB Compass/Atlas
- **Consistent query patterns** across all collections
- **Simpler local development** setup

### Shared Layer Integration
Common functionality is imported from `shared_layer/`:
- `MongoDBAdapter` - Database operations
- `StructuredLogger` - JSON logging with trace_id
- `LoggingMiddleware` - Request tracing

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/business/register` | Start business registration |
| POST | `/v1/business/verify-otp` | Verify WhatsApp OTP |
| GET | `/v1/business/{id}` | Get business profile |
| PUT | `/v1/business/{id}` | Update business profile |
| DELETE | `/v1/business/{id}` | Soft delete business |
| POST | `/v1/business/{id}/status` | Change business status |
| GET | `/v1/business/{id}/tools` | List enabled tools |
| POST | `/v1/business/{id}/tools` | Enable/disable tools |
| GET | `/v1/business/health` | Health check |

### OpenAPI Documentation
When running locally, access interactive API docs at:
- Swagger UI: `http://localhost:8001/docs`
- ReDoc: `http://localhost:8001/redoc`

## Business Status Lifecycle

```
┌─────────┐    ┌──────────┐    ┌────────┐    ┌──────┐
│  DRAFT  │───▶│ PENDING  │───▶│VERIFIED│───▶│ LIVE │
└─────────┘    └──────────┘    └────────┘    └──────┘
     │              │               │            │
     └──────────────┴───────────────┴────────────┘
                         │
                         ▼
                  ┌─────────────┐
                  │  SUSPENDED  │
                  └─────────────┘
```

## Project Structure

```
business_service/
├── api/
│   ├── __init__.py
│   ├── routes.py              # FastAPI routes
│   └── dependencies.py        # Dependency injection (uses shared_layer)
├── models/
│   ├── __init__.py
│   ├── business.py            # Business entity
│   ├── verification.py        # OTP models
│   └── requests.py            # API request/response models (OpenAPI enhanced)
├── services/
│   ├── __init__.py
│   ├── registration_service.py    # Registration logic
│   ├── verification_service.py    # OTP generation/validation
│   ├── profile_service.py         # Profile CRUD
│   ├── tool_service.py            # Tool enablement
│   └── status_service.py          # State transitions
├── repositories/
│   ├── __init__.py
│   ├── business_repository.py     # Business CRUD (uses shared_layer)
│   ├── verification_repository.py # OTP records (uses shared_layer)
│   └── phone_mapping_repository.py # Phone lookup (uses shared_layer)
├── adapters/
│   ├── __init__.py
│   └── gupshup_adapter.py     # WhatsApp OTP sender
├── config/
│   ├── __init__.py
│   └── settings.py            # Configuration
├── app.py                     # FastAPI application
├── handler.py                 # Lambda handler
├── requirements.txt           # Dependencies
└── tests/
    └── test_registration.py
```

## Quick Start

### Local Development

```bash
# Install dependencies
cd business_service
pip install -r requirements.txt

# Copy and configure environment
cp .env.example .env
# Edit .env with your values

# Run locally
uvicorn app:app --reload --port 8001
```

### Deploy to Lambda

```bash
# Package for Lambda (include shared_layer)
pip install -r requirements.txt -t package/
cp -r api models services repositories adapters config app.py handler.py package/
cp -r ../shared_layer package/
cd package && zip -r ../function.zip .

# Deploy
aws lambda update-function-code \
  --function-name ominsights-business-service \
  --zip-file fileb://function.zip
```

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `MONGODB_URI` | Yes | - | MongoDB connection string |
| `MONGODB_DATABASE` | No | `summarization` | Database name |
| `BUSINESSES_COLLECTION` | No | `businesses` | Business profiles collection |
| `VERIFICATIONS_COLLECTION` | No | `verifications` | OTP records collection |
| `PHONE_MAPPING_COLLECTION` | No | `phone_mapping` | Phone lookup collection |
| `GUPSHUP_API_KEY` | Yes | - | Gupshup API key for OTP |
| `GUPSHUP_APP_NAME` | No | `OmInsights` | Gupshup app name |
| `ENVIRONMENT` | No | `dev` | Environment (dev/staging/prod) |
| `LOG_LEVEL` | No | `INFO` | Logging level |
| `SERVICE_NAME` | No | `business-service` | Service name for logging |

## Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=html

# Run specific test
pytest tests/test_registration.py -v
```

## Dependencies

This service depends on:
- `shared_layer/` - Common utilities (MongoDB adapter, logging)
- MongoDB Atlas - Data storage
- Gupshup API - WhatsApp OTP delivery
