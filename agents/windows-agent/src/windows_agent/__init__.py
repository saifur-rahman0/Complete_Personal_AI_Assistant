from typing import TYPE_CHECKING

from windows_agent.config import settings
from windows_agent.executor import TaskExecutor, task_executor
from windows_agent.safety import SecurityValidationError, is_safe_path, validate_path
from windows_agent.tools import EXTENSION_CATEGORIES, FileTools, file_tools

if TYPE_CHECKING:
    from windows_agent.worker import WindowsAgentWorker


def __getattr__(name: str):
    if name == "WindowsAgentWorker":
        from windows_agent.worker import WindowsAgentWorker

        return WindowsAgentWorker
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "settings",
    "validate_path",
    "is_safe_path",
    "SecurityValidationError",
    "FileTools",
    "file_tools",
    "EXTENSION_CATEGORIES",
    "TaskExecutor",
    "task_executor",
    "WindowsAgentWorker",
]
