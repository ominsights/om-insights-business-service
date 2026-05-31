"""Deterministic legal matter readiness packet assembly."""
# ruff: noqa: F401

from __future__ import annotations

from datetime import date, datetime, timezone
from time import perf_counter
from typing import Any, Callable, TypeVar
from uuid import uuid4

from shared_layer.logging import StructuredLogger

from models.core.provenance import ContentProvenance
from models.verticals.legal import (
    AIReadinessAugmentationResult,
    AIReadinessSectionCandidate,
    LegalReadinessSection,
    LegalSourceType,
    MatterReadinessContext,
    ReviewState,
    normalize_court_status,
)
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtSnapshotRepository,
    LegalMatterRepository,
    LegalReadinessPacketRepository,
    LegalTimelineRepository,
)
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.policies.change_signal_evaluator import sort_change_signals
from services.verticals.legal.policies.change_signal_policy import (
    reviewable_change_signals_for_matter,
)
from services.verticals.legal.policies.court_practitioner_signals import (
    court_signal_text,
    has_compliance_signal,
    has_exparte_signal,
    has_part_heard_signal,
    has_reopened_or_set_aside_signal,
    has_reserved_signal,
    has_sine_die_signal,
)
from services.verticals.legal.ports import LegalDocumentMetadataPort

logger = StructuredLogger.get_logger("business-service.legal.readiness")

READINESS_SOURCE_TYPES = {source_type.value for source_type in LegalSourceType}
AI_READINESS_SECTION_KEYS = {
    "last_order_summary",
    "next_hearing_preparation",
    "missing_untrusted_inputs",
}
T = TypeVar("T")

# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
