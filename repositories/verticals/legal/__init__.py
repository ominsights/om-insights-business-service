"""Legal vertical repository public surface.

Legal persistence is grouped by workflow under `matters/`, `readiness/`, and
`common/`. Callers should import public classes from this package so internal
workflow folders can keep evolving without leaking path details.
"""

from repositories.verticals.legal.intelligence import LegalIntelligenceJudgeJobRepository, LegalIntelligenceRepository
from repositories.verticals.legal.matters.ai_extraction import (
    LegalAIExtractionRunRepository,
)
from repositories.verticals.legal.matters.court_records import (
    LegalChangeSignalRepository,
    LegalCourtSnapshotRepository,
)
from repositories.verticals.legal.matters.lifecycle import LegalMatterRepository
from repositories.verticals.legal.matters.source_ledger import MatterSourceLedgerRepository
from repositories.verticals.legal.matters.summary import LegalMatterAISummaryRepository
from repositories.verticals.legal.matters.timeline import (
    LegalActionLedgerRepository,
    LegalTimelineRepository,
)
from repositories.verticals.legal.readiness import LegalReadinessPacketRepository

__all__ = [
    "LegalAIExtractionRunRepository",
    "LegalActionLedgerRepository",
    "LegalChangeSignalRepository",
    "LegalCourtSnapshotRepository",
    "LegalIntelligenceJudgeJobRepository",
    "LegalIntelligenceRepository",
    "LegalMatterRepository",
    "LegalMatterAISummaryRepository",
    "LegalReadinessPacketRepository",
    "LegalTimelineRepository",
    "MatterSourceLedgerRepository",
]
