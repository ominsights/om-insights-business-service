"""Source-backed clarity map for Indian court shorthand.

This module is deliberately deterministic. It does not decide legal strategy
and it does not infer missing court facts. It turns examined provider fields
into safe explanations such as "IA listed, relief unknown" so the summary LLM
can be useful without confidently expanding local court shorthand.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

from models.verticals.legal import LegalReferenceAmbiguity, LegalReferenceContext, LegalReferenceResolution

_PARTY_ROLE_ALIASES = {
    "petitioner": ("petitioner", "p"),
    "plaintiff": ("plaintiff", "p"),
    "complainant": ("complainant",),
    "appellant": ("appellant", "a"),
    "respondent": ("respondent", "r"),
    "defendant": ("defendant", "d"),
    "accused": ("accused", "a"),
    "decree holder": ("decree holder", "dh"),
    "judgment debtor": ("judgment debtor", "jd"),
}
_SOURCE_KEY_ROLE = {
    "petitioners": "petitioner",
    "petitioner": "petitioner",
    "plaintiffs": "plaintiff",
    "complainants": "complainant",
    "appellants": "appellant",
    "respondents": "respondent",
    "respondent": "respondent",
    "defendants": "defendant",
    "accused": "accused",
}
_PROCEDURAL_TERMS: tuple[tuple[str, tuple[str, ...], str, str], ...] = (
    (
        "call with IAs",
        ("call with ias", "call with ia", "with ias"),
        (
            "Listed with interlocutory applications; the examined source does not by itself identify the "
            "relief in each IA."
        ),
        (
            "Do not infer injunction, stay, amendment, impleadment, or any other IA relief unless "
            "application particulars or order text says so."
        ),
    ),
    (
        "counter",
        ("counter", "counter affidavit", "counter of"),
        "A counter/reply step is recorded; the source does not by itself decide the merits.",
        "Describe the filing/service step and ask the lawyer to verify the pleading status if needed.",
    ),
    (
        "process fee",
        ("process fee", "pf", "p.f."),
        "Process fee or procedural steps may be needed for service of notice or summons.",
        "Do not treat process-fee text as proof that service is complete.",
    ),
    (
        "fresh summons or notice",
        ("fresh summons", "fresh notice", "issue fresh summons", "issue fresh notice"),
        "The court appears to have directed a fresh service step.",
        "Keep recipient and compliance details tied to the cited source.",
    ),
    (
        "ex parte",
        ("ex-parte", "ex parte"),
        "The source records ex parte language for a party or stage.",
        "Do not assume final ex parte decree or merits outcome unless the order/judgment says so.",
    ),
    (
        "steps",
        ("steps", "take steps"),
        "A procedural step is pending or directed.",
        "Preserve the raw court wording unless the source identifies the exact step.",
    ),
    (
        "evidence",
        ("for evidence", "evidence"),
        "The matter is listed for evidence or evidence-related work.",
        "Do not state evidence is complete unless source text says so.",
    ),
    (
        "arguments",
        ("for arguments", "arguments"),
        "The matter is listed for arguments.",
        "Verify whether any IAs, objections, or written submissions remain pending.",
    ),
    (
        "disposed",
        ("disposed", "disposal"),
        "The source uses disposed/disposal language.",
        "Do not state disposal on merits, compromise, dismissal, or decree terms unless final order text supports it.",
    ),
)
_CASE_TYPE_EXPANSIONS = {
    "os": "Original Suit",
    "cc": "Calendar Case / Criminal Case label",
    "op": "Original Petition",
    "mc": "Miscellaneous Case",
    "ep": "Execution Petition",
    "wp": "Writ Petition",
    "crp": "Civil Revision Petition",
    "crlmp": "Criminal Miscellaneous Petition",
}


class LegalCourtReferenceClarityBuilder:
    """Build a compact, source-backed reference context for Legal AI flows."""

    def build(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> LegalReferenceContext:
        payload = normalized_payload if isinstance(normalized_payload, dict) else {}
        resolutions: list[LegalReferenceResolution] = []
        ambiguities: list[LegalReferenceAmbiguity] = []
        resolutions.extend(self._party_references(matter=matter, normalized_payload=payload, ambiguities=ambiguities))
        resolutions.extend(self._application_references(normalized_payload=payload, ambiguities=ambiguities))
        resolutions.extend(
            self._procedural_references(matter=matter, normalized_payload=payload, ambiguities=ambiguities)
        )
        resolutions.extend(self._statute_references(matter=matter, normalized_payload=payload))
        resolutions.extend(self._case_type_references(matter=matter, normalized_payload=payload))
        return LegalReferenceContext(
            context_id=str(uuid4()),
            resolutions=self._dedupe_resolutions(resolutions)[:40],
            ambiguities=self._dedupe_ambiguities(ambiguities)[:30],
            guidance=[
                "Use resolved references only as source-backed clarity, not legal advice.",
                (
                    "If a reference is ambiguous or unresolved, preserve the raw court wording and say the "
                    "source does not identify it clearly."
                ),
                (
                    "Do not expand IA purpose, party ordinal, statute, relief, or disposal basis beyond "
                    "examined source support."
                ),
            ],
            source_coverage={
                "examined_field_count": len(self._examined_text_entries(matter=matter, normalized_payload=payload)),
                "party_reference_count": len(self._party_records(matter=matter, normalized_payload=payload)),
                "application_reference_count": len(self._list(payload.get("applications"))),
            },
        )

    def _party_references(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
        ambiguities: list[LegalReferenceAmbiguity],
    ) -> list[LegalReferenceResolution]:
        records = self._party_records(matter=matter, normalized_payload=normalized_payload)
        resolutions: list[LegalReferenceResolution] = []
        role_counts: dict[str, int] = {}
        role_names: dict[str, list[str]] = {}
        missing_serial_roles: set[str] = set()
        for record in records:
            role = self._display_role(record)
            role_counts[role] = role_counts.get(role, 0) + 1
            name = str(record.get("name") or "").strip()
            if name:
                role_names.setdefault(role, []).append(name)
        for record in records:
            role = self._display_role(record)
            name = str(record.get("name") or "").strip()
            if not name:
                continue
            serial = str(record.get("serial") or "").strip()
            source_ref = record.get("source_ref")
            source_refs = [source_ref] if source_ref else []
            examined_field = str(record.get("examined_field") or "parties")
            if serial:
                aliases = self._party_aliases(role=role, serial=serial)
                resolutions.append(
                    LegalReferenceResolution(
                        raw_text=f"{role} {serial}",
                        normalized_label=f"{role.title()} {serial}: {name}",
                        reference_type="party",
                        resolution_status="resolved",
                        confidence="high",
                        source_refs=source_refs,
                        examined_fields=[examined_field],
                        lawyer_safe_explanation=(
                            f"Source identifies {name} as {role} {serial}. Use this mapping only for the cited matter."
                        ),
                        metadata={"name": name, "role": role, "serial": serial, "aliases": aliases},
                    )
                )
            elif role_counts.get(role, 0) > 1:
                missing_serial_roles.add(role)
            else:
                resolutions.append(
                    LegalReferenceResolution(
                        raw_text=role,
                        normalized_label=f"{role.title()}: {name}",
                        reference_type="party",
                        resolution_status="resolved",
                        confidence="medium",
                        source_refs=source_refs,
                        examined_fields=[examined_field],
                        lawyer_safe_explanation=(
                            f"Source lists {name} on the {role} side, but no ordinal party number was supplied."
                        ),
                        metadata={"name": name, "role": role},
                    )
                )
        for role in sorted(missing_serial_roles):
            ambiguities.append(
                LegalReferenceAmbiguity(
                    raw_text=f"{role} ordinal references",
                    reference_type="party",
                    reason=f"Multiple {role} side parties are present, but provider data did not supply party serials.",
                    examined_fields=["parties"],
                    safe_handling=(
                        f"Do not map {role} 1/2/3 or shorthand labels to a name unless a cited source supplies serials."
                    ),
                    metadata={"role": role, "names": list(dict.fromkeys(role_names.get(role) or []))},
                )
            )
        return resolutions

    def _application_references(
        self,
        *,
        normalized_payload: dict[str, Any],
        ambiguities: list[LegalReferenceAmbiguity],
    ) -> list[LegalReferenceResolution]:
        resolutions: list[LegalReferenceResolution] = []
        for index, application in enumerate(self._list(normalized_payload.get("applications"))):
            if not isinstance(application, dict):
                continue
            number = self._first_text(application, ("ia_number", "application_number", "number", "case_number"))
            if not number:
                continue
            particular = self._first_text(application, ("particular", "purpose", "relief", "description"))
            status = self._first_text(application, ("status", "remark"))
            source_ref = application.get("source_ref")
            source_refs = [source_ref] if source_ref else []
            examined = [f"applications[{index}]"]
            if particular:
                resolutions.append(
                    LegalReferenceResolution(
                        raw_text=number,
                        normalized_label=f"{number}: {particular}",
                        reference_type="application",
                        resolution_status="resolved",
                        confidence="high",
                        source_refs=source_refs,
                        examined_fields=examined,
                        lawyer_safe_explanation=(
                            f"Source identifies {number} with this application particular: {particular}."
                        ),
                        metadata={"application_number": number, "particular": particular, "status": status},
                    )
                )
            else:
                resolutions.append(
                    LegalReferenceResolution(
                        raw_text=number,
                        normalized_label=f"{number}: purpose not identified by examined source",
                        reference_type="application",
                        resolution_status="ambiguous",
                        confidence="low",
                        source_refs=source_refs,
                        examined_fields=examined,
                        lawyer_safe_explanation=(
                            f"Source identifies {number}, but does not identify the relief or purpose."
                        ),
                        metadata={"application_number": number, "status": status},
                    )
                )
                ambiguities.append(
                    LegalReferenceAmbiguity(
                        raw_text=number,
                        reference_type="application",
                        reason=(
                            "Application number is present, but application relief/purpose is not visible in "
                            "examined fields."
                        ),
                        source_refs=source_refs,
                        examined_fields=examined,
                        safe_handling=(
                            "Preserve the IA number and tell the lawyer to verify the IA papers before naming "
                            "the relief."
                        ),
                        metadata={"application_number": number},
                    )
                )
        return resolutions

    def _procedural_references(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
        ambiguities: list[LegalReferenceAmbiguity],
    ) -> list[LegalReferenceResolution]:
        resolutions: list[LegalReferenceResolution] = []
        for field, text, source_refs in self._examined_text_entries(
            matter=matter,
            normalized_payload=normalized_payload,
        ):
            normalized = text.lower()
            for raw_text, aliases, explanation, safe_handling in _PROCEDURAL_TERMS:
                if not any(self._contains_alias(normalized, alias) for alias in aliases):
                    continue
                resolutions.append(
                    LegalReferenceResolution(
                        raw_text=raw_text,
                        normalized_label=raw_text,
                        reference_type="procedural_term",
                        resolution_status="resolved",
                        confidence="high",
                        source_refs=source_refs,
                        examined_fields=[field],
                        lawyer_safe_explanation=explanation,
                        metadata={"safe_handling": safe_handling},
                    )
                )
                if raw_text in {"call with IAs", "disposed", "ex parte", "steps"}:
                    ambiguities.append(
                        LegalReferenceAmbiguity(
                            raw_text=raw_text,
                            reference_type="procedural_term",
                            reason=safe_handling,
                            source_refs=source_refs,
                            examined_fields=[field],
                            safe_handling=safe_handling,
                        )
                    )
        return resolutions

    def _statute_references(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> list[LegalReferenceResolution]:
        resolutions: list[LegalReferenceResolution] = []
        seen: set[str] = set()
        for index, provision in enumerate(self._list(normalized_payload.get("legal_provisions"))):
            if not isinstance(provision, dict):
                continue
            raw_text = self._first_text(provision, ("raw_text", "act_name", "provision_reference"))
            if not raw_text:
                continue
            key = raw_text.lower()
            if key in seen:
                continue
            seen.add(key)
            source_ref = provision.get("source_ref")
            resolutions.append(
                LegalReferenceResolution(
                    raw_text=raw_text,
                    normalized_label=raw_text,
                    reference_type="statute",
                    resolution_status="resolved",
                    confidence="high",
                    source_refs=[source_ref] if source_ref else [],
                    examined_fields=[f"legal_provisions[{index}]"],
                    lawyer_safe_explanation="This statute/provision appears in examined provider fields.",
                    metadata={
                        key: provision.get(key)
                        for key in ("act_name", "provision_reference", "provision_family")
                        if provision.get(key) not in (None, "", [], {})
                    },
                )
            )
        for index, item in enumerate(self._as_text_list(matter.get("acts_sections"))):
            key = item.lower()
            if key in seen:
                continue
            seen.add(key)
            resolutions.append(
                LegalReferenceResolution(
                    raw_text=item,
                    normalized_label=item,
                    reference_type="statute",
                    resolution_status="resolved",
                    confidence="medium",
                    examined_fields=[f"matter.acts_sections[{index}]"],
                    lawyer_safe_explanation="This statute/provision appears in stored matter fields.",
                )
            )
        return resolutions

    def _case_type_references(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> list[LegalReferenceResolution]:
        source_matter = (
            normalized_payload.get("court_record_facts")
            if isinstance(normalized_payload.get("court_record_facts"), dict)
            else {}
        )
        case_type = self._first_text({**source_matter, **matter}, ("case_type",))
        case_type_full = self._first_text({**source_matter, **matter}, ("case_type_full", "case_type_label"))
        if not case_type and not case_type_full:
            return []
        raw = case_type_full or case_type
        normalized = case_type_full or _CASE_TYPE_EXPANSIONS.get(str(case_type or "").strip().lower(), str(case_type))
        return [
            LegalReferenceResolution(
                raw_text=str(raw),
                normalized_label=str(normalized),
                reference_type="case_type",
                resolution_status="resolved",
                confidence="high" if case_type_full else "medium",
                examined_fields=["matter.case_type_full" if case_type_full else "matter.case_type"],
                lawyer_safe_explanation=(
                    "This is a provider/stored case-type label. Do not infer relief, statute, or merits from it alone."
                ),
                metadata={"case_type": case_type, "case_type_full": case_type_full},
            )
        ]

    def _party_records(self, *, matter: dict[str, Any], normalized_payload: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for index, item in enumerate(self._list(normalized_payload.get("parties"))):
            if not isinstance(item, dict):
                continue
            record = dict(item)
            record["examined_field"] = f"parties[{index}]"
            records.append(record)
        if records:
            return records
        for side, field in (("petitioner", "petitioners"), ("respondent", "respondents")):
            for index, name in enumerate(self._as_text_list(matter.get(field))):
                records.append(
                    {
                        "side": side,
                        "name": name,
                        "examined_field": f"matter.{field}[{index}]",
                    }
                )
        return records

    def _display_role(self, record: dict[str, Any]) -> str:
        explicit = str(record.get("display_role") or record.get("role") or "").strip().lower()
        if explicit:
            return explicit
        source_key = str(record.get("source_party_key") or "").strip().lower()
        if source_key in _SOURCE_KEY_ROLE:
            return _SOURCE_KEY_ROLE[source_key]
        side = str(record.get("side") or "").strip().lower()
        return side or "party"

    def _party_aliases(self, *, role: str, serial: str) -> list[str]:
        aliases = []
        for role_alias in _PARTY_ROLE_ALIASES.get(role, (role,)):
            aliases.append(f"{role_alias} {serial}")
            if len(role_alias) <= 2:
                aliases.append(f"{role_alias.upper()}{serial}")
        return list(dict.fromkeys(aliases))

    def _examined_text_entries(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> list[tuple[str, str, list[dict[str, Any] | str]]]:
        source_matter = (
            normalized_payload.get("court_record_facts")
            if isinstance(normalized_payload.get("court_record_facts"), dict)
            else {}
        )
        entries: list[tuple[str, str, list[dict[str, Any] | str]]] = []
        for field in ("case_type", "case_type_full", "status", "court_stage", "current_purpose", "last_business_text"):
            self._append_entry(entries, f"matter.{field}", matter.get(field) or source_matter.get(field), [])
        for index, event in enumerate(self._list(normalized_payload.get("timeline_events"))):
            if not isinstance(event, dict):
                continue
            source_refs = [event.get("source_ref")] if event.get("source_ref") else []
            for field in ("title", "description", "business_text", "next_purpose"):
                self._append_entry(entries, f"timeline_events[{index}].{field}", event.get(field), source_refs)
        for index, order in enumerate(self._list(normalized_payload.get("orders"))):
            if not isinstance(order, dict):
                continue
            source_refs = [order.get("source_ref")] if order.get("source_ref") else []
            for field in ("title", "filename", "text_excerpt", "text", "order_text", "markdown"):
                self._append_entry(entries, f"orders[{index}].{field}", order.get(field), source_refs)
        for index, application in enumerate(self._list(normalized_payload.get("applications"))):
            if not isinstance(application, dict):
                continue
            source_refs = [application.get("source_ref")] if application.get("source_ref") else []
            for field in (
                "ia_number",
                "particular",
                "classification",
                "filed_by",
                "filing_date",
                "filing_number",
                "registration_date",
                "status",
                "respondent",
                "action_type",
                "bench_location",
                "remark",
            ):
                self._append_entry(entries, f"applications[{index}].{field}", application.get(field), source_refs)
        source_delta = normalized_payload.get("source_delta")
        if isinstance(source_delta, dict):
            for index, change in enumerate(self._list(source_delta.get("court_snapshot_changes"))):
                if not isinstance(change, dict):
                    continue
                source_refs = change.get("source_refs") if isinstance(change.get("source_refs"), list) else []
                for field in ("title", "highest_signal_severity", "refresh_recommendation"):
                    self._append_entry(
                        entries,
                        f"source_delta.court_snapshot_changes[{index}].{field}",
                        change.get(field),
                        source_refs,
                    )
                for signal_index, signal in enumerate(self._list(change.get("change_signals"))):
                    if not isinstance(signal, dict):
                        continue
                    signal_refs = (
                        signal.get("source_refs") if isinstance(signal.get("source_refs"), list) else source_refs
                    )
                    for field in ("title", "description", "action_hint", "change_kind"):
                        self._append_entry(
                            entries,
                            f"source_delta.court_snapshot_changes[{index}].change_signals[{signal_index}].{field}",
                            signal.get(field),
                            signal_refs,
                        )
        return entries

    def _append_entry(
        self,
        entries: list[tuple[str, str, list[dict[str, Any] | str]]],
        field: str,
        value: Any,
        source_refs: list[dict[str, Any] | str],
    ) -> None:
        if value in (None, "", [], {}):
            return
        text = " ".join(self._as_text_list(value)) if isinstance(value, list) else str(value)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            entries.append((field, text, [ref for ref in source_refs if ref not in (None, "", [], {})]))

    def _first_text(self, value: dict[str, Any], fields: tuple[str, ...]) -> str | None:
        for field in fields:
            raw = value.get(field)
            if raw not in (None, "", [], {}):
                return re.sub(r"\s+", " ", str(raw)).strip()
        return None

    def _as_text_list(self, value: Any) -> list[str]:
        if value in (None, "", [], {}):
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item or "").strip()]
        if isinstance(value, dict):
            return [str(item).strip() for item in value.values() if str(item or "").strip()]
        return [str(value).strip()]

    def _list(self, value: Any) -> list[Any]:
        return value if isinstance(value, list) else []

    def _contains_alias(self, text: str, alias: str) -> bool:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(alias.lower())}(?![a-z0-9])", text))

    def _dedupe_resolutions(self, items: list[LegalReferenceResolution]) -> list[LegalReferenceResolution]:
        seen: set[tuple[str, str, str]] = set()
        result: list[LegalReferenceResolution] = []
        for item in items:
            key = (item.reference_type, item.raw_text.lower(), item.normalized_label.lower())
            if key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result

    def _dedupe_ambiguities(self, items: list[LegalReferenceAmbiguity]) -> list[LegalReferenceAmbiguity]:
        seen: set[tuple[str, str, str]] = set()
        result: list[LegalReferenceAmbiguity] = []
        for item in items:
            key = (item.reference_type, item.raw_text.lower(), item.reason.lower())
            if key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result
