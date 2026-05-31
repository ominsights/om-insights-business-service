from __future__ import annotations

from types import SimpleNamespace

from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.container import LegalVerticalContainer
from services.verticals.legal.core_dependencies import LegalCoreDependencies


def _core_dependencies() -> LegalCoreDependencies:
    mongodb = SimpleNamespace(auto_create_indexes=False)
    return LegalCoreDependencies(
        mongodb=mongodb,  # type: ignore[arg-type]
        document_repo=SimpleNamespace(),
        project_repo=SimpleNamespace(),
        document_service=SimpleNamespace(),
        project_service=SimpleNamespace(),
        document_processing_trigger_service=SimpleNamespace(),
        resource_counter_service=SimpleNamespace(),
        context_engine=SimpleNamespace(),
    )


def test_legal_container_uses_explicit_core_dependencies():
    core_dependencies = _core_dependencies()

    container = LegalVerticalContainer(
        core_dependencies=core_dependencies,
        settings=LegalVerticalSettings(environment="test", provider_sync_enabled=False),
    )

    assert not hasattr(container, "_core")
    assert container.repository.mongodb is core_dependencies.mongodb
    assert container.legal_intelligence_judge_job_repository.mongodb is core_dependencies.mongodb
    assert container.readiness_service.document_repository is core_dependencies.document_repo
