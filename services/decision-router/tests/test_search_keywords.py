import pytest

from decision_router.agents.file_agent import FileAgent
from decision_router.agents.search_keywords import extract_search_keywords


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("Find all CV and resume files of Saifur Rahman", ["cv", "resume", "saifur", "rahman"]),
        ("আমার সিভিতে গিটহাব লিংক আছে কিনা দেখো", ["cv", "github", "link"]),
        ("বাজেটের ফাইলটা খুঁজে দাও", ["budget"]),
        ("open 'budget 2026.xlsx' please", ["budget", "2026.xlsx"]),
        ("কী জানি বলতে পারছো, তাড়াতাড়ি বলো।", []),
        ("", []),
    ],
)
def test_keywords(request_text, expected):
    assert extract_search_keywords(request_text) == expected


def test_file_agent_asks_instead_of_searching_for_a_remark():
    agent = FileAgent()
    plan = agent._fallback_plan("কী জানি বলতে পারছো, তাড়াতাড়ি বলো।", [])
    assert plan["action"] == "final"
    assert agent._fallback_plan("find my CV files", [])["arguments"]["query"] == "cv"
