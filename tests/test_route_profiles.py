from __future__ import annotations

import pytest

from app_bootstrap.factory import create_app


def _paths(app) -> set[str]:
    return {route.path for route in app.routes}


def _method_paths(app) -> set[tuple[str, str]]:
    method_paths: set[tuple[str, str]] = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        for method in getattr(route, "methods", set()) or set():
            if method not in {"HEAD", "OPTIONS"}:
                method_paths.add((method, path))
    return method_paths


def test_full_profile_matches_current_app_route_count():
    default_app = create_app()
    full_app = create_app("full")

    assert len(default_app.routes) == 142
    assert len(full_app.routes) == 142
    assert _paths(default_app) == _paths(full_app)


def test_core_profile_includes_system_and_core_routes():
    app = create_app("core")
    paths = _paths(app)
    method_paths = _method_paths(app)

    assert "/" in paths
    assert "/health" in paths
    assert "/health/ready" in paths
    assert "/.well-known/jwks.json" in paths
    assert ("GET", "/v1/auth/me") in method_paths
    assert ("GET", "/v1/businesses/me/documents") in method_paths
    assert ("POST", "/v1/businesses/me/knowledge-base") in method_paths
    assert ("GET", "/v1/admin/businesses") in method_paths


def test_core_profile_excludes_query_and_legal_routes():
    method_paths = _method_paths(create_app("core"))

    assert ("POST", "/v1/query") not in method_paths
    assert ("GET", "/v1/sessions") not in method_paths
    assert ("GET", "/v1/businesses/me/verticals/legal/matters") not in method_paths


def test_core_query_and_legal_profiles_partition_full_v1_routes():
    full_v1 = {route for route in _method_paths(create_app("full")) if route[1].startswith("/v1")}
    profile_routes = {
        "core": {route for route in _method_paths(create_app("core")) if route[1].startswith("/v1")},
        "query": {route for route in _method_paths(create_app("query")) if route[1].startswith("/v1")},
        "legal": {route for route in _method_paths(create_app("legal")) if route[1].startswith("/v1")},
    }

    assert set().union(*profile_routes.values()) == full_v1
    for profile, routes in profile_routes.items():
        other_routes = set().union(
            *(other for other_profile, other in profile_routes.items() if other_profile != profile)
        )
        assert routes.isdisjoint(other_routes), profile


def test_query_profile_includes_only_query_and_session_routes():
    app = create_app("query")
    paths = _paths(app)
    method_paths = _method_paths(app)

    assert "/health" not in paths
    assert ("POST", "/v1/query") in method_paths
    assert ("GET", "/v1/query/session/{session_id}/summary") in method_paths
    assert ("GET", "/v1/sessions") in method_paths
    assert ("GET", "/v1/sessions/{session_id}") in method_paths
    assert ("POST", "/v1/sessions") in method_paths
    assert ("DELETE", "/v1/sessions/cleanup") in method_paths
    assert ("PATCH", "/v1/sessions/{session_id}/title") in method_paths
    assert ("DELETE", "/v1/sessions/{session_id}") in method_paths
    assert not any(path.startswith("/v1/auth") for path in paths)
    assert not any(path.startswith("/v1/businesses/me/verticals/legal") for path in paths)
    assert not any(path.startswith("/v1/admin") for path in paths)


def test_legal_profile_includes_only_legal_vertical_routes():
    app = create_app("legal")
    paths = _paths(app)
    method_paths = _method_paths(app)

    assert "/health" not in paths
    assert ("GET", "/v1/businesses/me/verticals/legal/matters") in method_paths
    assert ("POST", "/v1/businesses/me/verticals/legal/matters/import-cnr/preview") in method_paths
    assert ("GET", "/v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/latest") in method_paths
    assert (
        "PATCH",
        "/v1/businesses/me/verticals/legal/matters/{matter_id}/readiness/{packet_id}/feedback",
    ) in method_paths
    assert ("POST", "/v1/query") not in method_paths
    assert ("GET", "/v1/sessions") not in method_paths
    assert not any(path.startswith("/v1/auth") for path in paths)
    assert not any("/provider-proofs/" in path for path in paths)


def test_invalid_route_profile_fails_fast():
    with pytest.raises(ValueError):
        create_app("grouped-lambda")
