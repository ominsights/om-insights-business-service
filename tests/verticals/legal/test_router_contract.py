import re
from uuid import uuid4

import pytest
from fastapi import FastAPI

from api.verticals.legal.router import router
from api.verticals.legal.routes.common import OPAQUE_ID_PATH_PATTERN
from models.verticals.legal import MatterStatus
from services.verticals.legal.policies.matter_status_policy import (
    activates_matter_capacity,
    is_system_managed_matter_status,
)


@pytest.mark.parametrize(
    "identifier",
    [
        str(uuid4()),
        "demo_legal_case_overdue",
        "demo_legal_case_readiness",
        "demo_legal_case_change_signal",
        "snapshot_demo_legal_case_overdue",
    ],
)
def test_legal_route_ids_accept_uuid_and_demo_slugs(identifier):
    assert re.fullmatch(OPAQUE_ID_PATH_PATTERN, identifier)


@pytest.mark.parametrize(
    "identifier",
    [
        "",
        "ab",
        "../secret",
        "demo.legal.case",
        "case with space",
        "x" * 97,
    ],
)
def test_legal_route_ids_reject_unsafe_values(identifier):
    assert not re.fullmatch(OPAQUE_ID_PATH_PATTERN, identifier)


@pytest.mark.parametrize(
    "current_status,requested_status,expected",
    [
        (MatterStatus.disposed, MatterStatus.active, True),
        ("disposed", "stayed", True),
        (MatterStatus.active, MatterStatus.stayed, False),
        (MatterStatus.stayed, MatterStatus.active, False),
        (MatterStatus.active, MatterStatus.disposed, False),
        (MatterStatus.inactive_over_limit, MatterStatus.active, False),
        (MatterStatus.disposed, None, False),
    ],
)
def test_active_matter_transition_gate_only_runs_when_capacity_is_added(
    current_status,
    requested_status,
    expected,
):
    assert activates_matter_capacity(current_status, requested_status) is expected


@pytest.mark.parametrize(
    "status_value,expected",
    [
        (MatterStatus.inactive_over_limit, True),
        ("inactive_over_limit", True),
        (MatterStatus.active, False),
        ("disposed", False),
        (None, False),
    ],
)
def test_inactive_over_limit_is_system_managed_route_status(status_value, expected):
    assert is_system_managed_matter_status(status_value) is expected


def test_provider_proof_debug_routes_are_not_registered():
    app = FastAPI()
    app.include_router(router, prefix="/v1/businesses/me/verticals/legal")

    paths = {route.path for route in app.routes}

    assert not any("/provider-proofs/" in path for path in paths)
