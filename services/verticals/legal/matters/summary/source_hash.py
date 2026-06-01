"""Source hashes for Legal matter intelligence briefs.

The brief source hash is broader than the court snapshot hash. Court facts say
what the record lists; representation context says whose side the workspace is
working for. Changing that lens changes the meaning of the brief even when the
court payload is byte-for-byte identical.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.matters.source_context.fingerprint import LegalBriefSourceFingerprintBuilder

SUMMARY_SOURCE_HASH_VERSION = "legal_matter_summary_source_hash_v2"


def matter_summary_source_hash(
    *,
    summary_repository: Any,
    normalized_payload: dict[str, Any],
    matter: dict[str, Any] | None,
) -> str:
    court_payload_hash = summary_repository.summary_source_hash_for_payload(normalized_payload)
    representation_hash = LegalBriefSourceFingerprintBuilder().representation_context_hash(matter=matter or {})
    if not representation_hash:
        return court_payload_hash
    return stable_hash(
        {
            "version": SUMMARY_SOURCE_HASH_VERSION,
            "court_payload_hash": court_payload_hash,
            "representation_context_hash": representation_hash,
        }
    )
