#!/usr/bin/env python3
"""Check that the BS unit-test tree stays lean and story-shaped."""

from __future__ import annotations

import sys
from pathlib import Path

TEST_ROOT = Path("tests")
MAX_TEST_LINES = 1_000
LARGE_FILE_NOTICE_LINES = 500

LEGACY_LARGE_TEST_ALLOWLIST = {
    Path("tests/billing_entitlements/test_plan_enforcement.py"),
    Path("tests/verticals/legal/test_import_service.py"),
    Path("tests/verticals/legal/test_matter_ai_summary_workflow.py"),
    Path("tests/verticals/legal/test_provider_normalization.py"),
}


def _is_empty_test_dir(path: Path) -> bool:
    children = [child for child in path.iterdir() if child.name != "__pycache__"]
    if not children:
        return True
    return all(child.is_dir() and _is_empty_test_dir(child) for child in children)


def main() -> int:
    failures: list[str] = []
    notices: list[str] = []

    for directory in sorted(TEST_ROOT.rglob("*")):
        if not directory.is_dir() or directory.name == "__pycache__":
            continue
        if _is_empty_test_dir(directory):
            failures.append(f"empty test directory: {directory}")

    for placeholder in [*TEST_ROOT.rglob(".keep"), *TEST_ROOT.rglob(".gitkeep")]:
        failures.append(f"placeholder test file: {placeholder}")

    for test_file in sorted(TEST_ROOT.rglob("test_*.py")):
        line_count = sum(1 for _ in test_file.open(encoding="utf-8"))
        if line_count > MAX_TEST_LINES and test_file not in LEGACY_LARGE_TEST_ALLOWLIST:
            failures.append(f"oversized test file without allowlist: {test_file} ({line_count} lines)")
        elif line_count > LARGE_FILE_NOTICE_LINES:
            notices.append(f"large test file to split on touch: {test_file} ({line_count} lines)")

    for notice in notices:
        print(f"[test-hygiene] notice: {notice}")
    if failures:
        for failure in failures:
            print(f"[test-hygiene] {failure}", file=sys.stderr)
        return 1
    print("[test-hygiene] ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
