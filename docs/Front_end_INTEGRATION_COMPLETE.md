# Frontend Backend Integration Complete

## Summary

The OmInsights Admin Portal frontend has been fully integrated with the `business-service` backend API. All mock implementations have been replaced with real API calls.

## What Was Done

### 1. Environment Configuration
- Created `admin-portal/src/environments/environment.ts` (dev: `http://localhost:8005/v1`)
- Created `admin-portal/src/environments/environment.prod.ts` (prod: `https://api.ominsights.in/v1`)

### 2. HTTP Interceptor
- Created `admin-portal/src/app/core/interceptors/auth.interceptor.ts`
- Automatically adds `Authorization: Bearer <token>` header
- Handles 401 errors with automatic token refresh
- Redirects to login on auth failure

### 3. API Models
- Updated `admin-portal/src/app/core/models/api.model.ts` with:
  - `ApiResponse<T>` - Standard response wrapper
  - `ApiError` - Error structure
  - `AuthData`, `RefreshData`, `OtpData` - Auth types
  - `RegisterBusinessRequest`, `VerifyOtpRequest`, etc. - Business types
  - `PaginatedResponse<T>` - Pagination support

### 4. Services Updated

#### AuthService (`auth.service.ts`)
- `login()` - Calls `POST /v1/auth/login`
- `register()` - Calls `POST /v1/auth/register`
- `verifyOtp()` - Calls `POST /v1/auth/verify-otp`
- `resendOtp()` - Calls `POST /v1/auth/resend-otp`
- `refreshToken()` - Calls `POST /v1/auth/refresh`
- `logout()` - Calls `POST /v1/auth/logout`
- `getCurrentUser()` - Calls `GET /v1/auth/me`
- `updateProfile()` - Calls `PUT /v1/auth/profile`
- `changePassword()` - Calls `POST /v1/auth/change-password`

#### BusinessService (`business.service.ts`)
- `registerBusiness()` - Calls `POST /v1/businesses/register`
- `getMyBusiness()` - Calls `GET /v1/businesses/me`
- `updateMyBusiness()` - Calls `PUT /v1/businesses/me`
- `verifyWhatsApp()` - Calls `POST /v1/businesses/me/verify-whatsapp`
- `verifyWhatsAppOtp()` - Calls `POST /v1/businesses/me/verify-whatsapp-otp`
- `getAnalytics()` - Calls `GET /v1/businesses/me/analytics`
- `getToolConfig()` - Calls `GET /v1/businesses/me/tools`
- `updateToolConfig()` - Calls `POST /v1/businesses/me/tools`
- Legacy admin methods for `business.store.ts` compatibility

#### AdminService (`admin.service.ts`)
- `listBusinesses()` - Calls `GET /v1/admin/businesses`
- `getStats()` - Calls `GET /v1/admin/businesses/stats`
- `updateBusinessStatus()` - Calls `POST /v1/admin/businesses/{id}/status`
- `bulkUpdateStatus()` - Calls `POST /v1/admin/businesses/bulk/status`
- `listUsers()` - Calls `GET /v1/admin/users`
- `suspendUser()` - Calls `POST /v1/admin/users/{id}/suspend`

### 5. Components Updated

- `login.component.ts` - Uses real auth API
- `register.component.ts` - Uses real auth API
- `business-register.component.ts` - Uses BusinessService
- `owner-dashboard.component.ts` - Fetches real business & analytics data
- `owner-business.component.ts` - Fetches real business data
- `owner-analytics.component.ts` - Fetches real analytics data
- `owner-settings.component.ts` - Uses real profile/password APIs

## API Endpoints Used

| Frontend Action | Backend Endpoint |
|-----------------|------------------|
| Login | `POST /v1/auth/login` |
| Register | `POST /v1/auth/register` |
| Verify Phone | `POST /v1/auth/verify-otp` |
| Refresh Token | `POST /v1/auth/refresh` |
| Logout | `POST /v1/auth/logout` |
| Get Profile | `GET /v1/auth/me` |
| Update Profile | `PUT /v1/auth/profile` |
| Change Password | `POST /v1/auth/change-password` |
| Register Business | `POST /v1/businesses/register` |
| Get My Business | `GET /v1/businesses/me` |
| Update My Business | `PUT /v1/businesses/me` |
| Verify WhatsApp | `POST /v1/businesses/me/verify-whatsapp` |
| Verify WhatsApp OTP | `POST /v1/businesses/me/verify-whatsapp-otp` |
| Get Analytics | `GET /v1/businesses/me/analytics` |
| Get Tools | `GET /v1/businesses/me/tools` |
| Update Tools | `POST /v1/businesses/me/tools` |
| Admin: List Businesses | `GET /v1/admin/businesses` |
| Admin: Update Status | `POST /v1/admin/businesses/{id}/status` |
| Admin: List Users | `GET /v1/admin/users` |

## How to Test

1. Start the backend:
   ```bash
   cd business-service
   uvicorn app:app --host 0.0.0.0 --port 8005 --reload
   ```

2. Start the frontend:
   ```bash
   cd admin-portal
   ng serve --port 4200
   ```

3. Open http://localhost:4200

4. Test flows:
   - Register new account
   - Login with credentials
   - Register business
   - View dashboard with real data
   - Update profile/password

## Token Storage

Tokens are stored in localStorage under key `ominsights_auth`:
```json
{
  "user": { ... },
  "access_token": "eyJ...",
  "refresh_token": "eyJ..."
}
```

## Error Handling

All API errors are handled with:
- Toast notifications for user feedback
- Automatic token refresh on 401
- Redirect to login on auth failure
- Specific error messages based on error codes

## Build Status

✅ Build successful - No errors
