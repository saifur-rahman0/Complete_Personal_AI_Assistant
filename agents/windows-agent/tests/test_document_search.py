from pathlib import Path
import zipfile

from pypdf import PdfWriter
from pypdf.annotations import Link

from windows_agent.indexer.extractors import extract_document_links, extract_file_chunks
from windows_agent.tools.document_search import find_in_documents, match_document, search_terms
from windows_agent.tools.file_tools import FileTools


def _pdf_with_link(path: Path, url: str) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_annotation(page_number=0, annotation=Link(rect=(10, 10, 90, 30), url=url))
    writer.write(str(path))


def test_finds_a_link_that_is_not_in_the_pdf_text(tmp_path):
    cv = tmp_path / "cv.pdf"
    _pdf_with_link(cv, "https://github.com/octocat")
    result = find_in_documents([str(cv)], "github link", resolve=Path)[0]
    assert result["readable"] and result["matches"] == ["https://github.com/octocat"]


def test_reads_docx_hyperlinks(tmp_path):
    doc = tmp_path / "cv.docx"
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="r1" Target="https://github.com/octocat" TargetMode="External" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"/></Relationships>'
    )
    with zipfile.ZipFile(doc, "w") as zf:
        zf.writestr("word/document.xml", "<w><t>GitHub</t></w>")
        zf.writestr("word/_rels/document.xml.rels", rels)
    assert extract_document_links(doc) == ["https://github.com/octocat"]


def test_missing_or_forbidden_file_is_unreadable_not_unmatched(tmp_path):
    def deny(_path):
        raise PermissionError("outside the allowed folders")

    assert find_in_documents([str(tmp_path / "gone.pdf")], "x", resolve=Path)[0]["readable"] is False
    assert find_in_documents(["C:/secret.txt"], "x", resolve=deny)[0]["readable"] is False


def test_terms_and_patterns():
    assert search_terms("github profile link") == ["github"]
    assert match_document("Call +880 1700-000000 or a@b.com", [], "email address") == ["a@b.com"]
    assert match_document("nothing here", ["https://example.com"], "github") == []


def test_search_without_a_match_returns_nothing(tmp_path):
    (tmp_path / "holiday.txt").write_text("x", encoding="utf-8")
    tools = FileTools(allowed_roots=[tmp_path])
    assert tools.search_files(tmp_path, pattern="quarterly-invoice") == []
    assert tools.find_in_documents([str(tmp_path / "holiday.txt")], "x")[0]["matches"] == ["x"]
