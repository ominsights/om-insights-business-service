"""Observe-only LLM judges for Legal intelligence QA.

Judges discover possible semantic drift after CE generates a brief. They run
async after summary completion, never rewrite the brief, and never decide
persistence. If a judge finding repeats in real matters, promote the lesson
through reviewed rules or packet/normalizer changes, not by trusting a single
judge output as fact.
"""

from services.verticals.legal.intelligence.judges.ce_request import (
    build_faithfulness_judge_packet,
    build_faithfulness_judge_payload,
)
from services.verticals.legal.intelligence.judges.ce_response import (
    faithfulness_judge_unavailable,
    parse_faithfulness_judge_response,
)
from services.verticals.legal.intelligence.judges.job_service import create_or_reuse_judge_job
from services.verticals.legal.intelligence.judges.worker import run_faithfulness_judge_job

__all__ = [
    "build_faithfulness_judge_packet",
    "build_faithfulness_judge_payload",
    "create_or_reuse_judge_job",
    "faithfulness_judge_unavailable",
    "parse_faithfulness_judge_response",
    "run_faithfulness_judge_job",
]
