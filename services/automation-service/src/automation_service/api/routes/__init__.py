from automation_service.api.routes.calendar import router as calendar_router
from automation_service.api.routes.entertainment import router as entertainment_router
from automation_service.api.routes.file_index import router as file_index_router
from automation_service.api.routes.jobs import router as jobs_router
from automation_service.api.routes.memory import router as memory_router
from automation_service.api.routes.notes import router as notes_router
from automation_service.api.routes.reminders import router as reminders_router
from automation_service.api.routes.timeline import router as timeline_router
from automation_service.api.routes.todos import router as todos_router

__all__ = [
    "calendar_router",
    "reminders_router",
    "memory_router",
    "file_index_router",
    "jobs_router",
    "notes_router",
    "todos_router",
    "entertainment_router",
    "timeline_router",
]
