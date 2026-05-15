"""Legal vertical route aggregator.

Keep this package as a map of Legal HTTP workflows. Domain logic belongs in
`services.verticals.legal`, persistence in `repositories.verticals.legal`, and
schemas in `models.verticals.legal`.
"""

from fastapi import APIRouter

from api.verticals.legal.routes.change_signal_routes import (
    router as change_signal_router,
)
from api.verticals.legal.routes.import_routes import router as import_router
from api.verticals.legal.routes.matter_routes import router as matter_router
from api.verticals.legal.routes.obligation_routes import router as obligation_router
from api.verticals.legal.routes.readiness_routes import router as readiness_router
from api.verticals.legal.routes.timeline_routes import router as timeline_router

router = APIRouter()
router.include_router(matter_router)
router.include_router(import_router)
router.include_router(timeline_router)
router.include_router(obligation_router)
router.include_router(change_signal_router)
router.include_router(readiness_router)

__all__ = ["router"]
