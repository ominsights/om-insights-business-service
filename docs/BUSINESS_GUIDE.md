# Context Engine - Business Owner Guide

## What is Context Engine?

Context Engine is an AI-powered assistant that helps your customers get information about your business through natural conversation. When a customer asks "What's on your menu?" or "Do you have WiFi?", the AI uses Context Engine to fetch accurate, real-time information from your business data.

---

## How It Works (Simple Version)

```
Customer asks: "What coffee drinks do you have?"
        ↓
AI Assistant uses Context Engine
        ↓
Context Engine looks up YOUR menu data
        ↓
Customer gets: "We have Cappuccino (₹180), Cold Brew (₹220)..."
```

---

## Getting Your Business Set Up

### Step 1: Choose Your Business Type

First, tell us what type of business you run:

| Domain | Examples |
|--------|----------|
| **Food & Beverage** | Restaurants, Cafes, Bars, Cloud Kitchens, Food Trucks |
| **Retail** | Fashion Stores, Electronics, Grocery, General Retail |
| **Healthcare** | Clinics, Pharmacies, Diagnostic Centers |
| **Services** | Salons, Spas, Gyms, Professional Services |

Then pick your specific category (subdomain):

**Food & Beverage:**
- Cafe
- Restaurant
- Bar
- Cloud Kitchen
- Food Truck

**Retail:**
- Fashion
- Electronics
- Grocery
- General

---

### Step 2: What Information We Need

Provide us with your basic business details:

| Field | Example | Required? |
|-------|---------|-----------|
| Business Name | "Drunken Monkey" | ✅ Yes |
| Business ID | "drunken_monkey_hyd_001" | ✅ Yes (we create this) |
| Domain | "food_beverage" | ✅ Yes |
| Subdomain | "cafe" | ✅ Yes |
| City | "Hyderabad" | ✅ Yes |
| Area | "Banjara Hills" | ✅ Yes |
| Full Address | "Road No. 12, Banjara Hills..." | ✅ Yes |
| Phone | "+91 40 2354 7890" | ✅ Yes |
| Email | "hello@drunkenmonkey.in" | Optional |
| Website | "https://drunkenmonkey.in" | Optional |

---

### Step 3: What Data You Can Provide

Based on your business type, you can provide different types of data:

#### For All Businesses:
- **Business Info**: Location, hours, contact, amenities
- **FAQs**: Common questions and answers
- **Policies**: Refund, cancellation, delivery policies
- **Promotions**: Current offers and discounts

#### For Food & Beverage:
- **Menu**: Items, prices, categories, dietary info

#### For Retail:
- **Products**: Items, prices, categories, availability

#### For Healthcare:
- **Services**: Treatments, doctors, availability

---

## Tool Layers - What Your Customers Can Use

Tools are organized in layers. Your business automatically gets tools based on your domain and subdomain:

### Layer 1: Universal Tools (All Businesses)

Every business gets these tools automatically:

| Tool | What It Does |
|------|--------------|
| `get_business_info` | Shows your location, hours, contact, amenities |
| `search_faqs` | Answers common questions |
| `get_policies` | Shows your refund/cancellation policies |
| `get_promotions` | Shows current offers and discounts |

### Layer 2: Domain Tools (Based on Your Industry)

**Food & Beverage businesses also get:**

| Tool | What It Does |
|------|--------------|
| `search_menu` | Finds menu items by category, price, dietary needs |

**Retail businesses also get:**

| Tool | What It Does |
|------|--------------|
| `search_products` | Finds products by category, price |
| `check_inventory` | Shows if items are in stock |

### Layer 3: Subdomain Tools (Based on Your Specific Type)

**Cafes also get:**

| Tool | What It Does |
|------|--------------|
| `wifi_info` | Shows WiFi network name and password |
| `loyalty_points` | Shows loyalty program details |

**Restaurants also get:**

| Tool | What It Does |
|------|--------------|
| `reservations` | Shows reservation availability |

### Layer 4: Custom Tools (Just for You)

Need something unique? We can create custom tools just for your business.

---

## Example: What a Cafe Gets

If you're a **Cafe** (domain: `food_beverage`, subdomain: `cafe`):

```
✅ Layer 1 (Universal):
   - get_business_info
   - search_faqs
   - get_policies
   - get_promotions

✅ Layer 2 (Food & Beverage):
   - search_menu

✅ Layer 3 (Cafe):
   - wifi_info
   - loyalty_points

Total: 7 tools enabled automatically
```

**What Customers Can Ask:**
- "What's your address?" → `get_business_info`
- "Do you have vegan options?" → `search_menu`
- "What coffees are under ₹200?" → `search_menu`
- "Is WiFi free?" → `wifi_info`
- "Any discounts today?" → `get_promotions`
- "How does your loyalty program work?" → `loyalty_points`

---

## Customizing Your Tools

### Adding Extra Tools

Want a tool that others in your category don't have?

Example: "We have a custom smoothie builder"
→ We add `smoothie_builder` to your `custom_tools` list

### Removing Tools

Don't want certain tools?

Example: "We don't have a loyalty program"
→ We add `loyalty_points` to your `disabled_tools` list

### How Tool Calculation Works

```
Your Enabled Tools = 
    Universal Tools
  + Domain Tools (food_beverage)
  + Subdomain Tools (cafe)
  + Your Custom Tools
  - Your Disabled Tools
```

---

## How to Update Your Data

### Option 1: Admin Dashboard (Coming Soon)
Log in to your dashboard and update:
- Menu items
- FAQs
- Promotions
- Business hours

### Option 2: Send Us Updates
Email your updates to support@contextengine.com:
- New menu items
- Updated prices
- New promotions
- Changed hours

### Option 3: API Integration
If you have your own system (POS, inventory), we can connect to it automatically.

---

## For Developers / Technical Teams

If you're integrating Context Engine into your app:

### MCP Server Connection

```
URL: http://your-server:8000/sse
Transport: SSE (Server-Sent Events)
```

### What to Pass in Each Request

Every tool call needs a `business_id`:

```json
{
  "business_id": "drunken_monkey_hyd_001"
}
```

### Discovering Available Tools

Call `get_available_tools` first to see what's enabled for your business:

```json
// Request
{
  "tool": "get_available_tools",
  "args": {
    "business_id": "drunken_monkey_hyd_001"
  }
}

// Response
{
  "business_id": "drunken_monkey_hyd_001",
  "business_name": "Drunken Monkey",
  "domain": "food_beverage",
  "subdomain": "cafe",
  "available_tools": [
    {"name": "get_business_info", "description": "Get business information..."},
    {"name": "search_faqs", "description": "Search frequently asked questions..."},
    {"name": "get_policies", "description": "Get business policies..."},
    {"name": "get_promotions", "description": "Get current promotions..."},
    {"name": "search_menu", "description": "Search menu items..."},
    {"name": "wifi_info", "description": "Get WiFi network details..."},
    {"name": "loyalty_points", "description": "Get loyalty program details..."}
  ],
  "total_count": 7
}
```

### Example Tool Calls

**Search Menu:**
```json
{
  "tool": "search_menu",
  "args": {
    "business_id": "drunken_monkey_hyd_001",
    "category": "coffee",
    "max_price": 200
  }
}
```

**Get WiFi Info:**
```json
{
  "tool": "wifi_info",
  "args": {
    "business_id": "drunken_monkey_hyd_001"
  }
}
```

---

## Frequently Asked Questions

### Q: How much does it cost?
Contact us for pricing based on your usage.

### Q: How long does setup take?
Basic setup: 1-2 business days
With custom integrations: 1-2 weeks

### Q: Can I change my business type later?
Yes, contact support to update your domain/subdomain. Your tools will automatically adjust.

### Q: What if I have multiple locations?
Each location gets its own business_id. We can link them together.

### Q: Is my data secure?
Yes. We use encryption and follow industry best practices.

### Q: Can I see what customers are asking?
Yes, we provide analytics on common queries (coming soon).

---

## Contact & Support

- **Email**: support@contextengine.com
- **Phone**: +91 XXX XXX XXXX
- **Dashboard**: https://admin.contextengine.com (coming soon)

---

## Quick Reference Card

| I want to... | What to do |
|--------------|------------|
| Set up my business | Contact us with your details |
| Update my menu | Send updates or use dashboard |
| Add a promotion | Send details or use dashboard |
| Enable a custom tool | Contact support |
| Disable a tool | Contact support |
| See customer queries | Check analytics dashboard |
| Report an issue | Email support |
