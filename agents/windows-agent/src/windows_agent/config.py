import os
import string
import sys
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    TASK_SERVICE_URL: str = "http://localhost:8001"
    ROUTER_SERVICE_URL: str = "http://localhost:8002"
    GATEWAY_URL: str = "http://localhost:8000"
    DEVICE_ID: str = "windows-laptop-01"
    POLL_INTERVAL_SECONDS: float = 2.5
    AWARENESS_INTERVAL_SECONDS: float = 60.0
    ALLOWED_ROOT_PATHS: str = ""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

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

        # Also allow user subfolders on mounted non-OS Windows drives (e.g. D:\, E:\, F:\);
        # validate_path() still blocks direct drive roots (F:\) and system paths.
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
        return roots


settings = AgentSettings()
