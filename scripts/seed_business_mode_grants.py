"""Seed beta or founding Business Mode access grants.

Dry-run by default:
    python -m scripts.seed_business_mode_grants --grant-type beta --plan professional --days 90

Apply:
    python -m scripts.seed_business_mode_grants --grant-type founding --plan professional --days 365 --apply
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from container import get_container
from models.business_mode.enums import GrantType, PlanCode


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed Business Mode access grants")
    parser.add_argument(
        "--grant-type",
        choices=[item.value for item in GrantType],
        default=GrantType.BETA.value,
    )
    parser.add_argument(
        "--plan",
        choices=[item.value for item in PlanCode],
        default=PlanCode.PROFESSIONAL.value,
    )
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument(
        "--domain",
        default=None,
        help="Optional business domain filter, for example legal",
    )
    parser.add_argument(
        "--status", default=None, help="Optional business status filter"
    )
    parser.add_argument("--reason", default="Business Mode launch access")
    parser.add_argument("--granted-by", default="business_mode_seed_script")
    parser.add_argument(
        "--apply", action="store_true", help="Create grants. Omit for dry-run."
    )
    return parser.parse_args()


def iter_businesses(domain: str | None, status: str | None):
    repo = get_container().business_repo
    page = 1
    while True:
        rows, total = repo.list_businesses(
            status=status, domain=domain, page=page, page_size=200
        )
        for row in rows:
            yield row
        if page * 200 >= total:
            break
        page += 1


def main() -> None:
    args = parse_args()
    container = get_container()
    now = datetime.now(timezone.utc)
    created = 0
    skipped = 0

    for business in iter_businesses(args.domain, args.status):
        business_id = str(business.get("_id") or business.get("business_id") or "")
        if not business_id:
            skipped += 1
            continue
        active_plan, _, _, active_grant = (
            container.business_mode_entitlement_service.resolve_effective_plan(
                business_id,
                now=now,
            )
        )
        if active_grant and container.business_mode_plan_service.plan_rank(
            active_plan
        ) >= container.business_mode_plan_service.plan_rank(args.plan):
            skipped += 1
            continue
        if args.apply:
            container.business_mode_subscription_service.create_access_grant(
                business_id=business_id,
                grant_type=args.grant_type,
                plan_code=args.plan,
                duration_days=args.days,
                granted_by=args.granted_by,
                reason=args.reason,
                starts_at=now,
            )
        created += 1
        print(
            f"{'CREATE' if args.apply else 'WOULD_CREATE'} {business_id} -> {args.plan} {args.grant_type}"
        )

    mode = "applied" if args.apply else "dry-run"
    print(f"Done ({mode}): grants={created}, skipped={skipped}")


if __name__ == "__main__":
    main()
