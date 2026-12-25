from fastapi import APIRouter
from decision_router.api.routes.agents import router as agents_router
from decision_router.api.routes.health import router as health_router
from decision_router.api.routes.route import router as route_router
from decision_router.api.routes.screen import router as screen_router
from decision_router.api.routes.voice import router as voice_router
from decision_router.api.routes.workflows import router as workflows_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(route_router)
api_router.include_router(voice_router)
api_router.include_router(agents_router)
api_router.include_router(workflows_router)
api_router.include_router(screen_router)
