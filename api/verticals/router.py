"""Version-neutral router for vertical-specific Business Service APIs."""

from fastapi import APIRouter

from api.verticals.legal.router import router as legal_router

vertical_router = APIRouter(prefix="/businesses/me/verticals")
vertical_router.include_router(legal_router, prefix="/legal", tags=["vertical:legal"])
