from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List
import uuid

logger = logging.getLogger("gateway.chat_store")


class ChatMessageStore:
    """Synchronized cross-device message store for PC and Companion apps."""

    def __init__(self, max_history: int = 200, persist_path: str | None = None, database_url: str | None = None) -> None:
        self.max_history = max_history
        self.database_url = database_url if database_url is not None else os.environ.get("DATABASE_URL")
        self.persist_path = persist_path or os.environ.get(
            "CHAT_PERSIST_PATH",
            str(Path(__file__).resolve().parent.parent.parent / "chat_history.json"),
        )
        self._messages: List[Dict[str, Any]] = []
        if self.database_url:
            self._init_pg()
        else:
            self._load_from_disk()

    def _pg_connect(self):
        import psycopg
        return psycopg.connect(self.database_url, autocommit=True)

    def _init_pg(self) -> None:
        try:
            with self._pg_connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS chat_messages (
                        id TEXT PRIMARY KEY,
                        role TEXT NOT NULL,
                        text TEXT NOT NULL,
                        device TEXT NOT NULL DEFAULT 'unknown',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                row = conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()
                if row and row[0] == 0:
                    conn.execute(
                        "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (%s, %s, %s, %s, %s)",
                        (
                            "msg_initial",
                            "assistant",
                            "Hello! I am your AI assistant. You can give me file management commands, search instructions, or ask questions.",
                            "system",
                            datetime.now(timezone.utc),
                        ),
                    )
        except Exception as e:
            logger.warning(f"PostgreSQL chat_store init failed ({e}); falling back to local disk.")
            self.database_url = None
            self._load_from_disk()

    def _load_from_disk(self) -> None:
        try:
            path = Path(self.persist_path)
            if path.exists():
                with open(path, "r", encoding="utf-8") as f:
                    self._messages = json.load(f)
                    return
        except Exception as e:
            logger.debug(f"Could not load chat history from disk: {e}")

        # Default greeting if empty
        self._messages = [
            {
                "id": "msg_initial",
                "role": "assistant",
                "text": "Hello! I am your AI assistant. You can give me file management commands, search instructions, or ask questions.",
                "device": "system",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        ]

    def _save_to_disk(self) -> None:
        try:
            path = Path(self.persist_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._messages[-self.max_history :], f, indent=2)
        except Exception as e:
            logger.debug(f"Could not save chat history to disk: {e}")

    def add_message(
        self, role: str, text: str, device: str = "unknown"
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        msg = {
            "id": f"msg_{uuid.uuid4().hex[:8]}",
            "role": role,
            "text": text,
            "device": device,
            "created_at": now.isoformat(),
        }
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    conn.execute(
                        "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (%s, %s, %s, %s, %s)",
                        (msg["id"], role, text, device, now),
                    )
                return msg
            except Exception as e:
                logger.warning(f"Failed to persist chat message to PostgreSQL: {e}")

        self._messages.append(msg)
        if len(self._messages) > self.max_history:
            self._messages = self._messages[-self.max_history :]
        self._save_to_disk()
        return msg

    def get_messages(self, limit: int = 50) -> List[Dict[str, Any]]:
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    rows = conn.execute(
                        "SELECT id, role, text, device, created_at FROM chat_messages ORDER BY created_at DESC LIMIT %s",
                        (limit,),
                    ).fetchall()
                return [
                    {
                        "id": r[0],
                        "role": r[1],
                        "text": r[2],
                        "device": r[3],
                        "created_at": r[4].isoformat() if hasattr(r[4], "isoformat") else str(r[4]),
                    }
                    for r in reversed(rows)
                ]
            except Exception as e:
                logger.warning(f"Failed to read chat messages from PostgreSQL: {e}")
        return self._messages[-limit:]

    def update_task_message(self, task_id: str, new_text: str) -> bool:
        """Updates any placeholder 'Dispatched task... (Task ID: ...)' message with completed result."""
        target_str = f"Task ID: {task_id}"
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    cur = conn.execute(
                        "UPDATE chat_messages SET text = %s WHERE text LIKE %s",
                        (new_text, f"%{target_str}%"),
                    )
                    return cur.rowcount > 0
            except Exception as e:
                logger.warning(f"Failed to update task message in PostgreSQL: {e}")

        updated = False
        for msg in self._messages:
            if target_str in msg.get("text", ""):
                msg["text"] = new_text
                updated = True
        if updated:
            self._save_to_disk()
        return updated


chat_store = ChatMessageStore()
