"""Legal readiness document/proof section methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.readiness.dependencies import *


class LegalReadinessDocumentSectionsMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def _document_readiness_section(
        self, documents: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        return LegalReadinessSection(
            section_key="document_readiness",
            title="Document readiness",
            content=f"{len(documents)} linked documents checked.",
            items=documents,
            source_refs=[
                f"document:{document['document_id']}"
                for document in documents
                if document.get("document_id")
            ],
            trust_state="user_verified" if documents else "cannot_determine",
            warnings=[] if documents else ["No documents are linked to this matter."],
        )

    def _unanalyzed_sources_section(
        self,
        source_coverage: dict[str, Any],
        documents: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        items: list[dict[str, Any]] = []
        for document in documents:
            if document.get("role") == "order" and not document.get("parsed_available"):
                items.append(
                    {
                        "kind": "order_pdf_not_analyzed",
                        "message": "Order PDF is linked but not yet analyzed by File Processing.",
                        "document_id": document.get("document_id"),
                        "filename": document.get("filename"),
                        "status": document.get("status"),
                        "source_ref": f"document:{document.get('document_id')}",
                    }
                )
        if source_coverage.get("orders_missing_pdf"):
            items.append(
                {
                    "kind": "orders_missing_pdf",
                    "message": f"{source_coverage['orders_missing_pdf']} court order(s) have no linked PDF.",
                    "count": source_coverage["orders_missing_pdf"],
                    "source_ref": "matter:source_coverage",
                }
            )
        if source_coverage.get("latest_hearing_missing_source"):
            items.append(
                {
                    "kind": "latest_hearing_missing_source",
                    "message": "Latest material hearing has no linked order or lawyer note.",
                    "source_ref": "matter:latest_hearing",
                }
            )
        return LegalReadinessSection(
            section_key="unanalyzed_sources",
            title="Unanalyzed sources",
            content=(
                f"{len(items)} source gap(s) may limit readiness. Review original court records for completeness."
                if items
                else "No unanalyzed order sources were detected in the linked matter documents."
            ),
            items=items,
            source_refs=[
                str(item.get("source_ref")) for item in items if item.get("source_ref")
            ],
            trust_state="cannot_determine" if items else "user_verified",
            warnings=(
                []
                if not items
                else [
                    "Document coverage is incomplete; do not treat extracted obligations as exhaustive."
                ]
            ),
        )

    def _document_roles_section(
        self, documents: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        role_counts: dict[str, int] = {}
        for document in documents:
            role = document.get("role") or "other"
            role_counts[role] = role_counts.get(role, 0) + 1
        items = [
            {"role": role, "count": count}
            for role, count in sorted(role_counts.items())
        ]
        return LegalReadinessSection(
            section_key="document_roles",
            title="Document roles",
            content=f"{len(items)} document role group(s) available.",
            items=items,
            source_refs=[
                f"document:{document['document_id']}"
                for document in documents
                if document.get("document_id")
            ],
            trust_state="user_verified" if documents else "cannot_determine",
            warnings=[] if documents else ["No document roles are available."],
        )

    def _proof_link_status_section(
        self,
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        linked_document_ids = {document.get("document_id") for document in documents}
        items: list[dict[str, Any]] = []
        for obligation in obligations:
            proof_ids = [
                document_id
                for document_id in obligation.get("proof_document_ids") or []
                if document_id in linked_document_ids
            ]
            if proof_ids:
                status = "proof_linked"
            elif obligation.get("review_status") in {"verified", "edited"}:
                status = "reviewed_no_proof"
            else:
                status = "unreviewed"
            items.append(
                {
                    "obligation_id": obligation.get("action_id"),
                    "status": status,
                    "has_proof": bool(proof_ids),
                    "proof_document_ids": proof_ids,
                    "description": obligation.get("description"),
                    "source_ref": obligation.get("source_ref")
                    or f"obligation:{obligation.get('action_id')}",
                }
            )
        no_proof = [item for item in items if item["status"] != "proof_linked"]
        return LegalReadinessSection(
            section_key="proof_link_status",
            title="Proof link status",
            content=f"{len(no_proof)} obligation(s) still need proof review.",
            items=items,
            source_refs=[
                item.get("source_ref") or f"document:{document_id}"
                for item in items
                for document_id in (item.get("proof_document_ids") or [None])
                if item.get("source_ref") or document_id
            ],
            trust_state="cannot_determine" if no_proof else "user_verified",
            warnings=(
                []
                if not no_proof
                else ["Some obligations have no linked proof document."]
            ),
        )

    def _missing_proof_section(
        self,
        matter: dict[str, Any],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        warnings: list[dict[str, Any]] = []
        if not matter.get("cnr_number"):
            warnings.append(
                {
                    "field": "cnr_number",
                    "message": "No CNR is linked to this matter.",
                }
            )
        if not documents:
            warnings.append(
                {
                    "field": "linked_document_ids",
                    "message": "No uploaded documents are linked.",
                }
            )
        for obligation in obligations:
            if obligation.get("proof_required") and not obligation.get(
                "proof_document_ids"
            ):
                warnings.append(
                    {
                        "field": "proof_document_ids",
                        "message": obligation.get("proof_required"),
                        "obligation_id": obligation.get("action_id"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
        return LegalReadinessSection(
            section_key="missing_proof_warnings",
            title="Missing proof warnings",
            content=f"{len(warnings)} missing proof warnings.",
            items=warnings,
            source_refs=[
                warning["source_ref"]
                for warning in warnings
                if warning.get("source_ref")
            ],
            trust_state="cannot_determine" if warnings else "user_verified",
            warnings=[],
        )

    def _cannot_determine_section(
        self,
        matter: dict[str, Any],
        obligations: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
    ) -> LegalReadinessSection:
        warnings: list[dict[str, Any]] = []
        for field in ("court_name", "next_date", "cnr_number"):
            if not matter.get(field):
                warnings.append(
                    {
                        "field": field,
                        "message": f"{field} cannot be determined from current matter data.",
                    }
                )
        for obligation in obligations:
            if (
                obligation.get("trust_state") == "cannot_determine"
                or obligation.get("review_status") == "cannot_determine"
            ):
                warnings.append(
                    {
                        "field": "obligation",
                        "obligation_id": obligation.get("action_id"),
                        "message": obligation.get("description"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
        if snapshot and self.is_snapshot_expired(snapshot):
            warnings.append(
                {
                    "field": "source_snapshot",
                    "message": "Raw source snapshot retention has expired.",
                    "source_ref": "matter:title",
                }
            )
        return LegalReadinessSection(
            section_key="cannot_determine_warnings",
            title="Cannot determine warnings",
            content=f"{len(warnings)} cannot-determine items.",
            items=warnings,
            source_refs=[
                warning["source_ref"]
                for warning in warnings
                if warning.get("source_ref")
            ],
            trust_state="cannot_determine" if warnings else "user_verified",
            warnings=[],
        )

    def _document_readiness_items(
        self,
        business_id: str,
        matter: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        documents: list[dict[str, Any]] = []
        warnings: list[str] = []
        for document_id in matter.get("linked_document_ids") or []:
            role = self._document_role(matter, document_id)
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                documents.append(
                    {
                        "document_id": document_id,
                        "filename": None,
                        "role": role,
                        "role_label": self._document_role_label(role),
                        "status": "missing",
                        "parsed_available": False,
                    }
                )
                warnings.append(
                    f"Linked document is no longer available: {document_id}"
                )
                continue
            status = document.get("status") or "unknown"
            documents.append(
                {
                    "document_id": document_id,
                    "filename": document.get("filename"),
                    "role": role,
                    "role_label": self._document_role_label(role),
                    "status": status,
                    "parsed_available": status in {"processed", "completed"},
                    "project_id": document.get("project_id"),
                }
            )
        return documents, warnings

    def _document_role(self, matter: dict[str, Any], document_id: str) -> str:
        for link in matter.get("linked_document_links") or []:
            if link.get("document_id") == document_id:
                return link.get("role") or "other"
        return "other"

    def _document_role_label(self, role: str) -> str:
        return {
            "pleading": "Pleading",
            "order": "Order",
            "evidence": "Evidence",
            "correspondence": "Correspondence",
            "note": "Note",
            "other": "Other",
        }.get(role, "Other")
