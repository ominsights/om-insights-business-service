"""Validation gate for AI-produced Legal candidates before persistence."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from services.verticals.legal.policies.case_lifecycle import (
    classify_disposition_kind,
    is_pure_disposition_fact,
)


class ValidationOutcome(str, Enum):
    ACCEPTED = "accepted"
    DOWNGRADED = "downgraded"
    REJECTED = "rejected"


class ValidationResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    outcome: ValidationOutcome
    reason: str
    confidence: str | None = None
    candidate: dict[str, Any] = Field(default_factory=dict)

    @property
    def accepted(self) -> bool:
        return self.outcome == ValidationOutcome.ACCEPTED

    @property
    def downgraded(self) -> bool:
        return self.outcome == ValidationOutcome.DOWNGRADED

    @property
    def rejected(self) -> bool:
        return self.outcome == ValidationOutcome.REJECTED


class LegalAIExtractionValidator:
    """Validates AI-produced candidates before persistence."""

    _UNCERTAINTY_MARKERS = (
        "ambiguous",
        "cannot determine",
        "can't determine",
        "uncertain",
        "unclear",
        "not sure",
        "possibly",
        "maybe",
        "appears to",
        "could be",
    )

    def validate_obligation(
        self,
        candidate: dict[str, Any],
        *,
        matter_linked_doc_ids: list[str],
    ) -> ValidationResult:
        content = self._text(candidate, "description", "content", "title")
        if not content:
            return self._reject(candidate, "empty obligation content")
        if self._is_explicit_false(candidate.get("is_obligation")):
            return self._reject(candidate, "AI classified candidate as non-obligation")
        if is_pure_disposition_fact(content):
            return self._reject(candidate, "disposition fact is not an obligation")
        if not self._source_document_ids(candidate):
            return self._reject(candidate, "missing source documents")
        invalid_docs = self._invalid_source_documents(candidate, matter_linked_doc_ids)
        if invalid_docs:
            return self._reject(
                candidate, "source documents are not linked to this matter"
            )
        due_date = candidate.get("due_date")
        if due_date and not self._parse_date(due_date):
            if self._looks_ambiguous(str(due_date)):
                return self._downgrade(candidate, "ambiguous due date")
            return self._reject(candidate, "due date is not parseable")
        if classify_disposition_kind(content):
            return self._downgrade(
                candidate, "candidate mixes disposition fact with possible obligation"
            )
        if self._is_explicit_true(candidate.get("likely_already_addressed")):
            return self._downgrade(
                candidate,
                "direction may already be addressed — verify before creating duplicate",
            )
        if self._should_downgrade(candidate, content):
            return self._downgrade(
                candidate, "candidate lacks enough certainty or source evidence"
            )
        return self._accept(candidate, "valid obligation candidate")

    def validate_timeline_event(
        self,
        candidate: dict[str, Any],
        *,
        matter_linked_doc_ids: list[str],
    ) -> ValidationResult:
        content = self._text(candidate, "title", "description", "content")
        if not content:
            return self._reject(candidate, "empty timeline event content")
        invalid_docs = self._invalid_source_documents(candidate, matter_linked_doc_ids)
        if invalid_docs:
            return self._reject(
                candidate, "source documents are not linked to this matter"
            )
        event_date = candidate.get("event_date")
        if event_date and not self._parse_date(event_date):
            if self._looks_ambiguous(str(event_date)):
                return self._downgrade(candidate, "ambiguous event date")
            return self._reject(candidate, "event date is not parseable")
        if self._should_downgrade(candidate, content):
            return self._downgrade(
                candidate, "candidate lacks enough certainty or source evidence"
            )
        return self._accept(candidate, "valid timeline candidate")

    def validate_packet_section(
        self,
        candidate: dict[str, Any],
        *,
        matter_linked_doc_ids: list[str],
    ) -> ValidationResult:
        content = self._text(candidate, "content", "title")
        if not content:
            return self._reject(candidate, "empty packet section content")
        invalid_docs = self._invalid_source_documents(candidate, matter_linked_doc_ids)
        if invalid_docs:
            return self._reject(
                candidate, "source documents are not linked to this matter"
            )
        if self._should_downgrade(candidate, content):
            return self._downgrade(
                candidate, "candidate lacks enough certainty or source evidence"
            )
        return self._accept(candidate, "valid packet section candidate")

    def _invalid_source_documents(
        self,
        candidate: dict[str, Any],
        matter_linked_doc_ids: list[str],
    ) -> list[str]:
        allowed = set(matter_linked_doc_ids)
        source_ids = self._source_document_ids(candidate)
        return [document_id for document_id in source_ids if document_id not in allowed]

    def _source_document_ids(self, candidate: dict[str, Any]) -> list[str]:
        source_ids = candidate.get("source_document_ids")
        if source_ids is None and candidate.get("source_document_id"):
            source_ids = [candidate.get("source_document_id")]
        if source_ids is None:
            provenance = candidate.get("provenance") or {}
            source_ids = provenance.get("source_document_ids")
        if isinstance(source_ids, str):
            source_ids = [source_ids]
        return [
            str(document_id).strip()
            for document_id in source_ids or []
            if str(document_id).strip()
        ]

    def _source_refs(self, candidate: dict[str, Any]) -> list[str]:
        source_refs = candidate.get("source_refs")
        if source_refs is None and candidate.get("source_ref"):
            source_refs = [candidate.get("source_ref")]
        if source_refs is None:
            provenance = candidate.get("provenance") or {}
            source_refs = provenance.get("source_refs")
        if isinstance(source_refs, str):
            source_refs = [source_refs]
        return [
            str(source_ref).strip()
            for source_ref in source_refs or []
            if str(source_ref).strip()
        ]

    def _should_downgrade(self, candidate: dict[str, Any], content: str) -> bool:
        if not self._source_refs(candidate):
            return True
        confidence_value = candidate.get("confidence")
        try:
            if confidence_value is not None and float(confidence_value) < 0.6:
                return True
        except (TypeError, ValueError):
            pass
        confidence = str(
            confidence_value or candidate.get("confidence_label") or ""
        ).lower()
        extraction_note = str(candidate.get("extraction_note") or "").lower()
        return (
            confidence in {"low", "cannot_determine"}
            or self._looks_ambiguous(content)
            or self._looks_ambiguous(extraction_note)
        )

    def _looks_ambiguous(self, value: str) -> bool:
        normalized = value.strip().lower()
        return any(marker in normalized for marker in self._UNCERTAINTY_MARKERS)

    def _is_explicit_true(self, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"true", "yes", "1"}

    def _is_explicit_false(self, value: Any) -> bool:
        if isinstance(value, bool):
            return not value
        return str(value).strip().lower() in {"false", "no", "0"}

    def _parse_date(self, value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        text = str(value or "").strip()
        if not text:
            return None
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(text[:10], fmt).date()
            except ValueError:
                continue
        return None

    def _text(self, candidate: dict[str, Any], *fields: str) -> str:
        for field in fields:
            value = str(candidate.get(field) or "").strip()
            if value:
                return value
        return ""

    def _accept(self, candidate: dict[str, Any], reason: str) -> ValidationResult:
        next_candidate = dict(candidate)
        next_candidate.setdefault("confidence", "high")
        return ValidationResult(
            outcome=ValidationOutcome.ACCEPTED,
            reason=reason,
            confidence="high",
            candidate=next_candidate,
        )

    def _downgrade(self, candidate: dict[str, Any], reason: str) -> ValidationResult:
        next_candidate = dict(candidate)
        next_candidate["confidence"] = "cannot_determine"
        return ValidationResult(
            outcome=ValidationOutcome.DOWNGRADED,
            reason=reason,
            confidence="cannot_determine",
            candidate=next_candidate,
        )

    def _reject(self, candidate: dict[str, Any], reason: str) -> ValidationResult:
        return ValidationResult(
            outcome=ValidationOutcome.REJECTED,
            reason=reason,
            confidence=None,
            candidate=dict(candidate),
        )
