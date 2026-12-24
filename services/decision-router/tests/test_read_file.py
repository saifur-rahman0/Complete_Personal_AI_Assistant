from types import SimpleNamespace

import pytest

from contracts.tasks.models import TaskStatus
from decision_router.agents.file_agent import AutonomousFileAgent


@pytest.fixture
def agent() -> AutonomousFileAgent:
    agent = AutonomousFileAgent()
    agent.read = []

    def run(_action, payload, timeout_seconds):
        agent.read.append(payload["file_path"])
        return SimpleNamespace(status=TaskStatus.COMPLETED, result_data={"content": "মোট টাকা ১২৫০০"}, result_summary="", error_message=None)

    agent._run_windows_file_task = run
    agent.embed_query_768d = lambda _q: None
    agent.search_indexed_files = lambda _req: SimpleNamespace(
        results=[SimpleNamespace(file=SimpleNamespace(file_path=p)) for p in (r"D:\Bills\bill.jpg", r"D:\Bills\old.jpg")]
    )
    return agent


@pytest.mark.parametrize("given", [r"D:\My Files\a b.jpg", "file:///D:/My%20Files/a%20b.jpg"])
def test_a_path_or_link_is_read_directly(agent, given):
    assert "মোট টাকা" in agent.read_one(given)["content"]
    assert agent.read == [r"D:\My Files\a b.jpg"]


def test_a_name_is_looked_up_first(agent):
    found = agent.read_one("bill")
    assert found["ok"] and found["file_path"] == r"D:\Bills\bill.jpg" and found["other_matches"] == [r"D:\Bills\old.jpg"]
    assert found["taint_level"] == "untrusted"


def test_the_newest_file_is_taken_when_asked_for(agent):
    agent._newest_files = lambda query, kind: [r"D:\Shots\today.png"] if (query, kind) == ("screenshot", "image") else []
    assert agent.read_one("screenshot", newest=True, media_kind="image")["file_path"] == r"D:\Shots\today.png"


def test_an_unknown_file_is_not_invented(agent):
    agent.search_indexed_files = lambda _req: None
    assert agent.read_one("nothing") == {"ok": False, "error": "No file matching 'nothing' is in the file index."}


def test_a_file_that_goes_on_is_marked_so_nothing_is_guessed(agent):
    assert "only_the_beginning" not in agent.read_one("bill")
    agent._run_windows_file_task = lambda *_a, **_k: SimpleNamespace(
        status=TaskStatus.COMPLETED, result_data={"content": "x" * 9000}, result_summary="", error_message=None
    )
    assert "do not guess" in agent.read_one("bill")["only_the_beginning"]
