"""Architecture boundary tests for future microservice extraction.

These tests are intentionally static. They catch the mistakes that make a
modular monolith hard to split later: repositories importing services, services
opening transport clients, and core code reaching into a concrete vertical.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from contracts.events import EVENT_CONTRACTS
from repositories.ownership import BUSINESS_DB, COLLECTION_OWNERSHIP, MCP_DB, ownership_by_collection
from services.verticals.dispatch import registry
from services.verticals.dispatch.registry import VerticalDispatchRegistration

ROOT = Path(__file__).resolve().parents[1]


def _python_files(*parts: str) -> list[Path]:
    base = ROOT.joinpath(*parts)
    return [path for path in base.rglob("*.py") if "__pycache__" not in path.parts]


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_repositories_do_not_import_service_layer():
    offenders: list[str] = []
    for path in _python_files("repositories"):
        if any(name == "services" or name.startswith("services.") for name in _imports(path)):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_services_do_not_import_fastapi_or_transport_clients():
    forbidden = {"fastapi", "httpx", "boto3", "requests", "threading"}
    allowed = {
        # Dev-only process lock documented in the Legal order-PDF workflow.
        Path("services/verticals/legal/order_pdfs/local_guard.py"),
        # Dev-only launcher used only when strict environments are disabled.
        Path("services/verticals/legal/matters/summary/worker/local_worker.py"),
    }
    offenders: list[str] = []
    for path in _python_files("services"):
        if path.relative_to(ROOT) in allowed:
            continue
        imports = _imports(path)
        if any(name in forbidden or name.split(".")[0] in forbidden for name in imports):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_no_new_flat_root_service_modules():
    root_files = sorted(
        path.name for path in ROOT.joinpath("services").glob("*.py") if path.name not in {"__init__.py"}
    )
    assert root_files == []


def test_service_emitted_outbox_events_are_registered_contracts():
    offenders: list[str] = []
    for path in _python_files("services"):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in {"record_event", "_record_custom_tool_event"}:
                continue
            event_type = next((kw.value for kw in node.keywords if kw.arg == "event_type"), None)
            if isinstance(event_type, ast.Constant) and isinstance(event_type.value, str):
                if event_type.value not in EVENT_CONTRACTS:
                    offenders.append(f"{path.relative_to(ROOT)}:{event_type.value}")
    assert offenders == []


def test_direct_mcp_database_access_stays_in_named_repositories():
    allowed = {
        Path("repositories/tools/mcp_custom_tool_repository.py"),
        Path("repositories/tools/mcp_tool_catalog_repository.py"),
    }
    offenders: list[str] = []
    for path in _python_files("services", "repositories", "adapters"):
        rel = path.relative_to(ROOT)
        text = path.read_text()
        if "mongodb.client" in text and '"mcp-server"' in text and rel not in allowed:
            offenders.append(str(rel))
    assert offenders == []


def test_vertical_dispatchers_use_registry_not_concrete_legal_imports():
    offenders: list[str] = []
    for path in _python_files("services", "verticals", "dispatch"):
        if path.name in {"registry.py", "__init__.py"}:
            continue
        imports = _imports(path)
        if any(name.startswith("services.verticals.legal") for name in imports):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_collection_ownership_has_no_duplicates_and_names_split_targets():
    ownership = ownership_by_collection()
    assert len(ownership) == len(COLLECTION_OWNERSHIP)

    required = {
        (BUSINESS_DB, "businesses"),
        (BUSINESS_DB, "users"),
        (BUSINESS_DB, "documents"),
        (BUSINESS_DB, "knowledge_base_entries"),
        (BUSINESS_DB, "learning_observations"),
        (BUSINESS_DB, "billing_resource_counts"),
        (BUSINESS_DB, "outbox_events"),
        (BUSINESS_DB, "vertical_legal_matters"),
        (MCP_DB, "tools"),
    }
    assert required.issubset(set(ownership))
    assert all(entry.future_service for entry in COLLECTION_OWNERSHIP)


def test_legal_collections_have_ownership_and_setup_index_coverage():
    legal_collections = {
        entry.collection
        for entry in COLLECTION_OWNERSHIP
        if entry.database == BUSINESS_DB and entry.collection.startswith("vertical_legal_")
    }
    setup_script = ROOT.joinpath("scripts", "setup_mongodb_indexes.py").read_text()
    intentionally_runtime_only = set()

    assert "vertical_legal_intelligence_judge_jobs" in legal_collections
    missing_from_setup = sorted(collection for collection in legal_collections if collection not in setup_script)
    assert missing_from_setup == sorted(intentionally_runtime_only)


def test_vertical_dispatch_registry_rejects_duplicate_attention_domains(monkeypatch):
    class Collector:
        domain = "legal"

        def collect_attention(self, business_id: str, *, limit: int):
            return []

    monkeypatch.setattr(
        registry,
        "installed_verticals",
        lambda: (
            VerticalDispatchRegistration(domain="legal", attention_collector_factory=Collector),
            VerticalDispatchRegistration(domain="legal", attention_collector_factory=Collector),
        ),
    )

    with pytest.raises(RuntimeError, match="Duplicate vertical attention collector domain"):
        registry.attention_collectors()


def test_vertical_dispatch_registry_rejects_duplicate_record_scope_types(monkeypatch):
    class Resolver:
        scope_type = "matter"

        def build_context(self, *, business_id: str, record_id: str):
            return {"record_id": record_id}

    monkeypatch.setattr(
        registry,
        "installed_verticals",
        lambda: (
            VerticalDispatchRegistration(domain="legal", record_scope_resolver_factories=(Resolver,)),
            VerticalDispatchRegistration(domain="ca", record_scope_resolver_factories=(Resolver,)),
        ),
    )

    with pytest.raises(RuntimeError, match="Duplicate record scope resolver type"):
        registry.record_scope_resolvers()
