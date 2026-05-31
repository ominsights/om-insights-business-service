"""Document-link persistence helpers for legal matters.

`linked_document_links` is the storage source of truth because role/context is
what source-ledger and brief-refresh logic need. `linked_document_ids` is a
response convenience derived by the matter serializer.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument

from models.verticals.legal import LegalMatterDocumentLink, LegalMatterDocumentRole


class LegalMatterDocumentLinkMixin:
    """Owns matter-to-document link storage and legacy link normalization."""

    def link_documents(
        self,
        business_id: str,
        matter_id: str,
        linked_documents: list[LegalMatterDocumentLink],
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        document_links = self._normalize_document_links(linked_documents)
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {
                "$set": {
                    "linked_document_links": document_links,
                    "updated_at": datetime.now(timezone.utc),
                },
                "$unset": {"linked_document_ids": ""},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def append_document_link(
        self,
        business_id: str,
        matter_id: str,
        link: LegalMatterDocumentLink,
    ) -> dict[str, Any] | None:
        """Add one matter document link idempotently while preserving existing roles."""
        self._ensure_indexes()

        current = self.collection.find_one({"business_id": business_id, "matter_id": matter_id, "is_active": True})
        if not current:
            return None

        links = self._document_links_for_response(current)
        if not any(item.get("document_id") == link.document_id for item in links):
            role = link.role.value if isinstance(link.role, LegalMatterDocumentRole) else str(link.role)
            links.append(
                {
                    "document_id": link.document_id,
                    "role": role or LegalMatterDocumentRole.other.value,
                }
            )
        return self.link_documents(
            business_id,
            matter_id,
            [LegalMatterDocumentLink(**item) for item in links],
        )

    def _default_document_links(self, document_ids: list[str] | None) -> list[dict[str, str]]:
        return [
            {"document_id": document_id, "role": LegalMatterDocumentRole.other.value}
            for document_id in list(dict.fromkeys(document_ids or []))
        ]

    def _normalize_document_links(
        self,
        linked_documents: list[LegalMatterDocumentLink],
    ) -> list[dict[str, str]]:
        seen: set[str] = set()
        links: list[dict[str, str]] = []
        for link in linked_documents:
            document_id = link.document_id.strip()
            if not document_id or document_id in seen:
                continue
            seen.add(document_id)
            role = link.role.value if isinstance(link.role, LegalMatterDocumentRole) else str(link.role)
            links.append(
                {
                    "document_id": document_id,
                    "role": role or LegalMatterDocumentRole.other.value,
                }
            )
        return links

    def _preserve_document_roles(
        self,
        current: dict[str, Any],
        document_ids: list[str],
    ) -> list[dict[str, str]]:
        current_roles = {
            link.get("document_id"): link.get("role") or LegalMatterDocumentRole.other.value
            for link in current.get("linked_document_links") or []
            if link.get("document_id")
        }
        return [
            {
                "document_id": document_id,
                "role": current_roles.get(document_id, LegalMatterDocumentRole.other.value),
            }
            for document_id in list(dict.fromkeys(document_ids or []))
        ]

    def _document_links_for_response(self, matter: dict[str, Any]) -> list[dict[str, str]]:
        links = matter.get("linked_document_links") or []
        if links:
            return self._normalize_legacy_document_links(links)
        return self._default_document_links(matter.get("linked_document_ids") or [])

    def _normalize_legacy_document_links(self, links: list[dict[str, Any]]) -> list[dict[str, str]]:
        seen: set[str] = set()
        normalized: list[dict[str, str]] = []
        allowed_roles = {role.value for role in LegalMatterDocumentRole}
        for link in links:
            document_id = str(link.get("document_id") or "").strip()
            if not document_id or document_id in seen:
                continue
            seen.add(document_id)
            role = str(link.get("role") or LegalMatterDocumentRole.other.value)
            normalized.append(
                {
                    "document_id": document_id,
                    "role": (role if role in allowed_roles else LegalMatterDocumentRole.other.value),
                }
            )
        return normalized
