from contracts.execution import VerificationStatus
from windows_agent.plugins.loader import PluginLoader


def test_plugin_loader_discovery_crash_and_timeout_isolation(tmp_path):
    # 1. Valid verified plugin
    (tmp_path / "greet_plugin.py").write_text(
        """
from contracts.execution import VerificationStatus, VerifiedActionResult

PLUGIN_MANIFEST = {
    "name": "greeter",
    "description": "Returns a verified greeting.",
    "timeout_s": 2.0,
}

def run(name="world"):
    return VerifiedActionResult(
        action="plugin:greeter",
        status=VerificationStatus.DONE,
        message=f"Hello, {name}!",
    )
""",
        encoding="utf-8",
    )

    # 2. Crashing plugin
    (tmp_path / "boom_plugin.py").write_text(
        """
PLUGIN_MANIFEST = {"name": "boom", "timeout_s": 2.0}

def run():
    raise RuntimeError("simulated plugin crash")
""",
        encoding="utf-8",
    )

    # 3. Hanging plugin (must hit timeout without stalling caller)
    (tmp_path / "hang_plugin.py").write_text(
        """
import time
PLUGIN_MANIFEST = {"name": "hang", "timeout_s": 0.5}

def run():
    time.sleep(5.0)
    return "never"
""",
        encoding="utf-8",
    )

    # 4. Broken import / missing entry plugin (must load as disabled with error)
    (tmp_path / "broken_plugin.py").write_text("PLUGIN_MANIFEST = {'name': 'broken'}\n", encoding="utf-8")

    # 5. Underscore file ignored
    (tmp_path / "_ignored.py").write_text("def run(): return 'skip'\n", encoding="utf-8")

    loader = PluginLoader(plugins_dir=tmp_path)
    manifests = loader.discover()
    names = {m.name for m in manifests}
    assert names == {"greeter", "boom", "hang", "broken_plugin"}
    assert "_ignored" not in names

    res_ok = loader.run_plugin("greeter", {"name": "Saifur"})
    assert res_ok.status == VerificationStatus.DONE
    assert res_ok.message == "Hello, Saifur!"

    res_boom = loader.run_plugin("boom")
    assert res_boom.status == VerificationStatus.FAILED
    assert "crashed" in res_boom.message.lower()

    res_hang = loader.run_plugin("hang")
    assert res_hang.status == VerificationStatus.FAILED
    assert "timed out" in res_hang.message.lower()

    res_broken = loader.run_plugin("broken_plugin")
    assert res_broken.status == VerificationStatus.FAILED
    assert "disabled" in res_broken.message.lower()
