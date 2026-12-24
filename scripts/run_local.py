"""
AI Workforce — Local Multi-Service Development Runner.
Starts all core microservices and the Windows Agent background worker together.

Services launched:
  1. gateway:            http://localhost:8000 (Unified API Gateway & Sync Stream)
  2. task-service:       http://localhost:8001 (Task & Approval Management)
  3. decision-router:    http://localhost:8002 (System One Classifier & Dispatcher)
  4. automation-service: http://localhost:8003 (Scheduled Reminders & Memory)
  5. web-research:       http://localhost:8004 (SSRF-Protected Web Scraping & Research)
  6. windows-agent:      Background worker polling task-service on port 8001
"""

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PYTHON_EXE = sys.executable


def _load_env_file(env_path: Path) -> None:
    if not env_path.exists():
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("$env:"):
                    line = line[5:].strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip("'\"")
                    if k and k not in os.environ:
                        os.environ[k] = v
    except Exception as e:
        print(f"Warning: could not read {env_path}: {e}")


_load_env_file(ROOT_DIR / ".env")

# The gateway has no login yet, so it only accepts connections from this PC by default.
GATEWAY_HOST = os.environ.get("GATEWAY_HOST", "127.0.0.1")

SERVICES = [
    {
        "name": "gateway",
        "cmd": [
            PYTHON_EXE,
            "-m",
            "uvicorn",
            "gateway.main:app",
            "--host",
            GATEWAY_HOST,
            "--port",
            "8000",
            "--log-level",
            "info",
        ],
        "cwd": ROOT_DIR / "services" / "gateway",
        "env": {
            "PYTHONPATH": f"{ROOT_DIR / 'packages' / 'contracts' / 'src'};{ROOT_DIR / 'packages' / 'core-security' / 'src'};{ROOT_DIR / 'services' / 'gateway' / 'src'}",
            "TASK_SERVICE_URL": "http://127.0.0.1:8001",
            "ROUTER_SERVICE_URL": "http://127.0.0.1:8002",
            "AUTOMATION_SERVICE_URL": "http://127.0.0.1:8003",
            "WEB_RESEARCH_SERVICE_URL": "http://127.0.0.1:8004",
            "MCP_HUB_URL": "http://127.0.0.1:8005",
        },
    },
    {
        "name": "task-service",
        "cmd": [
            PYTHON_EXE,
            "-m",
            "uvicorn",
            "task_service.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8001",
            "--log-level",
            "info",
        ],
        "cwd": ROOT_DIR / "services" / "task-service",
        "env": {
            "PYTHONPATH": f"{ROOT_DIR / 'packages' / 'contracts' / 'src'};{ROOT_DIR / 'packages' / 'core-security' / 'src'};{ROOT_DIR / 'services' / 'task-service' / 'src'}",
            "GATEWAY_URL": "http://127.0.0.1:8000",
        },
    },
    {
        "name": "decision-router",
        "cmd": [
            PYTHON_EXE,
            "-m",
            "uvicorn",
            "decision_router.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8002",
            "--log-level",
            "info",
        ],
        "cwd": ROOT_DIR / "services" / "decision-router",
        "env": {
            "PYTHONPATH": f"{ROOT_DIR / 'packages' / 'contracts' / 'src'};{ROOT_DIR / 'packages' / 'core-security' / 'src'};{ROOT_DIR / 'packages' / 'mcp-core' / 'src'};{ROOT_DIR / 'services' / 'decision-router' / 'src'}",
            "TASK_SERVICE_URL": "http://127.0.0.1:8001",
            "AUTOMATION_SERVICE_URL": "http://127.0.0.1:8003",
            "WEB_RESEARCH_SERVICE_URL": "http://127.0.0.1:8004",
            "MCP_HUB_URL": "http://127.0.0.1:8005",
            "GATEWAY_URL": "http://127.0.0.1:8000",
        },
    },
    {
        "name": "automation-service",
        "cmd": [
            PYTHON_EXE,
            "-m",
            "uvicorn",
            "automation_service.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8003",
            "--log-level",
            "info",
        ],
        "cwd": ROOT_DIR / "services" / "automation-service",
        "env": {
            "PYTHONPATH": f"{ROOT_DIR / 'packages' / 'contracts' / 'src'};{ROOT_DIR / 'packages' / 'core-security' / 'src'};{ROOT_DIR / 'services' / 'automation-service' / 'src'}",
            "TASK_SERVICE_URL": "http://127.0.0.1:8001",
            "ROUTER_SERVICE_URL": "http://127.0.0.1:8002",
            "GATEWAY_URL": "http://127.0.0.1:8000",
        },
    },
    {
        "name": "web-research",
        "cmd": [
            PYTHON_EXE,
            "-m",
            "uvicorn",
            "web_research.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8004",
            "--log-level",
            "info",
        ],
        "cwd": ROOT_DIR / "services" / "web-research",
        "env": {
            "PYTHONPATH": f"{ROOT_DIR / 'packages' / 'contracts' / 'src'};{ROOT_DIR / 'packages' / 'core-security' / 'src'};{ROOT_DIR / 'services' / 'web-research' / 'src'}",
        },
    },
    {
        "name": "mcp-hub",
        "cmd": [
            PYTHON_EXE,
            "-m",
            "uvicorn",
            "mcp_hub.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8005",
            "--log-level",
            "info",
        ],
        "cwd": ROOT_DIR / "services" / "mcp-hub",
        "env": {
            "PYTHONPATH": f"{ROOT_DIR / 'packages' / 'contracts' / 'src'};{ROOT_DIR / 'packages' / 'core-security' / 'src'};{ROOT_DIR / 'packages' / 'mcp-core' / 'src'};{ROOT_DIR / 'services' / 'mcp-hub' / 'src'}",
            "GATEWAY_URL": "http://127.0.0.1:8000",
            "TASK_SERVICE_URL": "http://127.0.0.1:8001",
            "ROUTER_SERVICE_URL": "http://127.0.0.1:8002",
            "AUTOMATION_SERVICE_URL": "http://127.0.0.1:8003",
            "WEB_RESEARCH_SERVICE_URL": "http://127.0.0.1:8004",
        },
    },
    {
        "name": "windows-agent",
        "cmd": [
            PYTHON_EXE,
            "-m",
            "windows_agent.worker",
        ],
        "cwd": ROOT_DIR / "agents" / "windows-agent",
        "env": {
            "PYTHONPATH": f"{ROOT_DIR / 'packages' / 'contracts' / 'src'};{ROOT_DIR / 'packages' / 'core-security' / 'src'};{ROOT_DIR / 'agents' / 'windows-agent' / 'src'}",
            "TASK_SERVICE_URL": "http://127.0.0.1:8001",
            "ROUTER_SERVICE_URL": "http://127.0.0.1:8002",
            "AUTOMATION_SERVICE_URL": "http://127.0.0.1:8003",
            "GATEWAY_URL": "http://127.0.0.1:8000",
        },
    },
]


def main():
    print("=" * 60)
    print(" Personal AI Assistant — Starting Local Services")
    print("=" * 60)

    processes = []

    def shutdown(signum=None, frame=None):
        print("\nStopping all services...")
        for proc, name in processes:
            print(f"Terminating {name} (PID: {proc.pid})...")
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        print("All services stopped.")
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    import secrets
    import threading
    from datetime import datetime

    sys.path.insert(0, str(ROOT_DIR / "packages" / "contracts" / "src"))
    from contracts.db import append_runtime_log

    shared_confirm_secret = os.environ.get("CONFIRM_TOKEN_SECRET") or os.environ.get("GATEWAY_AUTH_SECRET") or secrets.token_hex(32)
    unified_db_path = os.environ.get("UNIFIED_DB_PATH") or str(ROOT_DIR / "data" / "ai_workforce.db")
    logs_dir = ROOT_DIR / "data" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    combined_log_path = logs_dir / "combined.log"
    log_lock = threading.Lock()

    stated_level = re.compile(r"\[(DEBUG|INFO|WARNING|ERROR|CRITICAL)\]|^(DEBUG|INFO|WARNING|ERROR|CRITICAL):")

    def _infer_level(line: str) -> str:
        if stated := stated_level.search(line):  # words like "error" may also be in an address or a title
            level = stated[1] or stated[2]
            return {"DEBUG": "INFO", "CRITICAL": "ERROR"}.get(level, level)
        up = line.upper()
        if "ERROR" in up or "TRACEBACK" in up or "EXCEPTION" in up:
            return "ERROR"
        if "WARNING" in up or "WARN" in up:
            return "WARNING"
        return "INFO"

    def _pipe_service_logs(proc: subprocess.Popen, svc_name: str) -> None:
        svc_log_path = logs_dir / f"{svc_name}.log"
        # Cap individual log files at 5 MB on startup
        for p in (svc_log_path, combined_log_path):
            try:
                if p.exists() and p.stat().st_size > 5 * 1024 * 1024:
                    p.write_text("", encoding="utf-8")
            except Exception:
                pass
        if proc.stdout is None:
            return
        try:
            with open(svc_log_path, "a", encoding="utf-8", errors="replace") as sf:
                for raw_line in proc.stdout:
                    line = raw_line.rstrip("\r\n")
                    if not line:
                        continue
                    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    formatted = f"[{ts}] [{svc_name}] {line}"
                    print(formatted, flush=True)
                    sf.write(formatted + "\n")
                    sf.flush()
                    with log_lock:
                        try:
                            with open(combined_log_path, "a", encoding="utf-8", errors="replace") as cf:
                                cf.write(formatted + "\n")
                        except Exception:
                            pass
                    # Skip noisy per-second health/poll access logs inside SQLite runtime_logs
                    if "/health " not in line and "/api/v1/tasks?status=pending" not in line:
                        lvl = _infer_level(line)
                        append_runtime_log(svc_name, lvl, line, db_path=unified_db_path)
        except Exception:
            pass

    for svc in SERVICES:
        name = svc["name"]
        env = os.environ.copy()
        env.update(svc["env"])
        env.setdefault("CONFIRM_TOKEN_SECRET", shared_confirm_secret)
        env.setdefault("UNIFIED_DB_PATH", unified_db_path)
        env["PYTHONUNBUFFERED"] = "1"
        print(f"--> Starting {name}...")

        proc = subprocess.Popen(
            svc["cmd"],
            cwd=str(svc["cwd"]),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        t = threading.Thread(target=_pipe_service_logs, args=(proc, name), daemon=True, name=f"log-{name}")
        t.start()
        processes.append((proc, name))
        time.sleep(1.0)

    import socket
    def _get_lan_ip() -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"

    lan_ip = _get_lan_ip()

    print("\n" + "=" * 60)
    print(" All services running:")
    print("   - Gateway (Workstation):  http://127.0.0.1:8000")
    if GATEWAY_HOST != "127.0.0.1":
        print(f"   - Gateway (Wi-Fi, NO LOGIN): http://{lan_ip}:8000")
    print("   - Task Service:           http://127.0.0.1:8001")
    print("   - Decision Router:        http://127.0.0.1:8002")
    print("   - Automation Service:     http://127.0.0.1:8003")
    print("   - Web Research:           http://127.0.0.1:8004")
    print("   - MCP Hub:                http://127.0.0.1:8005")
    print("   - Windows Agent:          Active (polling port 8001)")
    gemini_model_name = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
    llm_provider = (
        f"Google Gemini ({gemini_model_name}) (Online, Instant)"
        if os.environ.get("GEMINI_API_KEY")
        else (
            "Groq Cloud Llama 3.3 (Online, Instant)"
            if os.environ.get("GROQ_API_KEY")
            else "Ollama qwen2.5:7b (Local Fallback)"
        )
    )
    print(f"   - Conversational LLM:     {llm_provider}")
    print("   - Flutter Client:         Launch via 'flutter run' in apps/client")
    print(" Press Ctrl+C to terminate all services.")
    print("=" * 60 + "\n")

    try:
        while True:
            for proc, name in processes:
                poll = proc.poll()
                if poll is not None:
                    print(f"WARNING: Service {name} exited unexpectedly with code {poll}!")
            time.sleep(2)
    except KeyboardInterrupt:
        shutdown()


if __name__ == "__main__":
    main()
