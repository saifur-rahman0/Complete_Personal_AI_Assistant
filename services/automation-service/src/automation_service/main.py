import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from automation_service.api.routes import calendar_router, entertainment_router, file_index_router, jobs_router, memory_router, notes_router, reminders_router, timeline_router, todos_router
from automation_service.config import settings
from automation_service.domain.calendar_sync import calendar_sync_service
from automation_service.domain.memory_store import contextual_memory_store
from automation_service.domain.scheduler import reminder_scheduler
from automation_service.repository.sqlite_jobs import job_runner
from contracts.memory.models import MemoryConsolidateRequest

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("automation_service")


async def reminder_monitor_loop():
    """Background task checking due reminders and running periodic cognitive memory consolidation."""
    ticks = 0
    seen_due_ids: set[str] = set()
    while True:
        try:
            due = reminder_scheduler.check_due_reminders()
            current_due_ids = {r.id for r in due}
            newly_reported = current_due_ids - seen_due_ids
            if newly_reported:
                logger.info(f"[MONITOR] {len(newly_reported)} reminder(s) newly due (total due: {len(due)}).")
            seen_due_ids = current_due_ids
            ticks += 1
            if ticks % 60 == 0:
                job_runner.tick()
            if ticks % max(60, int(settings.GOOGLE_SYNC_INTERVAL_SECONDS)) == 0:
                if calendar_sync_service.get_status().get("connected"):
                    try:
                        await asyncio.to_thread(calendar_sync_service.sync_now)
                    except Exception as exc:
                        logger.warning(f"Periodic Google Calendar sync failed: {exc}")
            if ticks >= 1800:
                ticks = 0
                contextual_memory_store.consolidate(MemoryConsolidateRequest())
                if settings.ARCHIVE_KEEP_DAYS > 0:
                    contextual_memory_store.clean_archive(
                        confirmed=True, older_than_days=settings.ARCHIVE_KEEP_DAYS, by="The upkeep"
                    )
        except Exception as e:
            logger.error(f"Error checking due reminders: {e}", exc_info=True)
        await asyncio.sleep(settings.POLL_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info(f"Starting {settings.SERVICE_NAME} on port {settings.PORT}...")
    monitor_task = asyncio.create_task(reminder_monitor_loop())
    try:
        yield
    finally:
        logger.info(f"Shutting down {settings.SERVICE_NAME}...")
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="AI Workforce — Automation Service",
    description="Task scheduling, reminder triggers, and contextual memory service.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(reminders_router)
app.include_router(todos_router)
app.include_router(notes_router)
app.include_router(memory_router)
app.include_router(file_index_router)
app.include_router(jobs_router)
app.include_router(entertainment_router)
app.include_router(timeline_router)
app.include_router(calendar_router)


@app.get("/health", tags=["system"])
def health_check():
    return {
        "status": "ok",
        "service": settings.SERVICE_NAME,
        "port": settings.PORT,
    }
