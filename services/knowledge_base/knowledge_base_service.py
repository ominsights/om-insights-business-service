"""
Knowledge Base Service
======================

Business logic for Knowledge Base entry management.

KB entries are reusable reference material (templates, style guides,
instructions, preferences) that shape AI outputs. They are NOT regular
documents — they are applied to context, not searched via vector similarity.

Architecture:
  Route → Service (this) → KnowledgeBaseRepository → MongoDB

Design Decisions:
  - Current contract: all KB content is stored inline in MongoDB
  - Large-content safety is enforced by token cap before persistence
  - Token counts are pre-computed via tiktoken for budget allocation
  - Content hash (SHA-256) for dedup/change detection
  - Max 50 entries per business (configurable) to prevent abuse
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from shared_layer.logging import StructuredLogger

from repositories.knowledge_base import KnowledgeBaseRepository
from services.billing_entitlements.ports import ResourceCounterPort
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.knowledge_base.content import MAX_ENTRIES_PER_BUSINESS, build_content_update, build_entry_doc
from services.knowledge_base.responses import doc_to_response
from services.knowledge_base.side_effects import KnowledgeBaseSideEffectsMixin

logger = StructuredLogger.get_logger("business-service")


class KnowledgeBaseService(KnowledgeBaseSideEffectsMixin):
    """Business logic for KB entry CRUD and resolution."""

    def __init__(
        self,
        repo: KnowledgeBaseRepository,
        settings: Any = None,
        max_entries: int = MAX_ENTRIES_PER_BUSINESS,
        context_engine_adapter=None,
        resource_counter_service: ResourceCounterPort | None = None,
    ):
        self._repo = repo
        self._settings = settings
        self._max_entries = max_entries
        self._context_engine_adapter = context_engine_adapter
        self._resource_counter_service = resource_counter_service

    # ══════════════════════════════════════════════════════════════════════
    # CREATE
    # ══════════════════════════════════════════════════════════════════════

    def create_entry(
        self,
        business_id: str,
        user_id: str,
        data: dict,
    ) -> dict:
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
        count = self._repo.count_by_business(business_id)
        if count >= self._max_entries:
            raise ValueError(
                f"Knowledge base limit reached ({self._max_entries} entries). Delete unused entries to add new ones."
            )

        # Compute content hash for dedup
        doc = build_entry_doc(business_id=business_id, user_id=user_id, data=data)

        # Check for duplicate content
        existing = self._repo.find_by_content_hash(business_id, doc["content_hash"])
        if existing:
            raise ValueError(
                f"An entry with identical content already exists: "
                f"'{existing.get('title', 'Untitled')}' (ID: {existing.get('entry_id')})"
            )

        self._repo.insert(doc)
        self._record_kb_delta(
            business_id=business_id,
            entry_id=doc["entry_id"],
            delta=1,
            source="kb_entry_create",
        )

        logger.info(
            "KB entry created",
            component="KnowledgeBaseService",
            operation="create_entry",
            business_id=business_id,
            entry_id=doc["entry_id"],
            entry_type=doc["entry_type"],
            scope=doc["scope"],
            token_count=doc["token_count"],
        )

        self._invalidate_context_cache(business_id)
        return doc_to_response(doc)

    # ══════════════════════════════════════════════════════════════════════
    # READ
    # ══════════════════════════════════════════════════════════════════════

    def get_entry(self, entry_id: str, business_id: str) -> Optional[dict]:
        """Get a single KB entry with ownership check."""
        doc = self._repo.find_by_id(entry_id, business_id)
        if not doc:
            return None
        return doc_to_response(doc, include_content=True)

    def list_entries(
        self,
        business_id: str,
        entry_type: Optional[str] = None,
        scope: Optional[str] = None,
        is_active: Optional[bool] = None,  # Deprecated, map to status
        status: Optional[str] = None,
        tags: Optional[List[str]] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "updated_at",
        sort_order: str = "desc",
    ) -> dict:
        """List KB entries with filtering and pagination."""
        result = self._repo.find_by_business(
            business_id=business_id,
            entry_type=entry_type,
            scope=scope,
            is_active=is_active if status is None else (status == "active"),
            tags=tags,
            search=search,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order,
        )

        return {
            "items": [doc_to_response(doc) for doc in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
            "total_pages": result["total_pages"],
        }

    def get_stats(self, business_id: str) -> dict:
        """Get usage statistics."""
        return self._repo.get_stats(business_id)

    # ══════════════════════════════════════════════════════════════════════
    # UPDATE
    # ══════════════════════════════════════════════════════════════════════

    def update_entry(
        self,
        entry_id: str,
        business_id: str,
        data: dict,
    ) -> Optional[dict]:
        """
        Update a KB entry. Only provided (non-None) fields are updated.
        Returns updated entry or None if not found.
        """
        existing = self._repo.find_by_id(entry_id, business_id)
        if not existing:
            return None

        update_fields: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc)}

        # Simple field updates
        for field in [
            "title",
            "description",
            "scope",
            "scope_ref",
            "priority",
            "auto_apply",
            "applicable_tools",
            "tags",
            "content_format",
            "status",
        ]:
            if field in data and data[field] is not None:
                update_fields[field] = data[field]

        # Content update (triggers version bump + hash recomputation)
        if "content" in data and data["content"] is not None:
            new_content = data["content"]
            update_fields.update(build_content_update(existing, new_content))

        self._repo.update_fields(entry_id, business_id, update_fields)

        logger.info(
            "KB entry updated",
            component="KnowledgeBaseService",
            operation="update_entry",
            business_id=business_id,
            entry_id=entry_id,
            updated_fields=list(update_fields.keys()),
        )

        self._invalidate_context_cache(business_id)
        return self.get_entry(entry_id, business_id)

    # ══════════════════════════════════════════════════════════════════════
    # TOGGLE & DELETE
    # ══════════════════════════════════════════════════════════════════════

    def update_status(self, entry_id: str, business_id: str, status: str) -> Optional[dict]:
        """Update a KB entry's lifecycle status. Returns updated entry."""
        existing = self._repo.find_by_id(entry_id, business_id)
        if not existing:
            return None

        self._repo.update_fields(
            entry_id,
            business_id,
            {
                "status": status,
                "updated_at": datetime.now(timezone.utc),
            },
        )

        logger.info(
            "KB entry status updated",
            component="KnowledgeBaseService",
            operation="update_status",
            business_id=business_id,
            entry_id=entry_id,
            status=status,
        )

        if existing.get("status") == "active" or status == "active":
            self._record_kb_transition(
                business_id=business_id,
                entry_id=entry_id,
                before=existing.get("status"),
                after=status,
                source="kb_entry_status_update",
            )
            self._invalidate_context_cache(business_id)

        return self.get_entry(entry_id, business_id)

    def toggle_entry(self, entry_id: str, business_id: str) -> Optional[dict]:
        """Toggle a KB entry between active and inactive. Returns updated entry."""
        existing = self._repo.find_by_id(entry_id, business_id)
        if not existing:
            return None

        is_currently_active = existing.get("is_active", existing.get("status") == "active")
        new_active = not is_currently_active
        new_status = "active" if new_active else "archived"
        update_fields = {
            "is_active": new_active,
            "status": new_status,
            "updated_at": datetime.now(timezone.utc),
        }
        if new_active:
            update_fields["disabled_by_plan"] = False

        self._repo.update_fields(entry_id, business_id, update_fields)
        self._record_kb_delta(
            business_id=business_id,
            entry_id=entry_id,
            delta=1 if new_active else -1,
            source="kb_entry_toggle",
        )

        self._invalidate_context_cache(business_id)

        logger.info(
            "KB entry toggled",
            component="KnowledgeBaseService",
            operation="toggle_entry",
            business_id=business_id,
            entry_id=entry_id,
            is_active=new_active,
        )

        return self.get_entry(entry_id, business_id)

    def delete_entry(self, entry_id: str, business_id: str) -> bool:
        """Delete a KB entry. Returns True if deleted."""
        existing = self._repo.find_by_id(entry_id, business_id)
        deleted = self._repo.delete(entry_id, business_id)
        if deleted:
            if (existing or {}).get("status") == "active" and (existing or {}).get("is_active") is not False:
                self._record_kb_delta(
                    business_id=business_id,
                    entry_id=entry_id,
                    delta=-1,
                    source="kb_entry_delete",
                )
            logger.info(
                "KB entry deleted",
                component="KnowledgeBaseService",
                operation="delete_entry",
                business_id=business_id,
                entry_id=entry_id,
            )
            self._invalidate_context_cache(business_id)
        return deleted

    # ══════════════════════════════════════════════════════════════════════
    # RESOLVE (for Context Engine)
    # ══════════════════════════════════════════════════════════════════════

    def resolve_for_context(
        self,
        business_id: str,
        domain: Optional[str] = None,
        subdomain: Optional[str] = None,
        project_id: Optional[str] = None,
        document_id: Optional[str] = None,
        active_tools: Optional[List[str]] = None,
        token_budget: int = 2000,
        entry_ids: Optional[List[str]] = None,
        auto_apply_only: bool = False,
        entry_types: Optional[List[Any]] = None,
        max_entries: int = 8,
    ) -> dict:
        """
        Resolve applicable KB entries for a given context.

        This is the primary method called by the Context Engine during
        the pre-LLM phase. Returns entries within the token budget,
        ready for prompt injection.

        Returns:
                Dict with entries, total_tokens, entries_available, entries_returned
        """
        clean_entry_ids = [str(entry_id).strip() for entry_id in (entry_ids or []) if str(entry_id).strip()]
        clean_entry_types = [getattr(entry_type, "value", entry_type) for entry_type in (entry_types or [])]
        entry_cap = max(1, min(int(max_entries or 8), 8))

        if clean_entry_ids:
            # Explicit user selections are the strongest signal. They are still
            # tenant-scoped and active-only, but are not reduced to ambient types.
            all_entries = self._repo.find_active_by_ids(business_id=business_id, entry_ids=clean_entry_ids)
        else:
            all_entries = self._repo.find_active_for_context(
                business_id=business_id,
                domain=domain,
                subdomain=subdomain,
                project_id=project_id,
                document_id=document_id,
                active_tools=active_tools,
                auto_apply_only=auto_apply_only,
                entry_types=clean_entry_types,
            )

        entries_available = len(all_entries)

        # Budget-constrained entry selection (greedy, entries already sorted)
        selected = []
        total_tokens = 0
        max_per_entry = 1000  # Hard cap per single entry

        for entry in all_entries:
            entry_tokens = entry.get("token_count", 0)
            if entry_tokens > max_per_entry:
                entry_tokens = max_per_entry  # Will truncate content

            if total_tokens + entry_tokens > token_budget:
                break  # Budget exhausted

            if len(selected) >= entry_cap:
                break  # Max entries cap

            # Build resolved entry with content. KB storage is inline-only today,
            # so services never fetch prompt content from object storage.
            content = entry.get("content_inline", "")

            # Truncate if needed
            if entry_tokens > max_per_entry and content:
                # Rough truncation by chars (4 chars ≈ 1 token)
                max_chars = max_per_entry * 4
                content = content[:max_chars] + "\n[...truncated]"

            selected.append(
                {
                    "entry_id": entry.get("entry_id"),
                    "entry_type": entry.get("entry_type"),
                    "title": entry.get("title"),
                    "content": content,
                    "token_count": min(entry_tokens, max_per_entry),
                    "priority": entry.get("priority", 50),
                    "scope": entry.get("scope"),
                    "scope_ref": entry.get("scope_ref"),
                    "auto_apply": entry.get("auto_apply", False),
                }
            )

            total_tokens += min(entry_tokens, max_per_entry)

        return {
            "entries": selected,
            "total_tokens": total_tokens,
            "entries_available": entries_available,
            "entries_returned": len(selected),
        }

    def track_usage(self, business_id: str, entry_ids: List[str]) -> None:
        """Track usage of KB entries. Fire-and-forget."""
        self._repo.bulk_increment_usage(business_id, entry_ids)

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
        if not self._context_engine_adapter:
            raise ValueError("Style extraction service is temporarily unavailable")
        try:
            return self._context_engine_adapter.extract_style(document_text, document_title)
        except ContextEngineTimeoutError:
            raise ValueError("Style extraction timed out. Try with a shorter document.")
        except ContextEngineUnavailableError:
            raise ValueError("Style extraction service is temporarily unavailable")
        except ContextEngineAdapterError:
            raise ValueError("Style extraction service returned an error")

    # ══════════════════════════════════════════════════════════════════════
    # HELPERS
    # ══════════════════════════════════════════════════════════════════════
