"""
Drop-in single-file plugin loader with crash & hang isolation (Mark-LVIII pattern).

Plugins live as standalone `.py` files exposing:
  - optional `PLUGIN_MANIFEST = {"name": ..., "description": ..., "timeout_s": 8.0, "requires_approval": False}`
  - callable `run(**kwargs)` returning a `VerifiedActionResult` or JSON-serializable value.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
import importlib.util
import logging
from pathlib import Path
import threading
from typing import Any, Callable, Dict, List, Optional

from contracts.execution import VerificationStatus, VerifiedActionResult
from contracts.skills import PluginManifest

logger = logging.getLogger("windows_agent.plugins")


class _LoadedPlugin:
    def __init__(self, manifest: PluginManifest, fn: Optional[Callable[..., Any]]) -> None:
        self.manifest = manifest
        self.fn = fn


class PluginLoader:
    """Discovers and executes single-file plugins on isolated daemon worker threads with timeouts."""

    def __init__(self, plugins_dir: Optional[Path] = None) -> None:
        default_dir = Path(__file__).resolve().parent.parent.parent / "plugins"
        self.plugins_dir = Path(plugins_dir) if plugins_dir else default_dir
        self._lock = threading.RLock()
        self._plugins: Dict[str, _LoadedPlugin] = {}

    def discover(self) -> List[PluginManifest]:
        found: Dict[str, _LoadedPlugin] = {}
        if self.plugins_dir.is_dir():
            for py_file in sorted(self.plugins_dir.glob("*.py")):
                if py_file.name.startswith("_"):
                    continue
                loaded = self._load_single_file(py_file)
                found[loaded.manifest.name.lower()] = loaded
        with self._lock:
            self._plugins = found
            return [p.manifest for p in self._plugins.values()]

    def _load_single_file(self, py_file: Path) -> _LoadedPlugin:
        fallback_name = py_file.stem
        try:
            spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{fallback_name}", str(py_file))
            if spec is None or spec.loader is None:
                raise ImportError("Could not construct module spec.")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            raw_manifest = getattr(module, "PLUGIN_MANIFEST", {})
            if not isinstance(raw_manifest, dict):
                raw_manifest = {}
            entry_name = str(raw_manifest.get("entry_function") or "run")
            fn = getattr(module, entry_name, None)
            if not callable(fn):
                raise AttributeError(f"Plugin missing callable entry function '{entry_name}'.")

            manifest = PluginManifest(
                name=str(raw_manifest.get("name") or fallback_name),
                description=str(raw_manifest.get("description") or ""),
                version=str(raw_manifest.get("version") or "0.1.0"),
                entry_function=entry_name,
                timeout_s=float(raw_manifest.get("timeout_s") or 8.0),
                requires_approval=bool(raw_manifest.get("requires_approval", False)),
                path=str(py_file.resolve()),
                enabled=bool(raw_manifest.get("enabled", True)),
            )
            return _LoadedPlugin(manifest, fn)
        except Exception as exc:
            logger.warning("Failed to load plugin '%s': %s", py_file.name, exc)
            manifest = PluginManifest(
                name=fallback_name,
                description="Failed to load plugin",
                path=str(py_file.resolve()),
                enabled=False,
                error=str(exc),
            )
            return _LoadedPlugin(manifest, None)

    def list_plugins(self) -> List[PluginManifest]:
        with self._lock:
            return [p.manifest for p in self._plugins.values()]

    def run_plugin(
        self,
        name: str,
        args: Optional[Dict[str, Any]] = None,
        *,
        timeout_override_s: Optional[float] = None,
    ) -> VerifiedActionResult:
        with self._lock:
            plugin = self._plugins.get((name or "").strip().lower())
        if plugin is None:
            return VerifiedActionResult(
                action=f"plugin:{name}",
                status=VerificationStatus.FAILED,
                message=f"Plugin '{name}' not found.",
            )
        if not plugin.manifest.enabled or plugin.fn is None:
            return VerifiedActionResult(
                action=f"plugin:{plugin.manifest.name}",
                status=VerificationStatus.FAILED,
                message=f"Plugin '{plugin.manifest.name}' is disabled ({plugin.manifest.error or 'no entry function'}).",
            )

        timeout_s = max(0.2, float(timeout_override_s or plugin.manifest.timeout_s))
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"plug-{plugin.manifest.name}")
        future = pool.submit(plugin.fn, **(args or {}))
        try:
            res = future.result(timeout=timeout_s)
            if isinstance(res, VerifiedActionResult):
                return res
            return VerifiedActionResult(
                action=f"plugin:{plugin.manifest.name}",
                status=VerificationStatus.UNVERIFIED,
                message=str(res) if res is not None else f"Plugin '{plugin.manifest.name}' returned no verification.",
                data={"raw": res} if isinstance(res, (dict, list, str, int, float, bool)) else {},
            )
        except FutureTimeoutError:
            future.cancel()
            return VerifiedActionResult(
                action=f"plugin:{plugin.manifest.name}",
                status=VerificationStatus.FAILED,
                message=f"Plugin '{plugin.manifest.name}' timed out after {timeout_s:.1f}s.",
            )
        except Exception as exc:
            return VerifiedActionResult(
                action=f"plugin:{plugin.manifest.name}",
                status=VerificationStatus.FAILED,
                message=f"Plugin '{plugin.manifest.name}' crashed: {exc}",
            )
        finally:
            pool.shutdown(wait=False, cancel_futures=True)


plugin_loader = PluginLoader()
