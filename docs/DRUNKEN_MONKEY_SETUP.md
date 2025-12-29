# Drunken Monkey Coffee Shop - End-to-End Setup Guide

## Business Overview

**Name**: Drunken Monkey  
**Type**: Coffee Shop & Cafe  
**Location**: Hyderabad, India  
**Business ID**: `drunken_monkey_hyd_001`

---

## Step-by-Step Data Setup

### Step 1: MongoDB Collections Setup

You need **3 collections** in your MongoDB database:

1. **`business_data`** - Core business information (menu, locations, hours)
2. **`longterm_summaries`** - Customer conversation summaries (auto-created by Context Engine)
3. **`static_resources`** - FAQs, policies, promotional content

---

## Step 2: Business Data Collection

### Collection: `business_data`

This is the main data your MCP server will query.

```json
{
  "_id": "drunken_monkey_hyd_001",
  "business_name": "Drunken Monkey",
  "business_type": "coffee_shop",
  "location": {
    "city": "Hyderabad",
    "area": "Banjara Hills",
    "address": "Road No. 12, Banjara Hills, Hyderabad, Telangana 500034",
    "coordinates": {
      "lat": 17.4239,
      "lng": 78.4738
    }
  },
  "contact": {
    "phone": "+91 40 2354 7890",
    "email": "hello@drunkenmonkey.in",
    "website": "https://drunkenmonkey.in"
  },
  "hours": {
    "monday": "8:00 AM - 11:00 PM",
    "tuesday": "8:00 AM - 11:00 PM",
    "wednesday": "8:00 AM - 11:00 PM",
    "thursday": "8:00 AM - 11:00 PM",
    "friday": "8:00 AM - 12:00 AM",
    "saturday": "8:00 AM - 12:00 AM",
    "sunday": "8:00 AM - 11:00 PM"
  },
  "menu": {
    "coffee": [
      {
        "id": "coffee_001",
        "name": "Classic Cappuccino",
        "description": "Rich espresso with steamed milk and foam",
        "price": 180,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Extra shot", "Almond milk", "Soy milk", "Oat milk"],
        "available": true,
        "category": "hot_coffee"
      },
      {
        "id": "coffee_002",
        "name": "Cold Brew",
        "description": "Smooth, cold-steeped coffee served over ice",
        "price": 220,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Vanilla syrup", "Caramel syrup", "Extra shot"],
        "available": true,
        "category": "cold_coffee"
      },
      {
        "id": "coffee_003",
        "name": "Drunken Monkey Special",
        "description": "House blend with chocolate, caramel, and whipped cream",
        "price": 280,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Extra chocolate", "Less sweet"],
        "available": true,
        "category": "specialty"
      },
      {
        "id": "coffee_004",
        "name": "Espresso",
        "description": "Strong, concentrated coffee shot",
        "price": 120,
        "currency": "INR",
        "sizes": ["Single", "Double"],
        "customizations": [],
        "available": true,
        "category": "hot_coffee"
      },
      {
        "id": "coffee_005",
        "name": "Iced Latte",
        "description": "Espresso with cold milk over ice",
        "price": 200,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Vanilla", "Caramel", "Hazelnut", "Almond milk"],
        "available": true,
        "category": "cold_coffee"
      }
    ],
    "food": [
      {
        "id": "food_001",
        "name": "Chocolate Croissant",
        "description": "Buttery croissant filled with dark chocolate",
        "price": 150,
        "currency": "INR",
        "available": true,
        "category": "pastries",
        "dietary": ["vegetarian"]
      },
      {
        "id": "food_002",
        "name": "Chicken Sandwich",
        "description": "Grilled chicken with lettuce, tomato, and mayo",
        "price": 250,
        "currency": "INR",
        "available": true,
        "category": "sandwiches",
        "dietary": []
      },
      {
        "id": "food_003",
        "name": "Vegan Brownie",
        "description": "Rich chocolate brownie made without dairy or eggs",
        "price": 180,
        "currency": "INR",
        "available": true,
        "category": "desserts",
        "dietary": ["vegan", "vegetarian"]
      },
      {
        "id": "food_004",
        "name": "Paneer Wrap",
        "description": "Grilled paneer with veggies in a whole wheat wrap",
        "price": 220,
        "currency": "INR",
        "available": true,
        "category": "wraps",
        "dietary": ["vegetarian"]
      }
    ],
    "smoothies": [
      {
        "id": "smoothie_001",
        "name": "Berry Blast",
        "description": "Mixed berries with yogurt and honey",
        "price": 240,
        "currency": "INR",
        "available": true,
        "category": "smoothies",
        "dietary": ["vegetarian"]
      },
      {
        "id": "smoothie_002",
        "name": "Mango Madness",
        "description": "Fresh mango with milk and ice cream",
        "price": 260,
        "currency": "INR",
        "available": true,
        "category": "smoothies",
        "dietary": ["vegetarian"]
      }
    ]
  },
  "amenities": [
    "Free WiFi",
    "Air Conditioned",
    "Outdoor Seating",
    "Pet Friendly",
    "Parking Available",
    "Wheelchair Accessible"
  ],
  "payment_methods": [
    "Cash",
    "Credit Card",
    "Debit Card",
    "UPI",
    "Paytm",
    "Google Pay",
    "PhonePe"
  ],
  "updated_at": "2024-12-24T00:00:00Z"
}
```

---

## Step 3: Static Resources Collection

### Collection: `static_resources`

This contains FAQs, policies, and promotional content.

```json
{
  "_id": "drunken_monkey_faqs",
  "business_id": "drunken_monkey_hyd_001",
  "resource_type": "faqs",
  "content": [
    {
      "question": "Do you offer vegan options?",
      "answer": "Yes! We have vegan brownies, and you can customize any coffee with almond milk, soy milk, or oat milk."
    },
    {
      "question": "Is WiFi free?",
      "answer": "Yes, we offer free high-speed WiFi to all customers. Ask our staff for the password."
    },
    {
      "question": "Can I work from here?",
      "answer": "Absolutely! We're a laptop-friendly cafe with plenty of power outlets and comfortable seating."
    },
    {
      "question": "Do you take reservations?",
      "answer": "We don't take reservations, but we have plenty of seating. During peak hours (9-11 AM and 6-8 PM), there might be a short wait."
    },
    {
      "question": "Are pets allowed?",
      "answer": "Yes! We're pet-friendly. You can bring your furry friends to our outdoor seating area."
    },
    {
      "question": "Do you have parking?",
      "answer": "Yes, we have dedicated parking for customers. It's free for the first 2 hours."
    }
  ],
  "updated_at": "2024-12-24T00:00:00Z"
}
```

```json
{
  "_id": "drunken_monkey_policies",
  "business_id": "drunken_monkey_hyd_001",
  "resource_type": "policies",
  "content": {
    "refund_policy": "We offer refunds for incorrect orders or quality issues. Please speak to our manager within 15 minutes of receiving your order.",
    "cancellation_policy": "Orders can be cancelled before preparation begins. Once preparation starts, cancellation is not possible.",
    "delivery_policy": "We deliver within 5km radius. Minimum order: ₹300. Delivery charges: ₹50. Estimated time: 30-45 minutes.",
    "hygiene_policy": "We follow strict hygiene standards. All staff wear masks and gloves. Kitchen is sanitized every 2 hours."
  },
  "updated_at": "2024-12-24T00:00:00Z"
}
```

```json
{
  "_id": "drunken_monkey_promotions",
  "business_id": "drunken_monkey_hyd_001",
  "resource_type": "promotions",
  "content": [
    {
      "title": "Happy Hours",
      "description": "Get 20% off on all cold coffees between 3 PM - 5 PM",
      "valid_from": "2024-12-01",
      "valid_until": "2024-12-31",
      "terms": "Not applicable on weekends"
    },
    {
      "title": "Student Discount",
      "description": "Students get 15% off on showing valid ID",
      "valid_from": "2024-12-01",
      "valid_until": "2025-03-31",
      "terms": "Valid Monday to Friday only"
    },
    {
      "title": "Loyalty Program",
      "description": "Buy 5 coffees, get 1 free! Ask for your loyalty card.",
      "valid_from": "2024-12-01",
      "valid_until": "2025-12-31",
      "terms": "Applicable on regular-sized coffees only"
    }
  ],
  "updated_at": "2024-12-24T00:00:00Z"
}
```

---

## Step 4: MongoDB Insert Commands

### Connect to MongoDB

```bash
mongosh "mongodb+srv://ominsights1:xIbYfjmt4lvQebmP@ominsightscluster1.x9cy7ib.mongodb.net/"
```

### Switch to Database

```javascript
use summarization
```

### Insert Business Data

```javascript
db.business_data.insertOne({
  "_id": "drunken_monkey_hyd_001",
  "business_name": "Drunken Monkey",
  "business_type": "coffee_shop",
  "location": {
    "city": "Hyderabad",
    "area": "Banjara Hills",
    "address": "Road No. 12, Banjara Hills, Hyderabad, Telangana 500034",
    "coordinates": {
      "lat": 17.4239,
      "lng": 78.4738
    }
  },
  "contact": {
    "phone": "+91 40 2354 7890",
    "email": "hello@drunkenmonkey.in",
    "website": "https://drunkenmonkey.in"
  },
  "hours": {
    "monday": "8:00 AM - 11:00 PM",
    "tuesday": "8:00 AM - 11:00 PM",
    "wednesday": "8:00 AM - 11:00 PM",
    "thursday": "8:00 AM - 11:00 PM",
    "friday": "8:00 AM - 12:00 AM",
    "saturday": "8:00 AM - 12:00 AM",
    "sunday": "8:00 AM - 11:00 PM"
  },
  "menu": {
    "coffee": [
      {
        "id": "coffee_001",
        "name": "Classic Cappuccino",
        "description": "Rich espresso with steamed milk and foam",
        "price": 180,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Extra shot", "Almond milk", "Soy milk", "Oat milk"],
        "available": true,
        "category": "hot_coffee"
      },
      {
        "id": "coffee_002",
        "name": "Cold Brew",
        "description": "Smooth, cold-steeped coffee served over ice",
        "price": 220,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Vanilla syrup", "Caramel syrup", "Extra shot"],
        "available": true,
        "category": "cold_coffee"
      },
      {
        "id": "coffee_003",
        "name": "Drunken Monkey Special",
        "description": "House blend with chocolate, caramel, and whipped cream",
        "price": 280,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Extra chocolate", "Less sweet"],
        "available": true,
        "category": "specialty"
      },
      {
        "id": "coffee_004",
        "name": "Espresso",
        "description": "Strong, concentrated coffee shot",
        "price": 120,
        "currency": "INR",
        "sizes": ["Single", "Double"],
        "customizations": [],
        "available": true,
        "category": "hot_coffee"
      },
      {
        "id": "coffee_005",
        "name": "Iced Latte",
        "description": "Espresso with cold milk over ice",
        "price": 200,
        "currency": "INR",
        "sizes": ["Regular", "Large"],
        "customizations": ["Vanilla", "Caramel", "Hazelnut", "Almond milk"],
        "available": true,
        "category": "cold_coffee"
      }
    ],
    "food": [
      {
        "id": "food_001",
        "name": "Chocolate Croissant",
        "description": "Buttery croissant filled with dark chocolate",
        "price": 150,
        "currency": "INR",
        "available": true,
        "category": "pastries",
        "dietary": ["vegetarian"]
      },
      {
        "id": "food_002",
        "name": "Chicken Sandwich",
        "description": "Grilled chicken with lettuce, tomato, and mayo",
        "price": 250,
        "currency": "INR",
        "available": true,
        "category": "sandwiches",
        "dietary": []
      },
      {
        "id": "food_003",
        "name": "Vegan Brownie",
        "description": "Rich chocolate brownie made without dairy or eggs",
        "price": 180,
        "currency": "INR",
        "available": true,
        "category": "desserts",
        "dietary": ["vegan", "vegetarian"]
      },
      {
        "id": "food_004",
        "name": "Paneer Wrap",
        "description": "Grilled paneer with veggies in a whole wheat wrap",
        "price": 220,
        "currency": "INR",
        "available": true,
        "category": "wraps",
        "dietary": ["vegetarian"]
      }
    ],
    "smoothies": [
      {
        "id": "smoothie_001",
        "name": "Berry Blast",
        "description": "Mixed berries with yogurt and honey",
        "price": 240,
        "currency": "INR",
        "available": true,
        "category": "smoothies",
        "dietary": ["vegetarian"]
      },
      {
        "id": "smoothie_002",
        "name": "Mango Madness",
        "description": "Fresh mango with milk and ice cream",
        "price": 260,
        "currency": "INR",
        "available": true,
        "category": "smoothies",
        "dietary": ["vegetarian"]
      }
    ]
  },
  "amenities": [
    "Free WiFi",
    "Air Conditioned",
    "Outdoor Seating",
    "Pet Friendly",
    "Parking Available",
    "Wheelchair Accessible"
  ],
  "payment_methods": [
    "Cash",
    "Credit Card",
    "Debit Card",
    "UPI",
    "Paytm",
    "Google Pay",
    "PhonePe"
  ],
  "updated_at": new Date()
})
```

### Insert Static Resources

```javascript
// FAQs
db.static_resources.insertOne({
  "_id": "drunken_monkey_faqs",
  "business_id": "drunken_monkey_hyd_001",
  "resource_type": "faqs",
  "content": [
    {
      "question": "Do you offer vegan options?",
      "answer": "Yes! We have vegan brownies, and you can customize any coffee with almond milk, soy milk, or oat milk."
    },
    {
      "question": "Is WiFi free?",
      "answer": "Yes, we offer free high-speed WiFi to all customers. Ask our staff for the password."
    },
    {
      "question": "Can I work from here?",
      "answer": "Absolutely! We're a laptop-friendly cafe with plenty of power outlets and comfortable seating."
    },
    {
      "question": "Do you take reservations?",
      "answer": "We don't take reservations, but we have plenty of seating. During peak hours (9-11 AM and 6-8 PM), there might be a short wait."
    },
    {
      "question": "Are pets allowed?",
      "answer": "Yes! We're pet-friendly. You can bring your furry friends to our outdoor seating area."
    },
    {
      "question": "Do you have parking?",
      "answer": "Yes, we have dedicated parking for customers. It's free for the first 2 hours."
    }
  ],
  "updated_at": new Date()
})

// Policies
db.static_resources.insertOne({
  "_id": "drunken_monkey_policies",
  "business_id": "drunken_monkey_hyd_001",
  "resource_type": "policies",
  "content": {
    "refund_policy": "We offer refunds for incorrect orders or quality issues. Please speak to our manager within 15 minutes of receiving your order.",
    "cancellation_policy": "Orders can be cancelled before preparation begins. Once preparation starts, cancellation is not possible.",
    "delivery_policy": "We deliver within 5km radius. Minimum order: ₹300. Delivery charges: ₹50. Estimated time: 30-45 minutes.",
    "hygiene_policy": "We follow strict hygiene standards. All staff wear masks and gloves. Kitchen is sanitized every 2 hours."
  },
  "updated_at": new Date()
})

// Promotions
db.static_resources.insertOne({
  "_id": "drunken_monkey_promotions",
  "business_id": "drunken_monkey_hyd_001",
  "resource_type": "promotions",
  "content": [
    {
      "title": "Happy Hours",
      "description": "Get 20% off on all cold coffees between 3 PM - 5 PM",
      "valid_from": "2024-12-01",
      "valid_until": "2024-12-31",
      "terms": "Not applicable on weekends"
    },
    {
      "title": "Student Discount",
      "description": "Students get 15% off on showing valid ID",
      "valid_from": "2024-12-01",
      "valid_until": "2025-03-31",
      "terms": "Valid Monday to Friday only"
    },
    {
      "title": "Loyalty Program",
      "description": "Buy 5 coffees, get 1 free! Ask for your loyalty card.",
      "valid_from": "2024-12-01",
      "valid_until": "2025-12-31",
      "terms": "Applicable on regular-sized coffees only"
    }
  ],
  "updated_at": new Date()
})
```

### Verify Data

```javascript
// Check business data
db.business_data.findOne({"_id": "drunken_monkey_hyd_001"})

// Check static resources
db.static_resources.find({"business_id": "drunken_monkey_hyd_001"}).pretty()

// Count documents
db.business_data.countDocuments()
db.static_resources.countDocuments()
```

---

## Step 5: Test Scenarios

Once data is inserted, you can test these real-world scenarios:

### Scenario 1: Menu Inquiry
**User**: "What coffee drinks do you have?"  
**Expected**: List of coffee items with prices

### Scenario 2: Dietary Restrictions
**User**: "Do you have vegan options?"  
**Expected**: Vegan brownie + milk alternatives for coffee

### Scenario 3: Pricing
**User**: "How much is a cappuccino?"  
**Expected**: ₹180 for regular size

### Scenario 4: Hours
**User**: "Are you open on Sunday?"  
**Expected**: Yes, 8 AM - 11 PM

### Scenario 5: Amenities
**User**: "Do you have WiFi?"  
**Expected**: Yes, free WiFi available

### Scenario 6: Multi-turn Conversation
**User**: "Show me cold drinks"  
**Context Engine**: Lists cold coffees and smoothies  
**User**: "What about the Cold Brew?"  
**Expected**: Details about Cold Brew (price, customizations)

### Scenario 7: Promotions
**User**: "Any discounts available?"  
**Expected**: Happy hours, student discount, loyalty program

### Scenario 8: Complex Query
**User**: "I want something cold, vegan, and under ₹250"  
**Expected**: Cold Brew with plant milk, or Berry Blast smoothie

---

## Next Steps

1. **Insert data into MongoDB** (use commands above)
2. **Create MCP Server** that queries this data
3. **Configure Context Engine** to use the MCP server
4. **Test with real queries** (scenarios above)
5. **Iterate and improve** based on results

Ready to proceed with Step 1 (inserting data)?
