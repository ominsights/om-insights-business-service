"""Legal dashboard summary models.

Dashboard DTOs are summary-only contracts for command-center queues. They avoid
pulling full matter, obligation, or timeline response models into dashboard code.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from models.verticals.legal.enums import LegalCaseLifecycleState, LegalObligationRelevance


class LegalDashboardMatterSummary(BaseModel):
    """Matter row for the legal morning dashboard."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    matter_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=240)
    court_name: str | None = Field(default=None, max_length=240)
    cnr_number: str | None = Field(default=None, max_length=80)
    next_date: str | None = Field(default=None, max_length=40)
    hearing_purpose: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, max_length=80)
    sync_status: str | None = Field(default=None, max_length=80)
    lifecycle_state: LegalCaseLifecycleState | None = None
    action_label: str = Field(default="Open matter", max_length=80)
    last_synced_at: datetime | None = None


class LegalDashboardObligationSummary(BaseModel):
    """Obligation row for dashboard-level attention queues."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    action_id: str | None = Field(default=None, max_length=120)
    matter_id: str = Field(min_length=1, max_length=120)
    matter_title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=1000)
    lawyer_action: str | None = Field(default=None, max_length=160)
    due_date: str | None = Field(default=None, max_length=40)
    days_overdue: int | None = None
    priority: str | None = Field(default=None, max_length=40)
    relevance: LegalObligationRelevance = LegalObligationRelevance.unknown


class LegalDashboardCoverageGaps(BaseModel):
    """Document and proof coverage numbers shown on the legal dashboard."""

    matters_without_order_pdf: int = Field(default=0, ge=0)
    linked_order_pdfs: int = Field(default=0, ge=0)
    processed_order_pdfs: int = Field(default=0, ge=0)
    unprocessed_order_pdfs: int = Field(default=0, ge=0)
    obligations_without_proof: int = Field(default=0, ge=0)


class LegalDashboardSummaryResponse(BaseModel):
    """Server-owned summary contract for the Legal command center."""

    model_config = ConfigDict(use_enum_values=True)

    as_of: datetime
    matter_count: int = Field(default=0, ge=0)
    summarized_matter_count: int = Field(default=0, ge=0)
    active_matter_count: int = Field(default=0, ge=0)
    disposed_needing_action_count: int = Field(default=0, ge=0)
    today: list[LegalDashboardMatterSummary] = Field(default_factory=list, max_length=10)
    this_week: list[LegalDashboardMatterSummary] = Field(default_factory=list, max_length=10)
    upcoming: list[LegalDashboardMatterSummary] = Field(default_factory=list, max_length=10)
    stale_listings: list[LegalDashboardMatterSummary] = Field(default_factory=list, max_length=10)
    overdue_obligations: list[LegalDashboardObligationSummary] = Field(default_factory=list, max_length=10)
    unreviewed_obligations: list[LegalDashboardObligationSummary] = Field(default_factory=list, max_length=10)
    court_updates: list[LegalDashboardMatterSummary] = Field(default_factory=list, max_length=10)
    stale_listing_count: int = Field(default=0, ge=0)
    overdue_obligation_count: int = Field(default=0, ge=0)
    unreviewed_count: int = Field(default=0, ge=0)
    court_updates_count: int = Field(default=0, ge=0)
    coverage_gaps: LegalDashboardCoverageGaps = Field(default_factory=LegalDashboardCoverageGaps)
    last_activity_at: datetime | None = None
