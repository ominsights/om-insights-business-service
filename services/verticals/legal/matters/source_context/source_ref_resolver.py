"""Resolve Legal matter source refs into UI-safe source targets."""

from __future__ import annotations

from typing import Any


class MatterSourceRefResolver:
    """Validates and resolves canonical Legal matter source refs."""

    SUPPORTED_TYPES = {
        "uploaded_document",
        "lawyer_note",
        "court_snapshot",
        "indian_kanoon_authority",
    }

    def __init__(
        self,
        *,
        documents_by_id: dict[str, dict[str, Any]] | None = None,
        allowed_refs: list[dict[str, Any] | str] | None = None,
    ):
        self.documents_by_id = documents_by_id or {}
        self.allowed_ref_keys = {
            (structured["type"], structured["source_id"])
            for ref in allowed_refs or []
            if (structured := self._structured_ref(ref))
        }

    def resolve(self, ref: dict[str, Any] | str) -> dict[str, Any]:
        structured = self._structured_ref(ref)
        if not structured:
            return {"available": False, "reason": "invalid_source_ref"}
        source_type = structured["type"]
        source_id = structured["source_id"]
        ref_key = (source_type, source_id)
        locator = structured.get("locator")
        label = structured.get("label")
        if source_type not in self.SUPPORTED_TYPES:
            return {**structured, "available": False, "reason": "unsupported_source_type"}
        if source_type == "uploaded_document":
            document = self.documents_by_id.get(source_id) or {}
            if self.documents_by_id and not document and ref_key not in self.allowed_ref_keys:
                return {**structured, "available": False, "reason": "uploaded_document_not_found"}
            title = label or document.get("filename") or document.get("title") or document.get("original_filename")
            return {
                **structured,
                "title": title or source_id,
                "url": f"/documents/{source_id}" + (f"#{locator}" if locator else ""),
                "available": True,
            }
        if source_type == "lawyer_note":
            if self.allowed_ref_keys and ref_key not in self.allowed_ref_keys:
                return {**structured, "available": False, "reason": "lawyer_note_not_in_source_packet"}
            return {
                **structured,
                "title": label or "Matter notes",
                "url": f"/matters/{source_id.split(':')[1] if ':' in source_id else source_id}#notes",
                "available": True,
            }
        if source_type == "court_snapshot":
            if self.allowed_ref_keys and ref_key not in self.allowed_ref_keys:
                return {**structured, "available": False, "reason": "court_snapshot_not_in_source_packet"}
            return {
                **structured,
                "title": label or "Court snapshot",
                "url": f"/court-snapshots/{source_id}",
                "available": True,
            }
        if self.allowed_ref_keys and ref_key not in self.allowed_ref_keys:
            return {**structured, "available": False, "reason": "authority_not_in_source_packet"}
        return {
            **structured,
            "title": label or "Indian Kanoon authority",
            "url": structured.get("url"),
            "available": True,
        }

    def all_resolvable(self, refs: list[dict[str, Any] | str]) -> bool:
        return bool(refs) and all(self.resolve(ref).get("available") for ref in refs)

    def _structured_ref(self, ref: dict[str, Any] | str) -> dict[str, Any] | None:
        if isinstance(ref, dict):
            source_type = str(ref.get("type") or "").strip()
            source_id = str(ref.get("source_id") or "").strip()
            if source_type and source_id:
                return {
                    "type": source_type,
                    "source_id": source_id,
                    "locator": ref.get("locator"),
                    "label": ref.get("label"),
                    **({"url": ref.get("url")} if ref.get("url") else {}),
                }
            return None
        parts = [part.strip() for part in str(ref or "").split(":", 2)]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            return None
        return {
            "type": parts[0],
            "source_id": parts[1],
            "locator": parts[2] if len(parts) > 2 else None,
            "label": None,
        }
