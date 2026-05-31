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
_COLLECTION_CONSTANT_NAMES = {
    "COLLECTION",
    "COLLECTION_NAME",
    "_COLLECTION_NAME",
    "COUNTS",
    "EVENTS",
}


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


def _string_assignments_by_name(tree: ast.AST) -> dict[str, set[str]]:
    assignments: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        target_nodes: list[ast.expr] = []
        value = None
        if isinstance(node, ast.Assign):
            target_nodes = list(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            target_nodes = [node.target]
            value = node.value
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        for target in target_nodes:
            name = _assignment_name(target)
            if name:
                assignments.setdefault(name, set()).add(value.value)
    return assignments


def _assignment_name(target: ast.expr) -> str | None:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _string_values(node: ast.AST | None, assignments: dict[str, set[str]]) -> set[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.Name):
        return set(assignments.get(node.id, set()))
    if isinstance(node, ast.Attribute):
        return set(assignments.get(node.attr, set()))
    return set()


def _is_collection_constant(name: str) -> bool:
    return name in _COLLECTION_CONSTANT_NAMES or name.endswith("_COLLECTION") or name.endswith("_COLLECTION_NAME")


def _repository_database_for_constant(path: Path, name: str) -> str:
    if path.name.startswith("mcp_") and name.endswith("_COLLECTION"):
        return MCP_DB
    return BUSINESS_DB


def _repository_collections_from_subscript(
    node: ast.Subscript,
    assignments: dict[str, set[str]],
) -> set[tuple[str, str]]:
    discovered: set[tuple[str, str]] = set()
    if isinstance(node.value, ast.Attribute) and node.value.attr == "db":
        for collection in _string_values(node.slice, assignments):
            discovered.add((BUSINESS_DB, collection))
        return discovered
    if isinstance(node.value, ast.Subscript):
        database_values = _string_values(node.value.slice, assignments)
        if isinstance(node.value.value, ast.Attribute) and node.value.value.attr == "client":
            for database in database_values:
                for collection in _string_values(node.slice, assignments):
                    discovered.add((database, collection))
    return discovered


def discover_repository_collection_names() -> set[tuple[str, str]]:
    return set(discover_repository_collection_sources())


def discover_repository_collection_sources() -> dict[tuple[str, str], set[Path]]:
    discovered: dict[tuple[str, str], set[Path]] = {}
    for path in _python_files("repositories"):
        if path.name == "ownership.py":
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        assignments = _string_assignments_by_name(tree)
        for name, values in assignments.items():
            if _is_collection_constant(name):
                database = _repository_database_for_constant(path, name)
                for value in values:
                    discovered.setdefault((database, value), set()).add(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Subscript):
                for database_collection in _repository_collections_from_subscript(node, assignments):
                    discovered.setdefault(database_collection, set()).add(path)
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in {"get_collection", "ensure_collection_exists"} or not node.args:
                continue
            for collection in _string_values(node.args[0], assignments):
                discovered.setdefault((BUSINESS_DB, collection), set()).add(path)
    return discovered


def _expected_repository_package(path: Path) -> str:
    rel = path.relative_to(ROOT)
    parts = rel.parts
    if parts[:3] == ("repositories", "verticals", "legal"):
        return "repositories.verticals.legal"
    if parts[:2] == ("repositories", "billing_entitlements"):
        return "repositories.billing_entitlements"
    if parts[:2] == ("repositories", "business_profile"):
        return "repositories.business_profile"
    if parts[:2] == ("repositories", "chat_sessions"):
        return "repositories.chat_sessions"
    if parts[:2] == ("repositories", "common"):
        return "repositories.common"
    if parts[:2] == ("repositories", "documents"):
        return "repositories.documents"
    if parts[:2] == ("repositories", "identity"):
        return "repositories.identity"
    if parts[:2] == ("repositories", "knowledge_base"):
        return "repositories.knowledge_base"
    if parts[:2] == ("repositories", "learning_observations"):
        return "repositories.learning_observations"
    if parts[:2] == ("repositories", "tools"):
        return "repositories.tools"
    return ".".join(parts[:-1])


def _owner_token_matches(owner: str, token: str) -> bool:
    return token == owner or token.startswith(f"{owner}.") or owner.startswith(f"{token}.")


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
        assignments = _string_assignments_by_name(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in {"record_event", "_record_custom_tool_event"}:
                continue
            event_type = next((kw.value for kw in node.keywords if kw.arg == "event_type"), None)
            for value in _string_values(event_type, assignments):
                if value not in EVENT_CONTRACTS:
                    offenders.append(f"{path.relative_to(ROOT)}:{value}")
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


def test_collection_ownership_entries_have_valid_metadata():
    allowed_future_targets = {
        "mcp-server",
        "platform-event-bus",
        "retrieval-store-or-file-processing-service",
    }
    for entry in COLLECTION_OWNERSHIP:
        assert entry.database.strip()
        assert entry.collection.strip()
        assert entry.owner.strip()
        assert entry.package.strip()
        assert entry.allowed_writers
        assert entry.allowed_readers
        assert entry.future_service.strip()
        assert " " not in entry.future_service
        assert entry.future_service.endswith("-service") or entry.future_service in allowed_future_targets
        assert all(token.strip() and token == token.strip() for token in entry.allowed_writers)
        assert all(token.strip() and token == token.strip() for token in entry.allowed_readers)


def test_repository_collection_names_are_registered_in_ownership_map():
    discovered = discover_repository_collection_names()
    registered = {(entry.database, entry.collection) for entry in COLLECTION_OWNERSHIP}
    assert discovered - registered == set()


def test_collection_owner_package_matches_repository_location():
    ownership = ownership_by_collection()
    discovered_sources = discover_repository_collection_sources()
    allowed_transitions = {
        (BUSINESS_DB, "document_chunks"),
        (MCP_DB, "tools"),
    }
    offenders: list[str] = []
    for database_collection, paths in discovered_sources.items():
        if database_collection in allowed_transitions:
            continue
        entry = ownership[database_collection]
        expected_packages = {_expected_repository_package(path) for path in paths}
        for expected_package in expected_packages:
            if expected_package == "repositories.billing_entitlements":
                if not entry.package.startswith(expected_package):
                    offenders.append(f"{database_collection}:{entry.package}!~{expected_package}")
            elif entry.package != expected_package:
                offenders.append(f"{database_collection}:{entry.package}!={expected_package}")
    assert offenders == []


def test_collection_ownership_has_explicit_split_boundaries_for_core_query_and_legal():
    ownership = ownership_by_collection()

    for collection in {
        "vertical_legal_action_ledger",
        "vertical_legal_ai_extraction_runs",
        "vertical_legal_change_signals",
        "vertical_legal_court_snapshots",
        "vertical_legal_deleted_matters",
        "vertical_legal_intelligence_judge_jobs",
        "vertical_legal_intelligence_observations",
        "vertical_legal_intelligence_rules",
        "vertical_legal_matter_ai_summaries",
        "vertical_legal_matter_source_ledger",
        "vertical_legal_matter_timeline",
        "vertical_legal_matters",
        "vertical_legal_readiness_packets",
    }:
        entry = ownership[(BUSINESS_DB, collection)]
        assert entry.owner == "verticals.legal"
        assert entry.package == "repositories.verticals.legal"
        assert entry.future_service == "legal-service"

    chat_sessions = ownership[(BUSINESS_DB, "chat_sessions")]
    assert chat_sessions.owner == "chat_sessions"
    assert "ask_ai" in chat_sessions.allowed_writers
    assert chat_sessions.future_service == "chat-sessions-service"

    for collection in ("documents", "projects"):
        entry = ownership[(BUSINESS_DB, collection)]
        assert entry.owner == "documents"
        assert "ask_ai" in entry.allowed_readers
        assert "legal" in entry.allowed_readers
        assert "ask_ai" not in entry.allowed_writers
        assert "legal" not in entry.allowed_writers


def test_cross_owner_collection_access_is_named_not_wildcarded():
    offenders: list[str] = []
    for entry in COLLECTION_OWNERSHIP:
        tokens = (*entry.allowed_writers, *entry.allowed_readers)
        if any(token in {"*", "all", "any"} for token in tokens):
            offenders.append(f"{entry.database}.{entry.collection}")
        if not any(_owner_token_matches(entry.owner, writer) for writer in entry.allowed_writers):
            if entry.collection != "outbox_events":
                offenders.append(f"{entry.database}.{entry.collection}:missing-owner-writer")
    assert offenders == []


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
