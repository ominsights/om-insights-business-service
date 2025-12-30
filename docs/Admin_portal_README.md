# OmInsights Admin Portal

> **Version:** 2.0.0  
> **Status:** Production Ready  
> **Last Updated:** December 30, 2025

A modern Angular 18 admin portal for OmInsights - the AI-powered WhatsApp assistant platform for Indian SMBs (cafes, restaurants, clinics, salons, etc.).

---

## Table of Contents

1. [What This Portal Does](#what-this-portal-does)
2. [Architecture Overview](#architecture-overview)
3. [External Dependencies](#external-dependencies)
4. [Quick Start](#quick-start)
5. [Environment Configuration](#environment-configuration)
6. [Project Structure](#project-structure)
7. [User Flows](#user-flows)
8. [API Integration](#api-integration)
9. [Authentication](#authentication)
10. [Development Guide](#development-guide)
11. [Deployment](#deployment)

---

## What This Portal Does

### For Business Owners (Customer-Facing)
- **Register Account** - Create account with email/phone
- **Verify Phone** - OTP verification via WhatsApp
- **Register Business** - Multi-step wizard to onboard business
- **View Dashboard** - See business status, quick stats
- **Manage Business** - Edit business details, contact info
- **View Analytics** - Conversation stats, top questions, response times
- **Account Settings** - Update profile, change password

### For Internal Admins (OmInsights Team)
- **View All Businesses** - Paginated list with filters
- **Approve/Suspend Businesses** - Status management
- **Platform Analytics** - Overall platform metrics
- **User Management** - View and manage users

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                    ADMIN PORTAL (This Repo)                      │
│                    Angular 18 + Tailwind CSS                     │
│                    Thin Client - UI Only                         │
└─────────────────────────┬───────────────────────────────────────┘
                          │ HTTPS (REST API)
                          │ JWT Bearer Token
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    BUSINESS SERVICE                              │
│                    FastAPI + Python 3.11                         │
│                    Port: 8005                                    │
│                    All Business Logic Here                       │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    MONGODB ATLAS                                 │
│                    Collections: users, businesses, sessions      │
└─────────────────────────────────────────────────────────────────┘
```

**Key Principle:** Frontend is a thin client. All business logic (auth, validation, data persistence) is handled by the backend.

---

## External Dependencies

### Required Services (Must Be Running)

| Service | Port | Repository | Purpose |
|---------|------|------------|---------|
| **business-service** | 8005 | `om-insights-business-service` | Backend API for auth, users, businesses |
| **MongoDB Atlas** | Cloud | N/A | Database (users, businesses, sessions) |

### Optional Services (For Full Platform)

| Service | Port | Purpose |
|---------|------|---------|
| mcp-server | 8000 | AI tool execution |
| channel-gateway | 8002 | WhatsApp message routing |
| context-engine | 8003 | LLM orchestration |

### NPM Dependencies

```json
{
  "@angular/core": "^18.2.0",
  "@angular/router": "^18.2.0",
  "@angular/forms": "^18.2.0",
  "@angular/common/http": "^18.2.0",
  "tailwindcss": "^3.4.0",
  "rxjs": "^7.8.0"
}
```

---

## Quick Start

### Prerequisites

1. **Node.js 18+** - [Download](https://nodejs.org/)
2. **npm 9+** - Comes with Node.js
3. **business-service running** - See [Business Service README](../docs/Business_service_README.md)

### Installation

```bash
# Clone the repository
git clone <repo-url>
cd admin-portal

# Install dependencies
npm install

# Start development server
npm start
# or
ng serve --port 4200
```

### Access the Portal

- **Local:** http://localhost:4200
- **API:** http://localhost:8005 (business-service)

### Test Credentials (Dev)

| Role | Email | Password |
|------|-------|----------|
| Business Owner | `owner@demo.com` | `demo123` |
| Admin | `admin@ominsights.in` | `admin123` |

---

## Environment Configuration

### Development (`src/environments/environment.ts`)

```typescript
export const environment = {
  production: false,
  apiUrl: 'http://localhost:8005/v1'  // Local business-service
};
```

### Production (`src/environments/environment.prod.ts`)

```typescript
export const environment = {
  production: true,
  apiUrl: 'https://api.ominsights.in/v1'  // Production API
};
```

### Switching Environments

```bash
# Development (default)
ng serve

# Production build
ng build --configuration=production
```

---

## Project Structure

```
admin-portal/
├── src/
│   ├── app/
│   │   ├── app.component.ts          # Root component
│   │   ├── app.config.ts             # App configuration (providers, interceptors)
│   │   ├── app.routes.ts             # Route definitions
│   │   │
│   │   ├── assets/                   # Static images
│   │   │   ├── chat_while_sleep.png
│   │   │   ├── happy_business_owner.png
│   │   │   ├── small-business.png
│   │   │   ├── success.png
│   │   │   └── whatsapp.png
│   │   │
│   │   ├── core/                     # Core module (singleton services)
│   │   │   ├── guards/
│   │   │   │   └── auth.guard.ts     # Route protection
│   │   │   ├── interceptors/
│   │   │   │   └── auth.interceptor.ts  # JWT token injection
│   │   │   ├── models/
│   │   │   │   ├── api.model.ts      # API request/response types
│   │   │   │   ├── business.model.ts # Business entity
│   │   │   │   └── user.model.ts     # User entity
│   │   │   ├── services/
│   │   │   │   ├── auth.service.ts   # Authentication API calls
│   │   │   │   ├── business.service.ts # Business API calls
│   │   │   │   ├── admin.service.ts  # Admin API calls
│   │   │   │   └── toast.service.ts  # Notifications
│   │   │   └── store/
│   │   │       └── business.store.ts # State management
│   │   │
│   │   ├── features/                 # Feature modules
│   │   │   ├── auth/
│   │   │   │   ├── login/            # Login page
│   │   │   │   └── register/         # Registration page
│   │   │   ├── owner/                # Business owner portal
│   │   │   │   ├── business-register/  # Business registration wizard
│   │   │   │   ├── owner-dashboard/    # Owner home page
│   │   │   │   ├── owner-business/     # Business profile
│   │   │   │   ├── owner-analytics/    # Analytics view
│   │   │   │   ├── owner-settings/     # Account settings
│   │   │   │   └── owner-layout/       # Owner shell layout
│   │   │   ├── businesses/           # Admin: business management
│   │   │   ├── dashboard/            # Admin: dashboard
│   │   │   └── public/
│   │   │       └── landing/          # Public landing page
│   │   │
│   │   ├── layout/                   # Layout components
│   │   │   ├── header/               # Top navigation
│   │   │   ├── sidebar/              # Side navigation
│   │   │   └── main-layout/          # Admin shell layout
│   │   │
│   │   └── shared/                   # Shared components
│   │       └── components/
│   │           ├── badge/
│   │           ├── button/
│   │           ├── card/
│   │           ├── input/
│   │           ├── spinner/
│   │           ├── status-badge/
│   │           └── toast/
│   │
│   ├── environments/
│   │   ├── environment.ts            # Dev config (localhost:8005)
│   │   └── environment.prod.ts       # Prod config
│   │
│   ├── index.html                    # Entry HTML
│   ├── main.ts                       # Bootstrap
│   └── styles.scss                   # Global styles
│
├── angular.json                      # Angular CLI config
├── tailwind.config.js                # Tailwind CSS config
├── tsconfig.json                     # TypeScript config
└── package.json                      # Dependencies
```

---

## User Flows

### Flow 1: Business Owner Registration

```
Landing Page → Register → Verify Phone → Login → Register Business → Dashboard
```

| Step | Page | API Called |
|------|------|------------|
| 1 | `/register` | `POST /v1/auth/register` |
| 2 | OTP Modal | `POST /v1/auth/verify-otp` |
| 3 | `/login` | `POST /v1/auth/login` |
| 4 | `/owner/register-business` | `POST /v1/businesses/register` |
| 5 | `/owner/dashboard` | `GET /v1/businesses/me`, `GET /v1/businesses/me/analytics` |

### Flow 2: Returning Business Owner

```
Login → Dashboard (if has business) OR Register Business (if no business)
```

| Step | Page | API Called |
|------|------|------------|
| 1 | `/login` | `POST /v1/auth/login` |
| 2 | Auto-redirect | `GET /v1/auth/me` (checks `business_id`) |
| 3a | `/owner/dashboard` | `GET /v1/businesses/me` |
| 3b | `/owner/register-business` | (if no business) |

### Flow 3: Admin Operations

```
Login (admin account) → Admin Dashboard → Manage Businesses
```

| Step | Page | API Called |
|------|------|------------|
| 1 | `/login` | `POST /v1/auth/login` (admin credentials) |
| 2 | `/dashboard` | `GET /v1/admin/businesses/stats` |
| 3 | `/businesses` | `GET /v1/admin/businesses` |
| 4 | Approve/Suspend | `POST /v1/admin/businesses/{id}/status` |

---

## API Integration

### Authentication Endpoints

| Action | Method | Endpoint | Service Method |
|--------|--------|----------|----------------|
| Register | POST | `/v1/auth/register` | `AuthService.register()` |
| Login | POST | `/v1/auth/login` | `AuthService.login()` |
| Logout | POST | `/v1/auth/logout` | `AuthService.logout()` |
| Verify Phone | POST | `/v1/auth/verify-otp` | `AuthService.verifyOtp()` |
| Resend OTP | POST | `/v1/auth/resend-otp` | `AuthService.resendOtp()` |
| Refresh Token | POST | `/v1/auth/refresh` | `AuthService.refreshToken()` |
| Get Profile | GET | `/v1/auth/me` | `AuthService.getCurrentUser()` |
| Update Profile | PUT | `/v1/auth/profile` | `AuthService.updateProfile()` |
| Change Password | POST | `/v1/auth/change-password` | `AuthService.changePassword()` |

### Business Owner Endpoints

| Action | Method | Endpoint | Service Method |
|--------|--------|----------|----------------|
| Register Business | POST | `/v1/businesses/register` | `BusinessService.registerBusiness()` |
| Get My Business | GET | `/v1/businesses/me` | `BusinessService.getMyBusiness()` |
| Update My Business | PUT | `/v1/businesses/me` | `BusinessService.updateMyBusiness()` |
| Verify WhatsApp | POST | `/v1/businesses/me/verify-whatsapp` | `BusinessService.verifyWhatsApp()` |
| Verify WhatsApp OTP | POST | `/v1/businesses/me/verify-whatsapp-otp` | `BusinessService.verifyWhatsAppOtp()` |
| Get Analytics | GET | `/v1/businesses/me/analytics` | `BusinessService.getAnalytics()` |
| Get Tools | GET | `/v1/businesses/me/tools` | `BusinessService.getToolConfig()` |
| Update Tools | POST | `/v1/businesses/me/tools` | `BusinessService.updateToolConfig()` |

### Admin Endpoints

| Action | Method | Endpoint | Service Method |
|--------|--------|----------|----------------|
| List Businesses | GET | `/v1/admin/businesses` | `AdminService.listBusinesses()` |
| Platform Stats | GET | `/v1/admin/businesses/stats` | `AdminService.getStats()` |
| Change Status | POST | `/v1/admin/businesses/{id}/status` | `AdminService.updateBusinessStatus()` |
| Bulk Status | POST | `/v1/admin/businesses/bulk/status` | `AdminService.bulkUpdateStatus()` |
| List Users | GET | `/v1/admin/users` | `AdminService.listUsers()` |
| Suspend User | POST | `/v1/admin/users/{id}/suspend` | `AdminService.suspendUser()` |

---

## Authentication

### How JWT Tokens Work

1. **Login/Register** → Backend returns `access_token` (24h) + `refresh_token` (7 days)
2. **Storage** → Tokens stored in `localStorage` under key `ominsights_auth`
3. **API Calls** → `auth.interceptor.ts` automatically adds `Authorization: Bearer <token>` header
4. **Token Refresh** → On 401 error, interceptor calls `/v1/auth/refresh` automatically
5. **Logout** → Clears localStorage, calls `/v1/auth/logout` to invalidate session

### Token Storage Structure

```json
{
  "user": {
    "user_id": "user_abc123",
    "email": "owner@example.com",
    "name": "Rahul Sharma",
    "role": "business_owner",
    "business_id": "biz_xyz789",
    "is_verified": true
  },
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "refresh_token": "eyJhbGciOiJIUzI1NiIs..."
}
```

### Route Guards

- `AuthGuard` - Protects routes requiring authentication
- Checks `AuthService.isAuthenticated()` signal
- Redirects to `/login` if not authenticated
- Role-based routing: owners → `/owner/*`, admins → `/dashboard`

---

## Development Guide

### Available Commands

```bash
# Install dependencies
npm install

# Start dev server (http://localhost:4200)
npm start
# or
ng serve

# Build for production
npm run build
# or
ng build --configuration=production

# Run linting
ng lint

# Run tests
ng test
```

### Adding a New Feature

1. Create component: `ng generate component features/my-feature`
2. Add route in `app.routes.ts`
3. Add API method in appropriate service (`auth.service.ts`, `business.service.ts`, etc.)
4. Use signals for reactive state

### Code Style

- **Components**: Standalone, using signals for state
- **Services**: Injectable, using `inject()` function
- **HTTP**: Use `HttpClient` with typed responses
- **Styling**: Tailwind CSS utility classes
- **Forms**: Reactive forms with `FormBuilder`

---

## Deployment

### Build for Production

```bash
# Build optimized bundle
ng build --configuration=production

# Output in dist/admin-portal/browser/
```

### Deploy to S3 + CloudFront

```bash
# Sync to S3
aws s3 sync dist/admin-portal/browser/ s3://your-bucket-name --delete

# Invalidate CloudFront cache
aws cloudfront create-invalidation --distribution-id YOUR_DIST_ID --paths "/*"
```

### Environment Variables for Production

Update `src/environments/environment.prod.ts`:

```typescript
export const environment = {
  production: true,
  apiUrl: 'https://api.ominsights.in/v1'  // Your production API URL
};
```

### Docker Deployment

```dockerfile
# Build stage
FROM node:18-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

# Serve stage
FROM nginx:alpine
COPY --from=build /app/dist/admin-portal/browser /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
```

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `CORS error` | Ensure business-service has CORS enabled for `localhost:4200` |
| `401 Unauthorized` | Token expired - login again or check interceptor |
| `Cannot connect to API` | Verify business-service is running on port 8005 |
| `Build errors` | Run `npm install` and check TypeScript errors |
| `Blank page after login` | Check browser console for routing errors |
| `OTP not received` | Check Gupshup configuration in business-service |

### Debug Mode

Open browser DevTools:
- **Network tab** - See all API calls and responses
- **Application tab** - Check localStorage for `ominsights_auth`
- **Console** - View Angular errors and logs

---

## Related Documentation

| Document | Location | Description |
|----------|----------|-------------|
| Backend API | `docs/Business_service_README.md` | Full API reference (35+ endpoints) |
| Integration Summary | `docs/Front_end_INTEGRATION_COMPLETE.md` | What was integrated |
| Platform Architecture | `docs/OMINSIGHTS_PLATFORM_ARCHITECTURE.md` | Overall system design |
| WhatsApp Integration | `docs/WHATSAPP_INTEGRATION_ARCHITECTURE.md` | WhatsApp/Gupshup setup |

---

## Contact

- **Platform:** OmInsights
- **Portal:** Admin Portal v2.0.0
- **Status:** ✅ Production Ready
