"""
API Request and Response models.

Defines the contract for all API endpoints with OpenAPI schema enhancements.
"""

import re
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field, field_validator, ConfigDict

from .business import BusinessStatus, Location, Contact, ToolConfig


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRATION
# ═══════════════════════════════════════════════════════════════════════════════

class RegisterBusinessRequest(BaseModel):
	"""
	Request to register a new business.
	
	SIMPLIFIED FLOW (Jan 2026):
	- Business is set to ACTIVE immediately after registration
	- User gets immediate access to Query Interface + Tools
	- Website URL is optional
	"""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"business_name": "Kumar & Associates Law Firm", "domain": "legal", "subdomain": "litigation",
					"category": "litigation", "city": "Mumbai", "area": "Andheri West",
					"address": "Office 501, Trade Center", "phone": "+919876543210", "owner_name": "Advocate Kumar",
					"email": "kumar@lawfirm.in", "website_url": "https://kumarlaw.in"}})
	
	business_name: str=Field(..., min_length=2, max_length=100,
							 description="Name of the business as it should appear to customers",
							 examples=["Kumar & Associates Law Firm", "Sharma CA Firm", "TechConsult"])
	domain: str=Field(..., description="Business domain for tool loading (e.g., legal, ca, consulting)",
					  examples=["legal", "ca", "consulting"])
	subdomain: str=Field(...,
						 description="Business specialization. Legal: general, litigation, corporate, tax_advisory. CA: general, audit, tax, advisory. Consulting: general, management, technology.",
						 examples=["general", "litigation", "corporate", "audit", "tax", "advisory"])
	category: Optional[str]=Field(None, description="Deprecated legacy category alias. New clients should send domain/subdomain only.",
								 examples=["general", "litigation", "corporate", "audit"])
	city: str=Field(..., min_length=2, description="City where the business is located",
					examples=["Hyderabad", "Mumbai", "Bangalore"])
	area: str=Field(..., min_length=2, description="Area/locality within the city",
					examples=["Jubilee Hills", "Bandra West", "Koramangala"])
	address: Optional[str]=Field(None, description="Full street address",
								 examples=["Plot 123, Road No. 36, Jubilee Hills"])
	phone: str=Field(..., description="Business phone number. "
									  "Must include country code (e.g., +91 for India)",
					 examples=["+919876543210", "+918765432109"])
	
	# Optional fields
	owner_name: str=Field(..., min_length=2, description="Full name of the business owner",
						  examples=["Rahul Sharma", "Priya Patel"])
	owner_email: Optional[str]=Field(None, description="Owner's email address for account notifications",
									 examples=["owner@business.com"])
	email: Optional[str]=Field(None, description="Business email (alias for owner_email)",
							   examples=["info@business.com"])
	
	# Data Sources (Optional - for future use)
	website_url: Optional[str]=Field(None, description="Business website URL (optional)",
									 examples=["https://mybusiness.com", "https://drunkenmonkey.in"])
	google_business_url: Optional[str]=Field(None, description="Google Business URL (optional)",
											 examples=["https://google.com/search?q=my+business",
													   "https://maps.google.com/?cid=123456789"])
	
	@field_validator("phone")
	@classmethod
	def validate_phone(cls, v: str) -> str:
		"""Validate and normalize phone number."""
		# Remove spaces, dashes, etc.
		cleaned=re.sub(r"[\s\-\(\)]", "", v)
		
		# Ensure it starts with + or add +91 for Indian numbers
		if not cleaned.startswith("+"):
			if cleaned.startswith("91") and len(cleaned)==12:
				cleaned="+" + cleaned
			elif len(cleaned)==10:
				cleaned="+91" + cleaned
			else:
				raise ValueError("Invalid phone number format")
		
		# Validate format
		if not re.match(r"^\+\d{10,15}$", cleaned):
			raise ValueError("Phone number must be 10-15 digits with country code")
		
		return cleaned


class RegisterBusinessResponse(BaseModel):
	"""
	Response after business registration.
	
	SIMPLIFIED FLOW (Jan 2026):
	- Business is set to ACTIVE immediately
	- User gets immediate access to Query Interface + Tools
	"""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"business_id": "kumar_law_mum_001", "status": "active", "next_step": "dashboard",
					"message": "Welcome! Your business is ready. Start using AI tools now."}})
	
	business_id: str=Field(..., description="Generated unique business ID (format: name_city_sequence)",
						   examples=["kumar_law_mum_001"])
	status: BusinessStatus=Field(..., description="Business status (always 'active' in simplified flow)")
	next_step: str=Field(..., description="Next step (always 'dashboard' in simplified flow)", examples=["dashboard"])
	otp_sent_to: Optional[str]=Field(None, description="(deprecated - unused)")
	message: str=Field(..., description="User-friendly welcome message")


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS PROFILE
# ═══════════════════════════════════════════════════════════════════════════════

class UpdateBusinessRequest(BaseModel):
	"""
	Request to update business profile.
	
	All fields are optional - only provided fields will be updated.
	"""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"business_name": "Kumar & Associates Law Firm", "address": "Office 501, Trade Center",
					"landmark": "Near High Court", "pincode": "400053", "website": "https://kumarlaw.in"}})
	
	business_name: Optional[str]=Field(None, min_length=2, max_length=100, description="Updated business name")
	category: Optional[str]=Field(None, description="Updated category (changes available tools)")
	
	# Location updates
	city: Optional[str]=Field(None, description="City name")
	area: Optional[str]=Field(None, description="Area/locality")
	address: Optional[str]=Field(None, description="Full street address")
	landmark: Optional[str]=Field(None, description="Nearby landmark")
	pincode: Optional[str]=Field(None, description="Postal code")
	
	# Contact updates
	phone: Optional[str]=Field(None, description="Phone number")
	email: Optional[str]=Field(None, description="Business email")
	website: Optional[str]=Field(None, description="Website URL")
	
	# Owner updates
	owner_name: Optional[str]=Field(None, description="Owner name")
	owner_email: Optional[str]=Field(None, description="Owner email")


class BusinessResponse(BaseModel):
	"""Complete business profile response."""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"business_id": "kumar_associates_mum_001", "business_name": "Kumar & Associates",
					"category": "litigation", "domain": "legal", "subdomain": "litigation",
					"location": {"city": "Mumbai", "area": "Andheri West", "address": "Office 501, Trade Center",
								 "pincode": "400053"},
					"contact": {"phone": "+919876543210", "email": "info@kumarlaw.in",
								"website": "https://kumarlaw.in"}, "owner_name": "Advocate Kumar",
					"owner_email": "kumar@kumarlaw.in", "status": "live",
					"tool_config": {"custom_tools": [], "disabled_tools": []}, "plan": "free",
					"created_at": "2025-01-15T10:30:00Z", "updated_at": "2025-01-15T12:00:00Z",
					"activated_at": "2025-01-15T11:00:00Z"}})
	
	business_id: str
	business_name: str
	category: str
	domain: str
	subdomain: str
	
	location: Location
	contact: Contact
	
	owner_name: str
	owner_email: Optional[str]
	
	status: BusinessStatus
	
	tool_config: ToolConfig
	
	plan: str
	
	created_at: datetime
	updated_at: datetime
	activated_at: Optional[datetime]


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

class ChangeStatusRequest(BaseModel):
	"""
	Request to change business status.
	
	Status transitions follow the lifecycle:
	draft → pending → verified → live
	Any status can transition to suspended.
	"""
	
	model_config=ConfigDict(
		json_schema_extra={"example": {"new_status": "live", "reason": "Profile complete and verified"}})
	
	new_status: BusinessStatus=Field(...,
									 description="Target status. Valid transitions: draft→pending→verified→live, any→suspended")
	reason: Optional[str]=Field(None, description="Reason for status change (required for suspension)")


class ChangeStatusResponse(BaseModel):
	"""Response after status change."""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"business_id": "kumar_associates_mum_001", "previous_status": "verified", "new_status": "live",
					"changed_at": "2025-01-15T11:00:00Z",
					"message": "Business is live! Your AI assistant is now active."}})
	
	business_id: str
	previous_status: BusinessStatus
	new_status: BusinessStatus
	changed_at: datetime
	message: str


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

class ToolConfigRequest(BaseModel):
	"""
	Request to update tool configuration.
	
	Tools are organized in layers:
	- Universal: Available to all businesses
	- Domain: Based on business domain (legal, ca, consulting)
	- Subdomain: Based on subdomain (litigation, corporate, audit, etc.)
	- Custom: Business-specific additions
	"""
	
	model_config=ConfigDict(
		json_schema_extra={"example": {"enable_tools": ["custom_loyalty_program"], "disable_tools": ["wifi_info"]}})
	
	enable_tools: List[str]=Field(default_factory=list,
								  description="Tools to enable. Non-standard tools require custom-tool authoring to be enabled.")
	disable_tools: List[str]=Field(default_factory=list, description="Tools to disable (adds to disabled_tools)")


class ToolInfo(BaseModel):
	"""Information about a single tool."""
	
	name: str=Field(..., description="Tool identifier")
	description: str=Field(..., description="What the tool does")
	layer: str=Field(..., description="Tool layer: universal, domain, subdomain, or custom")
	enabled: bool=Field(..., description="Whether tool is currently enabled")


class ToolsResponse(BaseModel):
	"""Response containing tool configuration."""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"business_id": "kumar_associates_mum_001", "domain": "legal", "subdomain": "litigation",
					"available_tools": [
						{"name": "get_business_info", "description": "Get business location, hours, contact",
						 "layer": "universal", "enabled": True},
						{"name": "document_search", "description": "Search uploaded documents", "layer": "domain",
						 "enabled": True},
						{"name": "case_analysis", "description": "Analyze legal cases", "layer": "subdomain",
						 "enabled": True}], "custom_tools": [], "disabled_tools": [], "total_enabled": 3}})
	
	business_id: str
	domain: str
	subdomain: str
	
	available_tools: List[ToolInfo]
	custom_tools: List[str]
	disabled_tools: List[str]
	
	total_enabled: int


# ═══════════════════════════════════════════════════════════════════════════════
# CUSTOM TOOL CREATION
# ═══════════════════════════════════════════════════════════════════════════════

class CreateCustomToolRequest(BaseModel):
	"""
	Request to create a custom AI tool.

	The resulting tool document uses the EXACT same schema as system tools.
	Only `created_by` (user_id vs "system") and `business_id` differentiate them.
	"""
	
	model_config=ConfigDict(json_schema_extra={"example": {"name": "Document Compliance Checker",
		"description": "Analyze uploaded documents for compliance issues, missing information, and potential risks specific to your practice area.",
		"short_description": "Check document compliance", "category": "analysis",
		"tags": ["compliance", "review", "analysis"], "icon": "bar-chart",
		"usage_examples": ["Check if this document is compliant", "Find missing sections in this report"],
		"selection_hint": "Use when user asks about compliance checks, document review, or risk analysis.",
		"user_instruction": "Analyze the document for compliance issues, missing information, and potential risks specific to your practice area.",
		"system_prompt": "You are a senior professional with deep domain expertise.", "model": "gpt-4.1-mini",
		"temperature": 0.3, "max_tokens": 4000, "output_format_hint": "structured_report",
		"success_criteria": "A structured risk matrix with severity ratings per clause"}})
	
	name: str=Field(..., min_length=3, max_length=80, description="Display name for the tool")
	description: str=Field(..., min_length=20, max_length=500, description="Full description of what the tool does")
	short_description: str=Field(..., min_length=10, max_length=60, description="One-liner for card display")
	category: str=Field(..., description="Tool category: search, analysis, generation, lookup, or info")
	tags: List[str]=Field(default_factory=list, max_length=10, description="Keywords for discoverability (max 10)")
	icon: str=Field(default="", description="Icon identifier (defaults by category)")
	usage_examples: List[str]=Field(default_factory=list, description="Example queries (max 5)")
	selection_hint: str=Field(default="", description="When should the AI auto-select this tool?")
	user_instruction: str=Field(..., min_length=20, max_length=2000,
								description="Plain-language instruction for what the AI should do")
	similar_tools_note: str=Field(default="", max_length=300,
								  description="How this differs from similar tools")
	output_format_hint: str=Field(default="auto",
								  description="Expected output format: auto, structured_report, bullet_points, table, narrative")
	success_criteria: str=Field(default="", max_length=200,
								description="What a successful execution looks like")
	use_document_context: bool=Field(default=False,
										 description="Whether this tool should receive query-ranked uploaded document context when it runs")
	prompt_template: Optional[str]=Field(None, min_length=50,
										 description="The LLM prompt template. Use {query}, {evidence_chunks}, and {document_text} placeholders. Auto-assembled from user_instruction if not provided.")
	system_prompt: str=Field(default="", description="System prompt for LLM persona/expertise")
	model: str=Field(default="gpt-4.1-mini", description="LLM model to use")
	temperature: float=Field(default=0.3, ge=0.0, le=1.0, description="LLM temperature (0.0 = focused, 1.0 = creative)")
	max_tokens: int=Field(default=4000, ge=500, le=8000, description="Maximum response length in tokens")
	
	@field_validator("category")
	@classmethod
	def validate_category(cls, v: str) -> str:
		valid={"search", "analysis", "generation", "lookup", "info"}
		if v.lower() not in valid:
			raise ValueError(f"Category must be one of: {', '.join(sorted(valid))}")
		return v.lower()
	
	@field_validator("output_format_hint")
	@classmethod
	def validate_output_format(cls, v: str) -> str:
		valid={"auto", "structured_report", "bullet_points", "table", "narrative"}
		if v not in valid:
			raise ValueError(f"output_format_hint must be one of: {', '.join(sorted(valid))}")
		return v
	
	@field_validator("tags")
	@classmethod
	def validate_tags(cls, v: List[str]) -> List[str]:
		return [t.strip().lower() for t in v[:10] if t.strip()]
	
	@field_validator("usage_examples")
	@classmethod
	def validate_examples(cls, v: List[str]) -> List[str]:
		return [e.strip() for e in v[:5] if e.strip()]


class UpdateCustomToolRequest(BaseModel):
	"""
	Request to update a custom AI tool. All fields optional.
	Only provided fields are updated.
	"""
	
	name: Optional[str]=Field(None, min_length=3, max_length=80)
	description: Optional[str]=Field(None, min_length=20, max_length=500)
	short_description: Optional[str]=Field(None, min_length=10, max_length=60)
	category: Optional[str]=None
	tags: Optional[List[str]]=None
	icon: Optional[str]=None
	usage_examples: Optional[List[str]]=None
	selection_hint: Optional[str]=None
	user_instruction: Optional[str]=Field(None, min_length=20, max_length=2000)
	similar_tools_note: Optional[str]=Field(None, max_length=300)
	output_format_hint: Optional[str]=None
	success_criteria: Optional[str]=Field(None, max_length=200)
	use_document_context: Optional[bool]=None
	prompt_template: Optional[str]=Field(None, min_length=50)
	system_prompt: Optional[str]=None
	model: Optional[str]=None
	temperature: Optional[float]=Field(None, ge=0.0, le=1.0)
	max_tokens: Optional[int]=Field(None, ge=500, le=8000)
	
	@field_validator("category")
	@classmethod
	def validate_category(cls, v: Optional[str]) -> Optional[str]:
		if v is None:
			return v
		valid={"search", "analysis", "generation", "lookup", "info"}
		if v.lower() not in valid:
			raise ValueError(f"Category must be one of: {', '.join(sorted(valid))}")
		return v.lower()
	
	@field_validator("output_format_hint")
	@classmethod
	def validate_output_format(cls, v: Optional[str]) -> Optional[str]:
		if v is None:
			return v
		valid={"auto", "structured_report", "bullet_points", "table", "narrative"}
		if v not in valid:
			raise ValueError(f"output_format_hint must be one of: {', '.join(sorted(valid))}")
		return v


# ═══════════════════════════════════════════════════════════════════════════════
# COMMON RESPONSES
# ═══════════════════════════════════════════════════════════════════════════════

class ErrorResponse(BaseModel):
	"""Standard error response."""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"error": "validation_error", "message": "Invalid phone number format",
					"details": {"field": "phone", "value": "12345"}}})
	
	error: str=Field(..., description="Error type (e.g., validation_error, not_found, unauthorized)")
	message: str=Field(..., description="Human-readable error message")
	details: Optional[Dict[str, Any]]=Field(None, description="Additional error details")


class HealthResponse(BaseModel):
	"""Health check response."""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"status": "healthy", "service": "business-service", "version": "1.0.0",
					"timestamp": "2025-01-15T10:30:00Z"}})
	
	status: str=Field(default="healthy", description="Service health status")
	service: str=Field(default="business-service", description="Service name")
	version: str=Field(default="1.0.0", description="Service version")
	timestamp: datetime=Field(default_factory=lambda: datetime.now(timezone.utc),
							  description="Current server timestamp")


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS LIST & SEARCH
# ═══════════════════════════════════════════════════════════════════════════════

class BusinessListItem(BaseModel):
	"""Simplified business info for list view."""
	
	business_id: str
	business_name: str
	category: str
	domain: str
	subdomain: str
	city: str
	area: str
	phone: str
	status: BusinessStatus
	created_at: datetime


class ListBusinessesResponse(BaseModel):
	"""Response for business list endpoint."""
	
	model_config=ConfigDict(json_schema_extra={"example": {"items": [
		{"business_id": "kumar_associates_mum_001", "business_name": "Kumar & Associates", "category": "litigation",
		 "domain": "legal", "subdomain": "litigation", "city": "Mumbai", "area": "Andheri West",
		 "phone": "+919876543210", "status": "live", "created_at": "2025-01-01T10:00:00Z"}], "total": 100, "page": 1,
		"page_size": 10, "total_pages": 10}})
	
	items: List[BusinessListItem]
	total: int=Field(..., description="Total number of businesses matching filters")
	page: int=Field(..., description="Current page number")
	page_size: int=Field(..., description="Items per page")
	total_pages: int=Field(..., description="Total number of pages")


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS STATISTICS
# ═══════════════════════════════════════════════════════════════════════════════

class BusinessStatsResponse(BaseModel):
	"""Response for business statistics endpoint."""
	
	model_config=ConfigDict(json_schema_extra={"example": {"total_businesses": 24,
														   "by_status": {"draft": 2, "pending": 3, "verified": 5,
																		 "live": 18, "suspended": 1},
														   "by_domain": {"legal": 15, "ca": 5, "consulting": 3,
																		 "other": 1},
														   "recent_registrations": {"today": 2, "this_week": 8,
																					"this_month": 15}}})
	
	total_businesses: int
	by_status: Dict[str, int]
	by_domain: Dict[str, int]
	recent_registrations: Dict[str, int]


# ═══════════════════════════════════════════════════════════════════════════════
# PHONE LOOKUP
# ═══════════════════════════════════════════════════════════════════════════════

class PhoneLookupResponse(BaseModel):
	"""Response for phone number lookup."""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"found": True, "business_id": "kumar_associates_mum_001", "business_name": "Kumar & Associates",
					"status": "live"}})
	
	found: bool=Field(..., description="Whether a business was found")
	business_id: Optional[str]=Field(None, description="Business ID if found")
	business_name: Optional[str]=Field(None, description="Business name if found")
	status: Optional[BusinessStatus]=Field(None, description="Business status if found")


# ═══════════════════════════════════════════════════════════════════════════════
# ENRICHMENT
# ═══════════════════════════════════════════════════════════════════════════════

class EnrichmentDataResponse(BaseModel):
	"""
	Response containing enrichment status and AI-generated data.
	
	Contract Version: 1.0.0 (2025-12-31)
	"""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"status": "completed", "started_at": "2025-01-15T10:30:00Z", "completed_at": "2025-01-15T10:35:00Z",
					"progress": {"website_crawl": {"status": "completed"}, "google_parse": {"status": "completed"},
								 "document_parse": {"status": "skipped"}, "ai_generation": {"status": "completed"}},
					"ai_data": {
						"description": "Elysium Studio Suites in Madhapur offers comfortable studio apartments...",
						"tagline": "Your home away from home",
						"hours": {"monday": {"open": "00:00", "close": "23:59", "is_closed": False}}, "services": [
							{"name": "Studio Suite", "description": "Spacious studio", "price": 2500,
							 "price_unit": "per night", "category": "Rooms"}], "products": None,
						"faqs": [{"question": "What is check-in time?", "answer": "Check-in is at 2 PM."}],
						"reviews": {"rating": 4.3, "total_count": 89, "highlights": ["Clean Rooms", "Great Location"]},
						"photos": [{"url": "https://...", "caption": "Lobby", "source": "google"}],
						"amenities": ["Free WiFi", "Parking", "AC"], "payment_methods": ["Cash", "Card", "UPI"],
						"policies": [{"title": "Cancellation", "description": "Free cancellation up to 24 hours..."}],
						"social_links": {"instagram": "https://instagram.com/elysiumsuites"},
						"highlights": ["5 minutes from HITEC City", "Long-stay discounts"]}, "sources": {
				"website": {"url": "https://example.com", "pages_crawled": 5, "crawled_at": "2025-01-15T10:31:00Z"},
				"google": {"url": "https://google.com/...", "parsed_at": "2025-01-15T10:32:00Z"}}}})
	
	status: str=Field(..., description="Enrichment status: pending, in_progress, completed, failed")
	started_at: Optional[datetime]=Field(None, description="When enrichment started")
	completed_at: Optional[datetime]=Field(None, description="When enrichment completed")
	error: Optional[str]=Field(None, description="Error message if failed")
	progress: Optional[Dict[str, Dict[str, str]]]=Field(None,
														description="Progress of individual tasks with status objects")
	ai_data: Optional[Dict[str, Any]]=Field(None, description="AI-generated business data (contract v1.0.0)")
	sources: Optional[Dict[str, Any]]=Field(None, description="Data source information")


class SubmitEnrichmentRequest(BaseModel):
	"""
	Request to submit user-reviewed enrichment data.
	
	Contract Version: 1.0.0 (2025-12-31)
	All fields are optional - only provided fields will be saved.
	"""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"description": "Elysium Studio Suites in Madhapur offers comfortable studio apartments...",
					"tagline": "Your home away from home",
					"hours": {"monday": {"open": "00:00", "close": "23:59", "is_closed": False},
							  "tuesday": {"open": "00:00", "close": "23:59", "is_closed": False}}, "services": [
				{"name": "Studio Suite", "description": "Spacious studio", "price": 2500, "price_unit": "per night",
				 "category": "Rooms"}], "products": [],
					"faqs": [{"question": "What is check-in time?", "answer": "Check-in is at 2 PM."}],
					"amenities": ["Free WiFi", "Parking", "AC"], "payment_methods": ["Cash", "Card", "UPI"],
					"policies": [{"title": "Cancellation", "description": "Free cancellation up to 24 hours..."}],
					"highlights": ["5 minutes from HITEC City", "Long-stay discounts"]}})
	
	# Core info
	description: Optional[str]=Field(None, description="Business description (2-3 sentences)")
	tagline: Optional[str]=Field(None, description="Short catchy tagline")
	
	# Operating hours
	hours: Optional[Dict[str, Any]]=Field(None, description="Operating hours by day")
	
	# Services & Products
	services: Optional[List[Dict[str, Any]]]=Field(default_factory=list, description="Services offered")
	products: Optional[List[Dict[str, Any]]]=Field(default_factory=list, description="Products sold")
	menu_items: Optional[List[Dict[str, Any]]]=Field(default_factory=list,
													 description="Menu items (legacy, use products)")
	
	# FAQs
	faqs: Optional[List[Dict[str, Any]]]=Field(default_factory=list, description="FAQs")
	
	# Photos (read-only, but can be submitted)
	photos: Optional[List[Dict[str, Any]]]=Field(default_factory=list, description="Photo URLs")
	
	# Amenities & Payment
	amenities: Optional[List[str]]=Field(default_factory=list, description="Amenities/facilities")
	payment_methods: Optional[List[str]]=Field(default_factory=list, description="Accepted payment methods")
	
	# Policies
	policies: Optional[List[Dict[str, Any]]]=Field(default_factory=list, description="Business policies")
	
	# Highlights
	highlights: Optional[List[str]]=Field(default_factory=list, description="Business highlights/USPs")


class SubmitEnrichmentResponse(BaseModel):
	"""Response after submitting enrichment data."""
	
	model_config=ConfigDict(json_schema_extra={"example": {"success": True, "message": "Profile verified successfully",
														   "data": {"business_id": "kumar_associates_mum_001",
																	"status": "verified",
																	"verified_at": "2025-01-15T11:00:00Z"}}})
	
	success: bool
	message: str
	data: Optional[Dict[str, Any]]=None


class GoLiveResponse(BaseModel):
	"""Response after activating a business."""
	
	model_config=ConfigDict(json_schema_extra={"example": {"success": True, "message": "Your business is now live!",
														   "data": {"business_id": "kumar_associates_mum_001",
																	"status": "live",
																	"activated_at": "2025-01-15T11:05:00Z"}}})
	
	success: bool
	message: str
	data: Optional[Dict[str, Any]]=None


class RegisterWithEnrichmentRequest(BaseModel):
	"""
	Extended registration request with enrichment data sources.
	
	Includes website URL, Google Business URL, and optional document uploads.
	"""
	
	model_config=ConfigDict(json_schema_extra={
		"example": {"business_name": "Sharma & Associates CA Firm", "domain": "ca", "subdomain": "audit",
					"category": "audit", "city": "Hyderabad", "area": "Madhapur", "address": "Plot 123, Hitech City",
					"phone": "+919876543210", "owner_name": "CA Sharma", "owner_email": "info@sharmaca.in",
					"website_url": "https://sharmaca.in",
					"google_business_url": "https://google.com/search?q=sharma+ca+firm+madhapur"}})
	
	# Basic Info
	business_name: str=Field(..., min_length=2, max_length=100)
	domain: str=Field(..., description="Business domain")
	subdomain: str=Field(..., description="Business subdomain")
	category: str=Field(..., description="Business category")
	city: str=Field(..., min_length=2)
	area: str=Field(..., min_length=2)
	address: Optional[str]=Field(None, description="Full street address")
	
	# Data Sources (for enrichment)
	website_url: str=Field(..., description="Business website URL (required for enrichment)")
	google_business_url: Optional[str]=Field(None, description="Google Business URL")
	
	# Contact
	phone: str=Field(..., description="Phone number with country code")
	email: Optional[str]=Field(None, description="Business email")
	owner_name: str=Field(..., min_length=2)
	owner_email: Optional[str]=Field(None)
	
	@field_validator("phone")
	@classmethod
	def validate_phone(cls, v: str) -> str:
		"""Validate and normalize phone number."""
		cleaned=re.sub(r"[\s\-\(\)]", "", v)
		
		if not cleaned.startswith("+"):
			if cleaned.startswith("91") and len(cleaned)==12:
				cleaned="+" + cleaned
			elif len(cleaned)==10:
				cleaned="+91" + cleaned
			else:
				raise ValueError("Invalid phone number format")
		
		if not re.match(r"^\+\d{10,15}$", cleaned):
			raise ValueError("Phone number must be 10-15 digits with country code")
		
		return cleaned
