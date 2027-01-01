from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parent.parent.parent.parent.parent / ".env"


class AutomationSettings(BaseSettings):
    SERVICE_NAME: str = "automation-service"
    PORT: int = 8003
    POLL_INTERVAL_SECONDS: float = 1.0
    TASK_SERVICE_URL: str = "http://localhost:8001"
    ROUTER_SERVICE_URL: str | None = None
    GATEWAY_URL: str | None = None
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    EMBEDDING_MODEL: str = "gemini-embedding-2"
    EMBEDDING_PROVIDER: str = "gemini"
    GEMINI_API_KEY: str | None = None
    MEMORY_DB_PATH: str | None = None
    # Session notes and copies are deleted for good this many days after they were archived. 0 keeps them all.
    ARCHIVE_KEEP_DAYS: int = 3
    # Optional TMDb credentials (kept strictly on the backend; never exposed to Flutter)
    TMDB_API_KEY: str | None = None
    TMDB_READ_ACCESS_TOKEN: str | None = None
    TMDB_BASE_URL: str = "https://api.themoviedb.org/3"
    TMDB_IMAGE_BASE_URL: str = "https://image.tmdb.org/t/p"
    TMDB_CACHE_TTL_SECONDS: int = 86400
    # Optional Google Calendar OAuth 2.0 credentials (strictly backend-only; never exposed to Flutter)
    GOOGLE_CLIENT_ID: str | None = None
    GOOGLE_CLIENT_SECRET: str | None = None
    GOOGLE_REDIRECT_URI: str = "http://127.0.0.1:8000/api/v1/calendar/google/callback"
    GOOGLE_CALENDAR_NAME: str = "AI Workforce"
    GOOGLE_SYNC_INTERVAL_SECONDS: int = 600
    CALENDAR_TOKEN_PATH: str | None = None

    model_config = SettingsConfigDict(
        env_file=(".env", str(_ROOT_ENV)),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = AutomationSettings()
