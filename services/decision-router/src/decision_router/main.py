import asyncio
from contextlib import asynccontextmanager
import logging
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from decision_router.api.router import api_router
from decision_router.classifiers.laya_classifier import neural_laya_classifier
from decision_router.config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
# Prevent httpx from logging full external request URLs at INFO level
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("decision_router")


async def _periodic_memory_organizer() -> None:
    """Runs MemoryAgent.organize_memories() periodically in the background."""
    interval_s = max(60, int(os.getenv("MEMORY_ORGANIZE_INTERVAL_SECONDS", "1800")))
    await asyncio.sleep(45)
    while True:
        try:
            from contracts.tasks.models import AgentRole
            from decision_router.agents.registry import get_specialist_agent

            mem_agent = get_specialist_agent(AgentRole.MEMORY_AGENT.value)
            if hasattr(mem_agent, "organize_memories"):
                out = await asyncio.to_thread(mem_agent.organize_memories)
                logger.info("Periodic MemoryAgent organization: %s", out.get("summary"))
        except Exception as e:
            logger.debug("Periodic MemoryAgent organization skipped: %s", e)
        await asyncio.sleep(interval_s)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Asynchronously preload Neural Laya weights in background on startup
    if settings.USE_NEURAL_LAYA and neural_laya_classifier.is_available():
        neural_laya_classifier.load_model_background()
    org_task = asyncio.create_task(_periodic_memory_organizer())
    try:
        yield
    finally:
        org_task.cancel()
        try:
            await org_task
        except asyncio.CancelledError:
            pass


def create_app() -> FastAPI:
    app = FastAPI(
        title="AI Workforce - Decision Router",
        description="System One fast intent classification and model dispatcher",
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

    app.include_router(api_router)
    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("decision_router.main:app", host=settings.HOST, port=settings.PORT, reload=settings.DEBUG)
