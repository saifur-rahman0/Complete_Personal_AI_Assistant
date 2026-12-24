import json
import os
import string
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parent.parent.parent.parent.parent / ".env"


class AgentSettings(BaseSettings):
    TASK_SERVICE_URL: str = "http://localhost:8001"
    ROUTER_SERVICE_URL: str = "http://localhost:8002"
    AUTOMATION_SERVICE_URL: str = "http://localhost:8003"
    GATEWAY_URL: str = "http://localhost:8000"
    DEVICE_ID: str = "windows-laptop-01"
    POLL_INTERVAL_SECONDS: float = 2.5
    AWARENESS_INTERVAL_SECONDS: float = 60.0
    REMINDER_CHECK_SECONDS: float = 4.0
    ALLOWED_ROOT_PATHS: str = ""

    # Background Cold File Indexer & Cloud Gemini Embeddings (zero local Ollama PC load)
    COLD_INDEXER_ENABLED: bool = True
    EMBEDDING_PROVIDER: str = "gemini"  # "gemini" (default, cloud 768d) | "ollama" | "none"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_EMBED_MODEL: str = "nomic-embed-text"
    ONLINE_FILE_EMBEDDING: bool = True
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-flash-lite-latest"  # reads pictures the user asks about
    GEMINI_EMBED_MODEL: str = "gemini-embedding-2"
    EMBED_MAX_RPM: int = 8
    EMBED_MAX_RPD: int = 400
    CPU_PAUSE_THRESHOLD: float = 70.0
    INDEX_CONFIG_PATH: str = ""

    model_config = SettingsConfigDict(
        env_file=(".env", str(_ROOT_ENV)),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def _default_index_config_path(self) -> Path:
        if self.INDEX_CONFIG_PATH.strip():
            return Path(self.INDEX_CONFIG_PATH.strip())
        return Path(__file__).resolve().parent.parent.parent / "data" / "indexer_config.json"

    def load_index_preferences(self) -> Dict[str, Any]:
        cfg_path = self._default_index_config_path()
        default_cfg: Dict[str, Any] = {
            "include_paths": [],
            "exclude_paths": [],
            "paused": False,
        }
        try:
            if cfg_path.exists():
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    default_cfg.update({
                        "include_paths": [str(x) for x in raw.get("include_paths", []) if str(x).strip()],
                        "exclude_paths": [str(x) for x in raw.get("exclude_paths", []) if str(x).strip()],
                        "paused": bool(raw.get("paused", False)),
                    })
        except Exception:
            pass
        return default_cfg

    def save_index_preferences(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        cur = self.load_index_preferences()
        if "include_paths" in patch and isinstance(patch["include_paths"], list):
            cur["include_paths"] = [str(x).strip() for x in patch["include_paths"] if str(x).strip()]
        if "exclude_paths" in patch and isinstance(patch["exclude_paths"], list):
            cur["exclude_paths"] = [str(x).strip() for x in patch["exclude_paths"] if str(x).strip()]
        if "paused" in patch and isinstance(patch["paused"], bool):
            cur["paused"] = patch["paused"]
        cfg_path = self._default_index_config_path()
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        return cur

    def get_home_folder(self) -> Optional[Path]:
        """The folder whose loose documents may be read. None when the allowed folders were set by hand."""
        return None if self.ALLOWED_ROOT_PATHS.strip() else Path.home()

    def get_allowed_roots(self) -> List[Path]:
        """Returns the list of canonical paths where filesystem operations are permitted."""
        if self.ALLOWED_ROOT_PATHS.strip():
            raw_paths = [p.strip() for p in self.ALLOWED_ROOT_PATHS.split(",") if p.strip()]
            return [Path(p).resolve() for p in raw_paths]

        # Default safe user locations
        user_home = Path.home()
        defaults = [
            user_home / "Downloads",
            user_home / "Documents",
            user_home / "Desktop",
            user_home / "Videos",
            user_home / "Pictures",
            user_home / "Music",
            Path.cwd().resolve(),
        ]
        roots = [p.resolve() for p in defaults if p.exists()]

        # Also allow non-OS Windows drives (D:\, E:\, F:\...); read_only root listing allowed,
        # while write/delete on direct drive roots and system folders stays blocked by validate_path().
        if sys.platform == "win32":
            sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/").upper()
            for letter in string.ascii_uppercase:
                if f"{letter}:" == sys_drive or letter == "C":
                    continue
                drive_root = Path(f"{letter}:\\")
                try:
                    if drive_root.exists():
                        roots.append(drive_root.resolve())
                except OSError:
                    continue

        # Merge user-added custom paths from Settings
        prefs = self.load_index_preferences()
        seen = {str(r).lower() for r in roots}
        for raw in prefs.get("include_paths", []):
            try:
                p = Path(raw).resolve()
                if p.exists() and str(p).lower() not in seen:
                    seen.add(str(p).lower())
                    roots.append(p)
            except OSError:
                continue
        return roots


settings = AgentSettings()
