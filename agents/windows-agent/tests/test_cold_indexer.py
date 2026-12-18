from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
import zipfile

from contracts.files.index_models import FilePendingChunkItem
from windows_agent.config import settings
from windows_agent.indexer.cold_indexer import ColdFileIndexer, QuotaSafeCloudEmbedder
from windows_agent.indexer.extractors import (
    build_normalized_tokens,
    classify_media_kind,
    extract_file_chunks,
)
from windows_agent.tools.file_tools import FileTools


def test_media_kind_and_episode_normalization():
    p = Path(r"D:\Media\Movies\One Punch Men\One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv")
    assert classify_media_kind(p.suffix) == "video"
    tokens = build_normalized_tokens(p)
    assert "s01e09" in tokens
    assert "season 1 episode 9" in tokens
    assert "one" in tokens
    assert "punch" in tokens
    assert "men" in tokens


def test_extract_chunks_txt_docx_and_pdf(tmp_path):
    now = datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc)

    # 1. Plain text
    txt_p = tmp_path / "notes.txt"
    txt_p.write_text("Project Alpha budget is 50000 USD for Q4.", encoding="utf-8")
    txt_chunks, needs_cloud = extract_file_chunks(
        txt_p,
        size_bytes=txt_p.stat().st_size,
        mtime_utc=now,
        normalized_tokens="notes txt",
    )
    assert len(txt_chunks) == 1
    assert needs_cloud is True
    assert "[File: notes.txt" in txt_chunks[0]
    assert "Date: 2026-11-15]" in txt_chunks[0]
    assert "Project Alpha budget" in txt_chunks[0]

    # 2. Synthetic DOCX (OpenXML zip)
    docx_p = tmp_path / "plan.docx"
    with zipfile.ZipFile(docx_p, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Annual Marketing Roadmap</w:t></w:r></w:p></w:body></w:document>",
        )
    docx_chunks, docx_cloud = extract_file_chunks(
        docx_p,
        size_bytes=docx_p.stat().st_size,
        mtime_utc=now,
        normalized_tokens="plan docx",
    )
    assert len(docx_chunks) == 1
    assert docx_cloud is True
    assert "Annual Marketing Roadmap" in docx_chunks[0]

    # 3. Synthetic minimal valid PDF via pypdf
    from pypdf import PdfWriter

    pdf_p = tmp_path / "budget.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(pdf_p, "wb") as f:
        writer.write(f)
    pdf_chunks, pdf_cloud = extract_file_chunks(
        pdf_p,
        size_bytes=pdf_p.stat().st_size,
        mtime_utc=now,
        normalized_tokens="budget pdf",
    )
    assert pdf_chunks == []
    assert pdf_cloud is False


def test_quota_safe_cloud_embedder_batch_and_429_backoff(monkeypatch):
    monkeypatch.setattr(settings, "ONLINE_FILE_EMBEDDING", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "EMBED_MAX_RPM", 120)
    monkeypatch.setattr(settings, "EMBED_MAX_RPD", 10)

    embedder = QuotaSafeCloudEmbedder()
    item = FilePendingChunkItem(
        chunk_id="c1",
        file_id="f1",
        file_path=r"C:\Users\Saifu\Documents\budget.txt",
        chunk_index=0,
        chunk_text="Budget summary 2026",
    )

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.json.return_value = {"embeddings": [{"values": [0.1, 0.2, 0.3]}]}

    client_inst = MagicMock()
    client_inst.post.return_value = ok_resp
    client_inst.__enter__.return_value = client_inst
    client_inst.__exit__.return_value = None

    with patch("windows_agent.indexer.cold_indexer.httpx.Client", return_value=client_inst):
        patches = embedder.embed_batch([item])
    assert len(patches) == 1
    assert patches[0].chunk_id == "c1"
    assert patches[0].embedding == [0.1, 0.2, 0.3]

    # 429 enters cooldown and prevents immediate retries
    rate_resp = MagicMock()
    rate_resp.status_code = 429
    client_inst.post.return_value = rate_resp
    with patch("windows_agent.indexer.cold_indexer.httpx.Client", return_value=client_inst):
        patches_429 = embedder.embed_batch([item])
    assert patches_429 == []
    assert embedder.can_embed_now() is False


def test_cold_indexer_scan_and_fuzzy_directory_resolution(tmp_path):
    media_root = tmp_path / "D_Drive"
    ep_dir = media_root / "Media" / "Movies" / "One Punch Men"
    ep_dir.mkdir(parents=True)
    ep_file = ep_dir / "One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv"
    ep_file.write_bytes(b"video-data")
    doc_file = media_root / "Budget.txt"
    doc_file.write_text("Project Alpha Q4 budget is 12000.", encoding="utf-8")

    # 1. Verify fuzzy directory lookup resolves "One Punch Man" -> "...\One Punch Men"
    tools = FileTools(allowed_roots=[tmp_path])
    listing = tools.list_directory(str(media_root / "Media" / "Movies" / "One Punch Man"))
    assert any("S01E09" in entry.name for entry in listing)

    # 2. Verify ColdFileIndexer collects files via index_directory_now
    captured_batches = []
    mock_client = MagicMock()

    def _mock_post(path, json=None):
        resp = MagicMock()
        resp.status_code = 200
        if path == "/api/v1/files/index/fingerprints":
            resp.json.return_value = {"fingerprints": {}}
        elif path == "/api/v1/files/index/batch":
            captured_batches.append(json)
            resp.json.return_value = {"upserted_files": len(json["items"]), "upserted_chunks": 1}
        else:
            resp.json.return_value = {}
        return resp

    mock_client.post.side_effect = _mock_post
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = None

    indexer = ColdFileIndexer()
    with patch("windows_agent.indexer.cold_indexer.httpx.Client", return_value=mock_client):
        c1 = indexer.index_directory_now(media_root)
        c2 = indexer.index_directory_now(ep_dir)

    assert c1 == 1
    assert c2 == 1
    names = {
        item["file"]["file_name"]
        for batch in captured_batches
        for item in batch["items"]
    }
    assert "Budget.txt" in names
    assert "One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv" in names


def test_cold_indexer_fetch_remote_config_uses_stats_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "INDEX_CONFIG_PATH", str(tmp_path / "indexer_config.json"))
    captured_paths = []
    mock_client = MagicMock()

    def _mock_get(path):
        captured_paths.append(path)
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "include_paths": [r"D:\Media"],
            "exclude_paths": [r"D:\Temp"],
            "paused": False,
            "online_embedding_enabled": True,
            "rescan_requested": True,
        }
        return resp

    mock_client.get.side_effect = _mock_get
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = None

    indexer = ColdFileIndexer()
    with patch("windows_agent.indexer.cold_indexer.httpx.Client", return_value=mock_client):
        cfg = indexer._fetch_remote_config()

    assert captured_paths == ["/api/v1/files/index/stats"]
    assert cfg["rescan_requested"] is True
    assert cfg["include_paths"] == [r"D:\Media"]
    assert settings.load_index_preferences()["exclude_paths"] == [r"D:\Temp"]
