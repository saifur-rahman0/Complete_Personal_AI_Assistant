from mcp_core.protocol import ToolCallResult
from mcp_hub.document_lookup import candidate_files, find_info_in_files
from mcp_hub.web_tools import page_result, search_result


def _hit(name: str, *, folder: str = "E:\\Docs", file_hash: str | None = None, file_type: str = "pdf") -> dict:
    return {"file": {"file_name": name, "file_path": f"{folder}\\{name}", "parent_dir": folder,
                     "file_type": file_type, "file_hash": file_hash or name}}


def _reader(files):
    def read(paths, looking_for):
        read.paths = paths
        return ToolCallResult(namespace="", tool="", data={"result_data": {"files": files}})
    return read


def test_reports_matches_misses_and_unreadable_files_separately():
    read = _reader([
        {"path": "E:\\Docs\\My CV.pdf", "name": "My CV.pdf", "readable": True, "matches": ["https://github.com/octocat"]},
        {"path": "E:\\Docs\\Old CV.pdf", "name": "Old CV.pdf", "readable": True, "matches": []},
        {"path": "E:\\Docs\\Scan CV.pdf", "name": "Scan CV.pdf", "readable": False, "matches": []},
    ])
    response = {"results": [_hit("My CV.pdf"), _hit("Old CV.pdf"), _hit("Scan CV.pdf"), _hit("note.txt", file_type="txt"),
                            _hit("My CV.pdf", folder="H:\\Copy")]}
    out = find_info_in_files("CV", "github", search=lambda q: response, read_documents=read)
    assert len(read.paths) == 3  # the unrelated note and the duplicate copy are skipped
    assert out.ok and out.final_answer
    assert (out.data["files_checked"], out.data["files_with_match"]) == (2, 1)
    assert "https://github.com/octocat" in out.text
    assert "Not found in: Old CV.pdf" in out.text
    assert "Could not be read: Scan CV.pdf" in out.text


def test_nothing_checked_is_a_failure():
    out = find_info_in_files("CV", "github", search=lambda q: {"results": []}, read_documents=_reader([]))
    assert not out.ok and "nothing was checked" in out.text


def test_unfinished_read_is_not_reported_as_checked():
    pending = ToolCallResult(ok=False, status="pending", namespace="", tool="", text="Not done yet")
    out = find_info_in_files("CV", "github", search=lambda q: {"results": [_hit("CV.pdf")]}, read_documents=lambda *_: pending)
    assert not out.ok and "could not be opened" in out.text


def test_web_results_carry_failure_and_page_content():
    failed = search_result({"status": "failed", "summary": "rate-limited", "sources": []})
    assert not failed.ok and failed.status == "failed"
    page = page_result({"status": "success", "title": "T", "content_markdown": "real content"})
    assert page.ok and page.text == "real content"


def test_a_picture_is_checked_when_its_text_fits_the_query():
    hits = [
        {"file": {"file_type": "jpg", "file_name": "IMG_1.jpg", "parent_dir": "D:\\Photos", "file_path": "D:\\Photos\\IMG_1.jpg"}, "matched_chunk": "Electricity bill May"},
        {"file": {"file_type": "jpg", "file_name": "IMG_2.jpg", "parent_dir": "D:\\Photos", "file_path": "D:\\Photos\\IMG_2.jpg"}, "matched_chunk": "a river"},
    ]
    assert [f["file_name"] for f in candidate_files({"results": hits}, "electricity bill")] == ["IMG_1.jpg"]
