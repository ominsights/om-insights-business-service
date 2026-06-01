"""Internal DTOs for Legal public trust notices."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

LegalNoticeSeverity = Literal["info", "warning", "high"]
LegalNoticeAction = Literal["retry", "wait", "review_sources", "none"]


@dataclass(frozen=True)
class LegalUserNotice:
    """A notice that is safe to expose in lawyer-facing Legal screens."""

    code: str
    severity: LegalNoticeSeverity
    message: str
    action: LegalNoticeAction = "none"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)
