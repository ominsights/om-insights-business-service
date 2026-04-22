"""
Knowledge Base Service
======================

Business logic for Knowledge Base entry management.

KB entries are reusable reference material (templates, style guides,
instructions, preferences) that shape AI outputs. They are NOT regular
documents — they are applied to context, not searched via vector similarity.

Architecture:
  Route → Service (this) → KnowledgeBaseRepository → MongoDB
                         → DocumentService (for S3 content storage)

Design Decisions:
  - Content ≤ 2000 chars: stored inline in MongoDB (content_inline)
  - Content > 2000 chars: stored in S3 (content_storage_key)
  - Token counts are pre-computed via tiktoken for budget allocation
  - Content hash (SHA-256) for dedup/change detection
  - Max 50 entries per business (configurable) to prevent abuse
"""

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from repositories.knowledge_base_repository import KnowledgeBaseRepository
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")

# Inline content threshold (chars). Above this → store in S3.
_INLINE_THRESHOLD=2000

# Max entries per business
_MAX_ENTRIES_PER_BUSINESS=50

# Max content preview length
_PREVIEW_LENGTH=200

# Protect against payload bombs disrupting the vector datastore
_MAX_TOKENS_PER_ENTRY=2500


def _estimate_tokens(text: str) -> int:
	"""
	Estimate token count from text.

	Uses the ~4 chars/token heuristic. For production, swap with tiktoken
	if the dependency is available.
	"""
	try:
		import tiktoken
		enc=tiktoken.encoding_for_model("gpt-4")
		return len(enc.encode(text))
	except ImportError:
		# Fallback: ~4 chars per token
		return max(1, len(text) // 4)


class KnowledgeBaseService:
	"""Business logic for KB entry CRUD and resolution."""
	
	def __init__(self, repo: KnowledgeBaseRepository, settings: Any = None,
			max_entries: int = _MAX_ENTRIES_PER_BUSINESS, ):
		self._repo=repo
		self._settings=settings
		self._max_entries=max_entries
	
	# ══════════════════════════════════════════════════════════════════════
	# CREATE
	# ══════════════════════════════════════════════════════════════════════
	
	def create_entry(self, business_id: str, user_id: str, data: dict, ) -> dict:
		"""
		Create a KB entry.

		Args:
			business_id: Owning business ID
			user_id: Creator's user ID
			data: CreateKBEntryRequest.model_dump()

		Returns:
			Created entry as dict

		Raises:
			ValueError: If limit exceeded or duplicate content
		"""
		# Enforce limit
		count=self._repo.count_by_business(business_id)
		if count >= self._max_entries:
			raise ValueError(f"Knowledge base limit reached ({self._max_entries} entries). "
							 f"Delete unused entries to add new ones.")
		
		content=data.get("content", "")
		
		# Compute content hash for dedup
		content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest()
		
		# Check for duplicate content
		existing=self._repo.find_by_content_hash(business_id, content_hash)
		if existing:
			raise ValueError(f"An entry with identical content already exists: "
							 f"'{existing.get('title', 'Untitled')}' (ID: {existing.get('entry_id')})")
		
		# Compute token count
		token_count=_estimate_tokens(content)
		if token_count > _MAX_TOKENS_PER_ENTRY:
			raise ValueError(f"Knowledge Base entry too large ({token_count} tokens). "
							 f"Limit is {_MAX_TOKENS_PER_ENTRY} tokens per entry to ensure AI stability.")
		
		# Generate entry ID
		entry_id=f"kb_{uuid.uuid4().hex[:12]}"
		
		now=datetime.now(timezone.utc)
		
		# Decide inline vs S3 storage
		if len(content) <= _INLINE_THRESHOLD:
			content_inline=content
			content_storage_key=None
		else:
			content_inline=None
			content_storage_key=f"kb/{business_id}/{entry_id}/content.md"
			# TODO: Upload content to S3 when S3 storage is enabled
			# For now, store inline regardless (local dev)
			content_inline=content
		
		# Content preview for list views
		content_preview=content[:_PREVIEW_LENGTH].strip()
		if len(content) > _PREVIEW_LENGTH:
			content_preview+="..."
		
		doc={"_id": entry_id, "entry_id": entry_id, "business_id": business_id,
			
			# Classification
			"entry_type": data.get("entry_type"), "title": data.get("title", "").strip(),
			"description": data.get("description", "").strip(),
			
			# Scope
			"scope": data.get("scope", "business"), "scope_ref": data.get("scope_ref"),
			
			# Content
			"content_inline": content_inline, "content_storage_key": content_storage_key, "content_hash": content_hash,
			"content_preview": content_preview, "token_count": token_count,
			"content_format": data.get("content_format", "markdown"),
			
			# Behavior & State
			"priority": data.get("priority", 50), "status": "active",
			# Text entries are active immediately (no processing needed)
			"is_active": True, "auto_apply": data.get("auto_apply", False),
			"applicable_tools": data.get("applicable_tools", []),
			
			# Metadata
			"tags": data.get("tags", []), "source_filename": data.get("source_filename"), "source_document_id": None,
			"mime_type": "text/markdown",
			
			# Lifecycle
			"created_at": now, "updated_at": now, "created_by": user_id, "version": 1,
			
			# Analytics
			"usage_count": 0, "last_used_at": None, }
		
		self._repo.insert(doc)
		
		logger.info("KB entry created", component="KnowledgeBaseService", operation="create_entry",
			business_id=business_id, entry_id=entry_id, entry_type=doc["entry_type"], scope=doc["scope"],
			token_count=token_count, )
		
		self._invalidate_context_cache(business_id)
		return self._doc_to_response(doc)
	
	# ══════════════════════════════════════════════════════════════════════
	# READ
	# ══════════════════════════════════════════════════════════════════════
	
	def get_entry(self, entry_id: str, business_id: str) -> Optional[dict]:
		"""Get a single KB entry with ownership check."""
		doc=self._repo.find_by_id(entry_id, business_id)
		if not doc:
			return None
		return self._doc_to_response(doc, include_content=True)
	
	def list_entries(self, business_id: str, entry_type: Optional[str] = None, scope: Optional[str] = None,
			is_active: Optional[bool] = None,  # Deprecated, map to status
			status: Optional[str] = None, tags: Optional[List[str]] = None, search: Optional[str] = None, page: int = 1,
			page_size: int = 20, sort_by: str = "updated_at", sort_order: str = "desc", ) -> dict:
		"""List KB entries with filtering and pagination."""
		result=self._repo.find_by_business(business_id=business_id, entry_type=entry_type, scope=scope,
			is_active=is_active if status is None else (status=="active"), tags=tags, search=search, page=page,
			page_size=page_size, sort_by=sort_by, sort_order=sort_order, )
		
		return {"items": [self._doc_to_response(doc) for doc in result["items"]], "total": result["total"],
			"page": result["page"], "page_size": result["page_size"], "total_pages": result["total_pages"], }
	
	def get_stats(self, business_id: str) -> dict:
		"""Get usage statistics."""
		return self._repo.get_stats(business_id)
	
	# ══════════════════════════════════════════════════════════════════════
	# UPDATE
	# ══════════════════════════════════════════════════════════════════════
	
	def update_entry(self, entry_id: str, business_id: str, data: dict, ) -> Optional[dict]:
		"""
		Update a KB entry. Only provided (non-None) fields are updated.
		Returns updated entry or None if not found.
		"""
		existing=self._repo.find_by_id(entry_id, business_id)
		if not existing:
			return None
		
		update_fields: Dict[str, Any]={"updated_at": datetime.now(timezone.utc)}
		
		# Simple field updates
		for field in ["title", "description", "scope", "scope_ref", "priority", "auto_apply", "applicable_tools",
					  "tags", "content_format", "status"]:
			if field in data and data[field] is not None:
				update_fields[field]=data[field]
		
		# Content update (triggers version bump + hash recomputation)
		if "content" in data and data["content"] is not None:
			new_content=data["content"]
			
			token_count=_estimate_tokens(new_content)
			if token_count > _MAX_TOKENS_PER_ENTRY:
				raise ValueError(f"Knowledge Base entry too large ({token_count} tokens). "
								 f"Limit is {_MAX_TOKENS_PER_ENTRY} tokens per entry to ensure AI stability.")
			
			update_fields["content_hash"]=hashlib.sha256(new_content.encode("utf-8")).hexdigest()
			update_fields["token_count"]=token_count
			update_fields["content_preview"]=new_content[:_PREVIEW_LENGTH].strip()
			if len(new_content) > _PREVIEW_LENGTH:
				update_fields["content_preview"]+="..."
			
			if len(new_content) <= _INLINE_THRESHOLD:
				update_fields["content_inline"]=new_content
			else:
				# TODO: Upload to S3 when S3 storage is enabled
				update_fields["content_inline"]=new_content
			
			update_fields["version"]=existing.get("version", 1) + 1
		
		self._repo.update_fields(entry_id, business_id, update_fields)
		
		logger.info("KB entry updated", component="KnowledgeBaseService", operation="update_entry",
			business_id=business_id, entry_id=entry_id, updated_fields=list(update_fields.keys()), )
		
		self._invalidate_context_cache(business_id)
		return self.get_entry(entry_id, business_id)
	
	# ══════════════════════════════════════════════════════════════════════
	# TOGGLE & DELETE
	# ══════════════════════════════════════════════════════════════════════
	
	def update_status(self, entry_id: str, business_id: str, status: str) -> Optional[dict]:
		"""Update a KB entry's lifecycle status. Returns updated entry."""
		existing=self._repo.find_by_id(entry_id, business_id)
		if not existing:
			return None
		
		self._repo.update_fields(entry_id, business_id, {"status": status, "updated_at": datetime.now(timezone.utc), })
		
		logger.info("KB entry status updated", component="KnowledgeBaseService", operation="update_status",
			business_id=business_id, entry_id=entry_id, status=status, )
		
		if existing.get("status")=="active" or status=="active":
			self._invalidate_context_cache(business_id)
		
		return self.get_entry(entry_id, business_id)
	
	def toggle_entry(self, entry_id: str, business_id: str) -> Optional[dict]:
		"""Toggle a KB entry between active and inactive. Returns updated entry."""
		existing=self._repo.find_by_id(entry_id, business_id)
		if not existing:
			return None
		
		is_currently_active=existing.get("is_active", existing.get("status")=="active")
		new_active=not is_currently_active
		new_status="active" if new_active else "archived"
		
		self._repo.update_fields(entry_id, business_id, {"is_active": new_active, "status": new_status,
			"updated_at": datetime.now(timezone.utc), })
		
		self._invalidate_context_cache(business_id)
		
		logger.info("KB entry toggled", component="KnowledgeBaseService", operation="toggle_entry",
			business_id=business_id, entry_id=entry_id, is_active=new_active, )
		
		return self.get_entry(entry_id, business_id)
	
	def delete_entry(self, entry_id: str, business_id: str) -> bool:
		"""Delete a KB entry. Returns True if deleted."""
		deleted=self._repo.delete(entry_id, business_id)
		if deleted:
			# TODO: Delete S3 content if content_storage_key exists
			logger.info("KB entry deleted", component="KnowledgeBaseService", operation="delete_entry",
				business_id=business_id, entry_id=entry_id, )
			self._invalidate_context_cache(business_id)
		return deleted
	
	# ══════════════════════════════════════════════════════════════════════
	# RESOLVE (for Context Engine)
	# ══════════════════════════════════════════════════════════════════════
	
	def resolve_for_context(self, business_id: str, domain: Optional[str] = None, subdomain: Optional[str] = None,
			project_id: Optional[str] = None, document_id: Optional[str] = None,
			active_tools: Optional[List[str]] = None, token_budget: int = 2000,
			entry_ids: Optional[List[str]] = None, auto_apply_only: bool = False,
			entry_types: Optional[List[Any]] = None, max_entries: int = 8, ) -> dict:
		"""
		Resolve applicable KB entries for a given context.

		This is the primary method called by the Context Engine during
		the pre-LLM phase. Returns entries within the token budget,
		ready for prompt injection.

		Returns:
			Dict with entries, total_tokens, entries_available, entries_returned
		"""
		clean_entry_ids=[str(entry_id).strip() for entry_id in (entry_ids or []) if str(entry_id).strip()]
		clean_entry_types=[getattr(entry_type, "value", entry_type) for entry_type in (entry_types or [])]
		entry_cap=max(1, min(int(max_entries or 8), 8))

		if clean_entry_ids:
			# Explicit user selections are the strongest signal. They are still
			# tenant-scoped and active-only, but are not reduced to ambient types.
			all_entries=self._repo.find_active_by_ids(business_id=business_id, entry_ids=clean_entry_ids)
		else:
			all_entries=self._repo.find_active_for_context(business_id=business_id, domain=domain,
				subdomain=subdomain, project_id=project_id, document_id=document_id, active_tools=active_tools,
				auto_apply_only=auto_apply_only, entry_types=clean_entry_types, )
		
		entries_available=len(all_entries)
		
		# Budget-constrained entry selection (greedy, entries already sorted)
		selected=[]
		total_tokens=0
		max_per_entry=1000  # Hard cap per single entry
		
		for entry in all_entries:
			entry_tokens=entry.get("token_count", 0)
			if entry_tokens > max_per_entry:
				entry_tokens=max_per_entry  # Will truncate content
			
			if total_tokens + entry_tokens > token_budget:
				break  # Budget exhausted
			
			if len(selected) >= entry_cap:
				break  # Max entries cap
			
			# Build resolved entry with content
			content=entry.get("content_inline", "")
			if not content and entry.get("content_storage_key"):
				# TODO: Fetch from S3 when storage is enabled
				content=""
			
			# Truncate if needed
			if entry_tokens > max_per_entry and content:
				# Rough truncation by chars (4 chars ≈ 1 token)
				max_chars=max_per_entry * 4
				content=content[:max_chars] + "\n[...truncated]"
			
			selected.append(
				{"entry_id": entry.get("entry_id"), "entry_type": entry.get("entry_type"), "title": entry.get("title"),
					"content": content, "token_count": min(entry_tokens, max_per_entry),
					"priority": entry.get("priority", 50), "scope": entry.get("scope"),
					"scope_ref": entry.get("scope_ref"), "auto_apply": entry.get("auto_apply", False), })
			
			total_tokens+=min(entry_tokens, max_per_entry)
		
		return {"entries": selected, "total_tokens": total_tokens, "entries_available": entries_available,
			"entries_returned": len(selected), }
	
	def track_usage(self, entry_ids: List[str]) -> None:
		"""Track usage of KB entries. Fire-and-forget."""
		self._repo.bulk_increment_usage(entry_ids)
	
	# ══════════════════════════════════════════════════════════════════════
	# STYLE EXTRACTION (proxy to Context Engine)
	# ══════════════════════════════════════════════════════════════════════
	
	def extract_style(self, document_text: str, document_title: str = "Uploaded Document") -> dict:
		"""
		Proxy style extraction to Context Engine's StyleExtractor.

		Args:
			document_text: Document text to analyze (100-50000 chars)
			document_title: Title of the source document

		Returns:
			Dict with 'entries' list of extracted style rules

		Raises:
			ValueError: On timeout, connection error, or CE failure
		"""
		try:
			import httpx
			url=f"{self._settings.context_engine_url}/v1/context-engine/extract-style"
			response=httpx.post(url, json={
				"document_text": document_text,
				"document_title": document_title,
			}, headers=self._settings.context_engine_auth_headers,
				timeout=65.0)  # 65s > CE's 60s StyleExtractor timeout
			
			if response.status_code == 200:
				data=response.json()
				return data.get("data", {"entries": []})
			else:
				raise ValueError("Style extraction service returned an error")
		except httpx.TimeoutException:
			raise ValueError("Style extraction timed out. Try with a shorter document.")
		except httpx.ConnectError:
			raise ValueError("Style extraction service is temporarily unavailable")
	
	# ══════════════════════════════════════════════════════════════════════
	# HELPERS
	# ══════════════════════════════════════════════════════════════════════
	
	@staticmethod
	def _doc_to_response(doc: dict, include_content: bool = False) -> dict:
		"""Convert MongoDB document to API response dict."""
		response={"entry_id": doc.get("entry_id", str(doc.get("_id", ""))), "business_id": doc.get("business_id", ""),
			"entry_type": doc.get("entry_type", ""), "title": doc.get("title", ""),
			"description": doc.get("description", ""), "scope": doc.get("scope", "business"),
			"scope_ref": doc.get("scope_ref"), "content_preview": doc.get("content_preview", ""),
			"token_count": doc.get("token_count", 0), "content_format": doc.get("content_format", "markdown"),
			"priority": doc.get("priority", 50), "is_active": doc.get("is_active", True),
			"auto_apply": doc.get("auto_apply", True), "applicable_tools": doc.get("applicable_tools", []),
			"tags": doc.get("tags", []), "source_filename": doc.get("source_filename"),
			"version": doc.get("version", 1), "usage_count": doc.get("usage_count", 0),
			"last_used_at": doc.get("last_used_at"), "created_at": doc.get("created_at"),
			"updated_at": doc.get("updated_at"), "created_by": doc.get("created_by"), }
		
		# Include full content only when requested (single entry view)
		if include_content:
			response["content"]=doc.get("content_inline", "")
		
		return response
	
	def _invalidate_context_cache(self, business_id: str) -> None:
		"""
		Notify Context Engine to clear cached answers for this business.
		If KB entries change, prior exact/semantic cache hits might ignore them.
		"""
		if not self._settings or not hasattr(self._settings, "context_engine_url"):
			logger.warning("Skipping cache invalidation — settings/context_engine_url missing.")
			return
		
		try:
			import httpx
			url=f"{self._settings.context_engine_url}/v1/context-engine/cache/{business_id}"
			with httpx.Client(timeout=2.0) as client:
				resp=client.delete(url, headers=self._settings.context_engine_auth_headers)
			if resp.status_code==200:
				logger.info("Context cache invalidated (KB update)", component="KnowledgeBaseService",
							operation="invalidate_context_cache", business_id=business_id)
			else:
				logger.warning("Context cache invalidation returned non-200", component="KnowledgeBaseService",
							   operation="invalidate_context_cache", business_id=business_id,
							   status_code=resp.status_code)
		except Exception as e:
			logger.warning("Context cache invalidation failed (non-fatal)", component="KnowledgeBaseService",
						   operation="invalidate_context_cache", business_id=business_id, error=str(e))
