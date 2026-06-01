"""Legal readiness source refs workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.readiness.dependencies import *


class LegalReadinessSourceRefsMixin:
    """Internal workflow slice mixed into LegalReadinessService."""

    def _short_text(self, value: Any, *, limit: int = 120) -> str:
        text = " ".join(str(value or "").split())
        return text[:limit].rstrip() if text else "Review overdue obligation"

    def _parse_date(self, value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    def _parse_datetime(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    def _matter_parties(self, matter: dict[str, Any]) -> str:
        representation = matter.get("representation_context") or {}
        if isinstance(representation, dict):
            display = representation.get("display") or {}
            client = display.get("client_name") or matter.get("client_name")
            opponent = display.get("opponent_name") or matter.get("opponent_name")
            if client:
                return f"{client} vs {opponent}" if opponent else str(client)
        petitioners = matter.get("petitioners") or []
        respondents = matter.get("respondents") or []
        client = petitioners[0] if petitioners else matter.get("client_name") or "Client"
        opponent = respondents[0] if respondents else matter.get("opponent_name")
        return f"{client} vs {opponent}" if opponent else client

    def _timeline_source_ref(self, event: dict[str, Any]) -> str:
        return event.get("source_ref") or f"timeline:{event.get('event_id')}"

    def _obligation_source_ref(self, obligation: dict[str, Any]) -> str:
        return obligation.get("source_ref") or f"obligation:{obligation.get('action_id')}"

    def _change_signal_source_refs(self, signals: list[dict[str, Any]]) -> list[str]:
        return [signal.get("source_ref") or f"change_signal:{signal.get('change_id')}" for signal in signals]
