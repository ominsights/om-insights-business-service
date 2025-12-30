# JWT Authentication Flow - OmInsights Admin Portal

## Overview

The admin portal uses JWT (JSON Web Tokens) for authentication. Tokens are stored in `localStorage` under the key `ominsights_auth`.

## Token Structure

```json
{
  "user": { "user_id": "...", "email": "...", "role": "business_owner" },
  "access_token": "eyJ...",   // Short-lived (15-60 min)
  "refresh_token": "eyJ..."   // Long-lived (7-30 days)
}
```

## JWT Payload (decoded access_token)

```json
{
  "user_id": "user_abc123",
  "email": "owner@demo.ominsights.in",
  "role": "business_owner",
  "business_id": "biz_xyz789",  // Only present AFTER business registration
  "exp": 1704067200,
  "iat": 1704063600
}
```

---

## Authentication Flows

### 1. Login Flow
```
User → POST /auth/login → Backend validates → Returns tokens
                                            ↓
                        Frontend stores in localStorage
                                            ↓
                        Subsequent requests include: Authorization: Bearer <token>
```

### 2. Business Registration Flow (Critical!)
```
User (no business_id in token) → POST /businesses/register
                                            ↓
                        Backend creates business
                                            ↓
                        Backend generates NEW tokens with business_id claim
                                            ↓
                        Frontend MUST update localStorage with new tokens
                                            ↓
                        GET /businesses/me now works (uses business_id from token)
```

### 3. Token Refresh Flow
```
Access token expires → 401 response
                            ↓
            Interceptor catches, calls POST /auth/refresh
                            ↓
            Backend validates refresh_token, returns new access_token
                            ↓
            Interceptor updates localStorage, retries original request
```

---

## Frontend Implementation

### Key Files

| File | Purpose |
|------|---------|
| `core/services/auth.service.ts` | Login, logout, token management |
| `core/services/business.service.ts` | Business registration, updates tokens |
| `core/interceptors/auth.interceptor.ts` | Adds Bearer token to requests, handles 401 |

### Token Storage

```typescript
// Storage key
const STORAGE_KEY = 'ominsights_auth';

// Structure in localStorage
{
  "user": { ... },
  "access_token": "eyJ...",
  "refresh_token": "eyJ..."
}
```

### Auth Interceptor Logic

```typescript
// On every HTTP request:
1. Read access_token from localStorage
2. Add header: Authorization: Bearer <token>
3. If 401 response:
   a. Try refresh with refresh_token
   b. If refresh succeeds: retry request with new token
   c. If refresh fails: logout, redirect to /login
```

---

## Backend Contract (Finalized)

### Login Response
```json
POST /v1/auth/login
Response: {
  "success": true,
  "message": "Login successful",
  "data": {
    "user": { "user_id": "...", "email": "...", "role": "...", "business_id": null },
    "access_token": "eyJ...",
    "refresh_token": "eyJ..."
  }
}
```

### Business Registration Response
```json
POST /v1/businesses/register
Response: {
  "success": true,
  "message": "Business registered",
  "data": {
    "business_id": "biz_xxx",
    "business_name": "...",
    "access_token": "eyJ...",   // NEW token with business_id claim
    "refresh_token": "eyJ..."   // NEW refresh token
  }
}
```
⚠️ **Frontend MUST update stored tokens after this response!**

### Token Refresh Response
```json
POST /v1/auth/refresh
Request: { "refresh_token": "eyJ..." }
Response: {
  "success": true,
  "message": "Token refreshed",
  "data": {
    "user": { "user_id": "...", "business_id": "..." },  // Current user data
    "access_token": "eyJ..."  // New access token
  }
}
```

### Get My Business Response
```json
GET /v1/businesses/me
Headers: Authorization: Bearer <token_with_business_id>
Response: {
  "success": true,
  "data": { "business_id": "...", "business_name": "...", ... }
}
```

---

## Common Issues & Solutions

### Issue 1: "No Business Registered" after registration
**Cause:** Frontend didn't update tokens after registration
**Solution:** `registerBusiness()` must extract and save new tokens from response

### Issue 2: 401 on /businesses/me
**Cause:** Token doesn't have `business_id` claim
**Solution:** Backend must return new tokens after business registration

### Issue 3: Response parsing fails
**Cause:** Backend response format doesn't match frontend expectation
**Solution:** Frontend handles multiple formats:
```typescript
// Try all possible formats
if (response?.data?.business) return response.data.business;
if (response?.data?.business_id) return response.data;
if (response?.business) return response.business;
if (response?.business_id) return response;
```

---

## Best Practices

### Frontend
1. Always read token from `localStorage` on each request (interceptor does this)
2. After business registration, update stored tokens immediately
3. Handle multiple response formats for robustness
4. Log responses during development for debugging

### Backend
1. Return consistent response format: `{ success, data, message }`
2. After business registration, return NEW tokens with `business_id` claim
3. Use `business_id` from JWT for `/businesses/me` endpoint
4. Return 404 (not 401) when business not found

### Contract Agreement
```
┌─────────────────────────────────────────────────────────────┐
│  CRITICAL: After business registration, backend MUST:       │
│  1. Generate new JWT with business_id in payload            │
│  2. Return both access_token and refresh_token in response  │
│  3. Frontend will update localStorage with these tokens     │
└─────────────────────────────────────────────────────────────┘
```

---

## Debugging Tips

### Check stored tokens
```javascript
// In browser console
JSON.parse(localStorage.getItem('ominsights_auth'))
```

### Decode JWT payload
```javascript
// In browser console
const token = JSON.parse(localStorage.getItem('ominsights_auth')).access_token;
JSON.parse(atob(token.split('.')[1]))
```

### Check if business_id exists in token
```javascript
const token = JSON.parse(localStorage.getItem('ominsights_auth')).access_token;
const payload = JSON.parse(atob(token.split('.')[1]));
console.log('business_id:', payload.business_id);
```


# JWT Authentication - Backend Documentation

## Overview

This document describes the JWT authentication flow in the OmInsights Business Service backend.

## JWT Token Structure

### Access Token Payload
```json
{
  "sub": "user_abc123",           // User ID
  "email": "user@example.com",
  "role": "business_owner",       // business_owner | admin | super_admin
  "business_id": "biz_456",       // null if no business registered
  "type": "access",
  "iat": 1704067200,              // Issued at
  "exp": 1704153600               // Expires (24 hours)
}
```

### Refresh Token Payload
```json
{
  "sub": "user_abc123",
  "session_id": "sess_xyz789",
  "type": "refresh",
  "iat": 1704067200,
  "exp": 1704672000               // Expires (7 days)
}
```

## API Response Format (Consistent)

All auth endpoints return this format:

```json
{
  "success": true,
  "message": "Human readable message",
  "data": {
    "user": { ... },
    "access_token": "eyJ...",
    "refresh_token": "eyJ...",
    "token_type": "Bearer",
    "expires_in": 86400
  }
}
```

Error responses:
```json
{
  "success": false,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human readable error"
  }
}
```

## Token Lifecycle

### 1. Registration (`POST /v1/auth/register`)
- Creates user with `pending_verification` status
- Sends OTP to email and phone
- Returns tokens (user can access limited features)
- `business_id` is `null` in token

### 2. Login (`POST /v1/auth/login`)
- Validates credentials
- Returns tokens with current `business_id` (if any)

### 3. Business Registration (`POST /v1/businesses/register`)
- Creates business linked to user
- **Returns NEW tokens** with `business_id` included
- Frontend should update stored tokens

### 4. Token Refresh (`POST /v1/auth/refresh`)
- Validates refresh token
- Returns new access token with **current** user data
- Includes updated `business_id` if changed

## Important: Token Updates

When `business_id` changes (business registration), the token must be refreshed:

| Event | Token Update |
|-------|--------------|
| User registers | New tokens (no business_id) |
| User logs in | Tokens with current business_id |
| Business registered | **New tokens returned** with business_id |
| Token refresh | New access token with current business_id |

## Backend Endpoints

| Endpoint | Auth | Returns Tokens |
|----------|------|----------------|
| `POST /v1/auth/register` | No | Yes (new user) |
| `POST /v1/auth/login` | No | Yes |
| `POST /v1/auth/refresh` | No | Yes (access only) |
| `POST /v1/auth/logout` | No | No |
| `GET /v1/auth/me` | Yes | No |
| `POST /v1/businesses/register` | Yes | Yes (updated) |

## Security Considerations

1. **Access tokens** are short-lived (24h) - stored in memory/localStorage
2. **Refresh tokens** are long-lived (7d) - stored securely
3. **Sessions** are tracked in MongoDB - can be invalidated
4. **Password change** invalidates all sessions (force re-login)

## Error Codes

| Code | HTTP | Description |
|------|------|-------------|
| `INVALID_CREDENTIALS` | 401 | Wrong email/password |
| `INVALID_TOKEN` | 401 | Token expired or invalid |
| `MISSING_TOKEN` | 401 | No Authorization header |
| `ACCOUNT_SUSPENDED` | 403 | Account suspended |
| `NOT_ADMIN` | 403 | Admin access required |
| `EMAIL_EXISTS` | 409 | Email already registered |
| `PHONE_EXISTS` | 409 | Phone already registered |
| `RATE_LIMITED` | 429 | Too many requests |
