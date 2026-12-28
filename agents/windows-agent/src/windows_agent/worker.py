from concurrent.futures import Future, ThreadPoolExecutor
import json
import logging
import signal
import sys
import threading
import time
from contracts.tasks.models import TaskResponse, TaskStatus, TaskTargetDevice
from windows_agent.activity_monitor import activity_monitor
from windows_agent.client import task_client
from windows_agent.config import settings
from windows_agent.executor import task_executor
from windows_agent.indexer import cold_indexer
from windows_agent.reminder_alerts import reminder_alerts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("windows_agent")

_REMINDER_GRACE_SECONDS = 15.0
_REMINDER_GRACE_FAILURES = 2


class WindowsAgentWorker:
    def __init__(self, max_workers: int = 3) -> None:
        self.running = False
        self._max_workers = max(1, max_workers)
        self._executor_pool = ThreadPoolExecutor(max_workers=self._max_workers, thread_name_prefix="win-agent")
        self._lock = threading.Lock()
        self._in_flight: set[str] = set()
        self._awareness_thread: threading.Thread | None = None

    def _awareness_loop(self) -> None:
        while self.running:
            try:
                activity_monitor.tick()
            except Exception as e:
                logger.debug("Awareness monitor tick skipped: %s", e)
            interval = max(15.0, float(settings.AWARENESS_INTERVAL_SECONDS))
            waited = 0.0
            while self.running and waited < interval:
                time.sleep(1.0)
                waited += 1.0

    def _reminder_loop(self) -> None:
        warned = False
        started_at = time.monotonic()
        failures = 0
        while self.running:
            try:
                reminder_alerts.tick()
                warned = False
                failures = 0
            except Exception as e:
                failures += 1
                in_grace = (
                    (time.monotonic() - started_at) < _REMINDER_GRACE_SECONDS
                    or failures <= _REMINDER_GRACE_FAILURES
                )
                if in_grace:
                    logger.debug("Waiting for automation-service reminders (startup grace): %s", e)
                elif not warned:
                    logger.warning("Cannot check for due reminders: %s", e)
                    warned = True
            time.sleep(settings.REMINDER_CHECK_SECONDS)

    def _task_ws_url(self) -> str:
        base = settings.TASK_SERVICE_URL.rstrip("/")
        if base.startswith("https://"):
            base = "wss://" + base[len("https://"):]
        elif base.startswith("http://"):
            base = "ws://" + base[len("http://"):]
        return f"{base}/api/v1/tasks/ws"

    def start(self) -> None:
        self.running = True
        logger.info(f"Windows Agent parallel worker pool (workers={self._max_workers}) started (device_id='{settings.DEVICE_ID}')")
        logger.info(f"Connected to backend (event-driven): {settings.TASK_SERVICE_URL}")
        logger.info(f"Allowed roots: {[str(r) for r in settings.get_allowed_roots()]}")

        signal.signal(signal.SIGINT, self._handle_exit)
        signal.signal(signal.SIGTERM, self._handle_exit)

        if self._awareness_thread is None or not self._awareness_thread.is_alive():
            self._awareness_thread = threading.Thread(target=self._awareness_loop, daemon=True, name="win-awareness")
            self._awareness_thread.start()
        threading.Thread(target=self._reminder_loop, daemon=True, name="win-reminders").start()
        cold_indexer.start_background()

        from websockets.sync.client import connect

        ws_url = self._task_ws_url()
        while self.running:
            try:
                with connect(ws_url, open_timeout=5.0) as ws:
                    logger.info("Listening for tasks via WebSocket push (zero idle polling).")
                    for raw_msg in ws:
                        if not self.running:
                            break
                        try:
                            event = json.loads(raw_msg)
                        except Exception:
                            event = {}
                        if event.get("type") in ("task_available", "task_updated"):
                            self.poll_and_execute()
            except Exception as e:
                if not self.running:
                    break
                logger.debug(f"Task WebSocket disconnected ({e}); checking pending tasks and retrying.")
                try:
                    self.poll_and_execute()
                except Exception as poll_err:
                    logger.error(f"Error in worker fallback check: {poll_err}", exc_info=True)
                time.sleep(5.0)

    def _run_task(self, task: TaskResponse) -> None:
        try:
            task_executor.execute(task)
        finally:
            with self._lock:
                self._in_flight.discard(task.id)

    def poll_and_execute(self) -> int:
        """Claims pending tasks in priority order and runs up to `max_workers` concurrently."""
        try:
            tasks = task_client.list_tasks(status=TaskStatus.PENDING)
        except Exception as e:
            logger.debug(f"Could not connect to task-service: {e}")
            return 0

        dispatched = 0
        futures: list[Future] = []
        for task in tasks:
            if not self.running:
                break
            if task.target_device not in (TaskTargetDevice.WINDOWS, TaskTargetDevice.ANY):
                continue
            with self._lock:
                if task.id in self._in_flight:
                    continue
                self._in_flight.add(task.id)
            logger.info(f"Claiming task {task.id} [priority={task.priority.value}]: {task.title}")
            futures.append(self._executor_pool.submit(self._run_task, task))
            dispatched += 1

        return dispatched

    def stop(self) -> None:
        logger.info("Stopping Windows Agent worker...")
        self.running = False
        cold_indexer.stop()
        self._executor_pool.shutdown(wait=False)

    def _handle_exit(self, signum, frame) -> None:
        self.stop()
        sys.exit(0)


if __name__ == "__main__":
    worker = WindowsAgentWorker()
    worker.start()
