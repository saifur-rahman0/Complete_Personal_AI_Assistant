"""Repo-wide test isolation: must run before any service module is imported."""

import os
from pathlib import Path
import tempfile

# Tests must never touch the real assistant database, personality file, or paid/limited API quota.
_TEST_HOME = Path(tempfile.mkdtemp(prefix="ai_workforce_tests_"))
os.environ["UNIFIED_DB_PATH"] = str(_TEST_HOME / "test.db")
os.environ["CHARACTER_PROFILE_PATH"] = str(_TEST_HOME / "character_profile.json")
for _key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "DATABASE_URL"):
    os.environ[_key] = ""
# If the real assistant is running, tests must not send it tasks, memories or alerts.
# It listens on 127.0.0.1 only, so 127.0.0.2 always refuses the connection.
for _key, _port in {
    "GATEWAY_URL": 8000,
    "TASK_SERVICE_URL": 8001,
    "ROUTER_SERVICE_URL": 8002,
    "AUTOMATION_SERVICE_URL": 8003,
    "WEB_RESEARCH_SERVICE_URL": 8004,
    "MCP_HUB_URL": 8005,
    "OLLAMA_BASE_URL": 11434,
}.items():
    os.environ[_key] = f"http://127.0.0.2:{_port}"
