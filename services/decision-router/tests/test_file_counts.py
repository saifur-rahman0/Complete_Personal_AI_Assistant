"""How many files there are is counted here and not by the model."""

from decision_router.agents.file_agent import _counts


def test_files_are_counted_by_type():
    files = [{"name": "a.pdf"}, {"name": "b.PDF"}, {"name": "notes"}, {"name": "Photos", "is_directory": True}]
    counted = _counts(files, 300)
    assert counted["total"] == 4 and counted["counts_complete"]
    assert counted["counts_by_type"] == {".pdf": 2, "no extension": 1, "folders": 1}
    assert not _counts(files, 4)["counts_complete"]
