from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parent.parent.parent.parent.parent / ".env"


class MCPHubSettings(BaseSettings):
    SERVICE_NAME: str = "mcp-hub"
    HOST: str = "127.0.0.1"
    PORT: int = 8005

    GATEWAY_URL: str = "http://127.0.0.1:8000"
    TASK_SERVICE_URL: str = "http://127.0.0.1:8001"
    ROUTER_SERVICE_URL: str = "http://127.0.0.1:8002"
    AUTOMATION_SERVICE_URL: str = "http://127.0.0.1:8003"
    WEB_RESEARCH_SERVICE_URL: str = "http://127.0.0.1:8004"

    model_config = SettingsConfigDict(
        env_file=(".env", str(_ROOT_ENV)),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = MCPHubSettings()
