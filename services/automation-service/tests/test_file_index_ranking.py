from automation_service.repository.sqlite_file_index import _relevance_from_bm25, _snippet_around_match


def test_better_bm25_rank_scores_higher():
    best, weaker = _relevance_from_bm25(-18.0, -18.0), _relevance_from_bm25(-6.0, -18.0)
    assert best == 1.0
    assert weaker < best
    assert _relevance_from_bm25(0.0, 0.0) == 0.25


def test_snippet_shows_the_matching_part():
    text = "[File: cv.pdf | Folder: E:/ | Date: 2026-01-01]\n" + "filler " * 200 + "GitHub: github.com/octocat"
    assert "github.com/octocat" in _snippet_around_match(text, ["github"])
    assert _snippet_around_match(text, ["absent"]).startswith("[File: cv.pdf")
