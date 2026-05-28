"""Route-facing Legal provider sync service facade."""

from __future__ import annotations

from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtSnapshotRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
    MatterSourceLedgerRepository,
)
from services.verticals.legal.ports.outbound import LegalCourtDataProvider
from services.verticals.legal.sync.diffing import LegalMatterSyncDiffingMixin
from services.verticals.legal.sync.mapping import LegalMatterSyncMappingMixin
from services.verticals.legal.sync.refresh import LegalMatterSyncRefreshMixin


class LegalMatterSyncService(
    LegalMatterSyncRefreshMixin,
    LegalMatterSyncDiffingMixin,
    LegalMatterSyncMappingMixin,
):
    """Checks provider data on demand and records reviewable deltas."""

    def __init__(
        self,
        matter_repository: LegalMatterRepository,
        snapshot_repository: LegalCourtSnapshotRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
        change_signal_repository: LegalChangeSignalRepository,
        court_data_provider: LegalCourtDataProvider | None,
        matter_source_ledger_repository: MatterSourceLedgerRepository | None = None,
    ):
        self.matter_repository = matter_repository
        self.snapshot_repository = snapshot_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository
        self.change_signal_repository = change_signal_repository
        self.court_data_provider = court_data_provider
        self.matter_source_ledger_repository = matter_source_ledger_repository
