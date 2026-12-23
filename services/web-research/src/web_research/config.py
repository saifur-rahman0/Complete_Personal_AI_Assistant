from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parent.parent.parent.parent.parent / ".env"


class WebResearchSettings(BaseSettings):
    SERVICE_NAME: str = "web-research"
    PORT: int = 8004
    REQUEST_TIMEOUT_SECONDS: float = 8.0
    MAX_CONTENT_LENGTH_BYTES: int = 1_000_000
    USER_AGENT: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    # Wikipedia refuses automated clients that give no contact address. Set a project URL or an email here to use it;
    # it is sent to Wikipedia with every search. Empty means Wikipedia is skipped.
    WIKIPEDIA_CONTACT: str = ""
    # Disabled by default to prevent PC hang from local Ollama; uses Gemini cloud synthesis when key is set
    USE_OLLAMA: bool = False
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-flash-lite-latest"

    model_config = SettingsConfigDict(
        env_file=(".env", str(_ROOT_ENV)),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = WebResearchSettings()
