"""Manual AP/Telangana eCourtsIndia validation matrix.

This script is intentionally not a pytest test. It calls the live provider,
consumes provider credits, and depends on external court-provider availability.

Run from the Business Service repo root:

    .venv/bin/python tests/verticals/legal/live_provider_validation.py

Set LEGAL_ECOURTS_INDIA_API_TOKEN or enter the token at the prompt.
"""

from __future__ import annotations

import asyncio
import getpass
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api.verticals.legal.adapters.ecourts_india_adapter import EcourtsIndiaCourtDataAdapter
from api.verticals.legal.adapters.exceptions import LegalProviderError
from config.settings import Settings


@dataclass(frozen=True)
class ValidationCase:
    label: str
    cnr: str
    expected: str


VALIDATION_CASES: tuple[ValidationCase, ...] = (
    ValidationCase("AP HC active rich orders", "APHC010571632023", "active_hc_orders"),
    ValidationCase("AP HC active sparse next date", "APHC010000022023", "active_hc_orders_missing_next_date"),
    ValidationCase("AP HC disposed with orders/judgment", "APHC010654082016", "disposed_hc_orders"),
    ValidationCase("TG district active future date", "TSHC040005022025", "active_telangana_district_future_next_date"),
    ValidationCase("TG district active long timeline", "TSHC010000012023", "active_telangana_district_long_timeline"),
    ValidationCase("Invalid CNR safe failure", "TSHC999999992026", "invalid"),
)


def _provider_token() -> str:
    token = os.getenv("LEGAL_ECOURTS_INDIA_API_TOKEN", "").strip()
    if token:
        return token
    return getpass.getpass("LEGAL_ECOURTS_INDIA_API_TOKEN: ").strip()


def _settings(token: str) -> Settings:
    return Settings(
        legal_ecourts_india_api_token=token,
        legal_ecourts_india_auth_mode=os.getenv("LEGAL_ECOURTS_INDIA_AUTH_MODE", "bearer"),
        legal_ecourts_india_timeout_seconds=float(os.getenv("LEGAL_ECOURTS_INDIA_TIMEOUT_SECONDS", "20")),
        legal_provider_proof_enabled=True,
    )


async def _validate_case(adapter: EcourtsIndiaCourtDataAdapter, case: ValidationCase) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        result = await adapter.fetch_case_by_cnr(
            case.cnr,
            request_id=f"phase-lock-{case.cnr}",
            include_raw=False,
        )
    except LegalProviderError as exc:
        return {
            "label": case.label,
            "expected": case.expected,
            "cnr": case.cnr,
            "ok": case.expected == "invalid" and exc.code == "LEGAL_PROVIDER_NOT_FOUND",
            "latency_seconds": round(time.perf_counter() - started, 2),
            "error_code": exc.code,
            "status_code": exc.status_code,
            "message": exc.message,
        }

    matter = result.get("matter")
    warnings = [warning.model_dump(mode="json") for warning in result.get("warnings") or []]
    warning_codes = [warning.get("code") for warning in warnings]
    row = {
        "label": case.label,
        "expected": case.expected,
        "cnr": case.cnr,
        "ok": True,
        "latency_seconds": round(time.perf_counter() - started, 2),
        "court": getattr(matter, "court_name", None),
        "status": str(getattr(matter, "status", None)),
        "stage": getattr(matter, "stage", None),
        "case_number": getattr(matter, "case_number", None),
        "next_date": getattr(matter, "next_date", None),
        "filing_date": getattr(matter, "filing_date", None),
        "timeline_count": len(result.get("timeline_events") or []),
        "order_count": len(result.get("orders") or []),
        "change_signal_count": len(result.get("change_signals") or []),
        "warning_codes": warning_codes,
    }

    if case.expected == "active_hc_orders":
        row["ok"] = row["status"] == "PENDING" and row["order_count"] >= 1 and row["timeline_count"] >= 1
    elif case.expected == "active_hc_orders_missing_next_date":
        row["ok"] = row["status"] == "PENDING" and row["order_count"] >= 1 and "FIELD_MISSING" in warning_codes
    elif case.expected == "disposed_hc_orders":
        row["ok"] = row["status"] == "DISPOSED" and row["order_count"] >= 1
    elif case.expected == "active_telangana_district_future_next_date":
        row["ok"] = row["status"] == "PENDING" and bool(row["next_date"]) and str(row["court"] or "").upper() != "APHC"
    elif case.expected == "active_telangana_district_long_timeline":
        row["ok"] = row["status"] == "PENDING" and row["timeline_count"] >= 10 and str(row["court"] or "").upper() != "APHC"
    elif case.expected == "invalid":
        row["ok"] = False

    return row


async def main() -> int:
    token = _provider_token()
    if not token:
        print("LEGAL_ECOURTS_INDIA_API_TOKEN is required", file=sys.stderr)
        return 2

    adapter = EcourtsIndiaCourtDataAdapter(_settings(token))
    rows = [await _validate_case(adapter, case) for case in VALIDATION_CASES]
    print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))
    return 0 if all(row["ok"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
