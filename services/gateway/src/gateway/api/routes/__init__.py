from fastapi import APIRouter
from gateway.api.routes.agents import router as agents_router
from gateway.api.routes.calendar import router as calendar_router
from gateway.api.routes.chats import router as chats_router
from gateway.api.routes.devices import router as devices_router
from gateway.api.routes.dispatch import router as dispatch_router
from gateway.api.routes.entertainment import router as entertainment_router
from gateway.api.routes.files import router as files_router
from gateway.api.routes.health import router as health_router
from gateway.api.routes.memory import router as memory_router
from gateway.api.routes.notes import router as notes_router
from gateway.api.routes.reminders import router as reminders_router
from gateway.api.routes.research import router as research_router
from gateway.api.routes.stream import router as stream_router
from gateway.api.routes.sync import router as sync_router
from gateway.api.routes.tasks import router as tasks_router
from gateway.api.routes.timeline import router as timeline_router
from gateway.api.routes.visuals import router as visuals_router
from gateway.api.routes.voice import router as voice_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(dispatch_router)
api_router.include_router(agents_router)
api_router.include_router(chats_router)
api_router.include_router(files_router)
api_router.include_router(tasks_router)
api_router.include_router(reminders_router)
api_router.include_router(notes_router)
api_router.include_router(entertainment_router)
api_router.include_router(timeline_router)
api_router.include_router(calendar_router)
api_router.include_router(memory_router)
api_router.include_router(research_router)
api_router.include_router(devices_router)
api_router.include_router(sync_router)
api_router.include_router(stream_router)
api_router.include_router(voice_router)
api_router.include_router(visuals_router)
