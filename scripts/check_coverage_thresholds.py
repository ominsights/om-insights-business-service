#!/usr/bin/env python3
"""Enforce the Business Service unit coverage floor from coverage.py JSON."""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Current honest BS unit-only line coverage is 69%. Raise this only after the
# next area-by-area passes move real product boundaries, not through padding.
LINE_FLOOR = 69.0
BRANCH_FLOOR = 50.0


def _pct(covered: int, total: int) -> float:
    if total <= 0:
        return 100.0
    return round((covered / total) * 100, 2)


def main() -> int:
    coverage_path = Path(sys.argv[1] if len(sys.argv) > 1 else "coverage.json")
    payload = json.loads(coverage_path.read_text())
    totals = payload.get("totals") or {}
    line_pct = float(totals.get("percent_covered_display") or totals.get("percent_covered") or 0.0)
    branch_pct = _pct(int(totals.get("covered_branches") or 0), int(totals.get("num_branches") or 0))

    failures = []
    if line_pct < LINE_FLOOR:
        failures.append(f"line coverage {line_pct:.2f}% is below {LINE_FLOOR:.2f}%")
    if branch_pct < BRANCH_FLOOR:
        failures.append(f"branch coverage {branch_pct:.2f}% is below {BRANCH_FLOOR:.2f}%")

    if failures:
        print("[coverage] " + "; ".join(failures), file=sys.stderr)
        return 1

    print(f"[coverage] line={line_pct:.2f}% branch={branch_pct:.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
