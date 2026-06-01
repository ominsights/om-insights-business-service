"""Resolve Legal matter source refs into UI-safe source targets."""

from __future__ import annotations

from typing import Any


class MatterSourceRefResolver:
    """Validates and resolves canonical Legal matter source refs."""

    SUPPORTED_TYPES = {
        "uploaded_document",
        "lawyer_note",
        "hearing_outcome",
        "court_snapshot",
        "representation_context",
        "indian_kanoon_authority",
    }

    def __init__(
        self,
        *,
        documents_by_id: dict[str, dict[str, Any]] | None = None,
        allowed_refs: list[dict[str, Any] | str] | None = None,
        require_allowed_refs: bool = False,
    ):
        self.documents_by_id = documents_by_id or {}
        self.require_allowed_refs = require_allowed_refs
        structured_allowed_refs = [
            structured
            for ref in allowed_refs or []
            if (structured := self._direct_structured_ref(ref))
        ]
        self.allowed_ref_keys = {
            (structured["type"], structured["source_id"])
            for structured in structured_allowed_refs
        }
        refs_by_source_id: dict[str, dict[str, Any] | None] = {}
        for structured in structured_allowed_refs:
            source_id = structured["source_id"]
            existing = refs_by_source_id.get(source_id)
            if existing is None and source_id in refs_by_source_id:
                continue
            if existing and existing["type"] != structured["type"]:
                refs_by_source_id[source_id] = None
                continue
            refs_by_source_id[source_id] = structured
        self.allowed_refs_by_source_id = {
            source_id: structured
            for source_id, structured in refs_by_source_id.items()
            if structured is not None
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
        if self.require_allowed_refs and ref_key not in self.allowed_ref_keys:
            return {**structured, "available": False, "reason": "source_ref_not_in_source_packet"}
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
        if source_type == "hearing_outcome":
            if self.allowed_ref_keys and ref_key not in self.allowed_ref_keys:
                return {**structured, "available": False, "reason": "hearing_outcome_not_in_source_packet"}
            event_id = source_id.split(":", 1)[1] if source_id.startswith("hearing_outcome:") else source_id
            return {
                **structured,
                "title": label or "Hearing outcome",
                "url": f"/matters/timeline#{event_id}",
                "available": True,
            }
        if source_type == "representation_context":
            if self.allowed_ref_keys and ref_key not in self.allowed_ref_keys:
                return {**structured, "available": False, "reason": "representation_context_not_in_source_packet"}
            matter_id = (
                source_id.split(":", 2)[1]
                if source_id.startswith("matter:") and ":" in source_id
                else source_id
            )
            return {
                **structured,
                "title": label or "Representation context",
                "url": f"/matters/{matter_id}#representation",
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

    def canonicalize(self, ref: dict[str, Any] | str) -> dict[str, Any] | None:
        """Return the canonical structured source ref when it resolves safely."""
        resolved = self.resolve(ref)
        if not resolved.get("available"):
            return None
        canonical = {
            "type": resolved["type"],
            "source_id": resolved["source_id"],
        }
        if resolved.get("locator"):
            canonical["locator"] = resolved["locator"]
        if resolved.get("label") or resolved.get("title"):
            canonical["label"] = resolved.get("label") or resolved.get("title")
        if resolved.get("url"):
            canonical["url"] = resolved.get("url")
        return canonical

    def all_resolvable(self, refs: list[dict[str, Any] | str]) -> bool:
        return bool(refs) and all(self.resolve(ref).get("available") for ref in refs)

    def _structured_ref(self, ref: dict[str, Any] | str) -> dict[str, Any] | None:
        direct = self._direct_structured_ref(ref)
        if direct:
            if direct["type"] == "matter" and str(direct.get("locator") or "").strip() == "notes":
                inferred_note = self._infer_allowed_ref(source_id=f"matter:{direct['source_id']}:notes")
                if inferred_note:
                    return inferred_note
            if direct["type"] == "hearing_outcome" and not direct["source_id"].startswith("hearing_outcome:"):
                inferred_hearing = self._infer_allowed_ref(
                    source_id=f"hearing_outcome:{direct['source_id']}",
                    locator=direct.get("locator"),
                    label=direct.get("label"),
                    url=direct.get("url"),
                )
                if inferred_hearing:
                    return inferred_hearing
            inferred = self._infer_allowed_ref(
                source_id=direct["source_id"],
                locator=direct.get("locator"),
                label=direct.get("label"),
                url=direct.get("url"),
            )
            if direct["type"] == "unknown" and inferred:
                return inferred
            return direct
        bare = str(ref or "").strip()
        if bare and ":" not in bare:
            return self._infer_allowed_ref(source_id=bare)
        return None

    def _direct_structured_ref(self, ref: dict[str, Any] | str) -> dict[str, Any] | None:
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

    def _infer_allowed_ref(
        self,
        *,
        source_id: str,
        locator: Any = None,
        label: Any = None,
        url: Any = None,
    ) -> dict[str, Any] | None:
        allowed = self.allowed_refs_by_source_id.get(str(source_id or "").strip())
        if not allowed:
            return None
        return {
            **allowed,
            "locator": locator or allowed.get("locator"),
            "label": label or allowed.get("label"),
            **({"url": url or allowed.get("url")} if (url or allowed.get("url")) else {}),
        }
