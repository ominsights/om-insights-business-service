"""Create async Legal faithfulness judge jobs safely.

This helper keeps job creation separate from summary completion. Its only job is
dedupe and durable workflow state. It does not call CE and does not decide
whether the judge finding is true.
"""

from __future__ import annotations

from typing import Any


def create_or_reuse_judge_job(
    *,
    repository,
    business_id: str,
    matter_id: str,
    summary_id: str,
    observation_id: str | None,
    generation_mode: str,
    research_policy: str,
    source_packet_hash: str | None,
    judge_packet: dict[str, Any],
) -> tuple[dict[str, Any], bool] | tuple[None, bool]:
    """Create one judge job if no non-terminal job already exists."""

    if not repository:
        return None, False
    return repository.create_or_reuse(
        business_id=business_id,
        matter_id=matter_id,
        summary_id=summary_id,
        observation_id=observation_id,
        generation_mode=generation_mode,
        research_policy=research_policy,
        source_packet_hash=source_packet_hash,
        judge_packet=judge_packet,
    )
