from datetime import datetime, timezone
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

from contracts.files.index_models import FilePendingChunkItem
from windows_agent.indexer.cold_indexer import ColdFileIndexer, QuotaSafeCloudEmbedder
from windows_agent.indexer.extractors import detect_bijoy_ansi_garbled, extract_file_chunks


def test_detect_bijoy_ansi_garbled_flags_mojibake_and_allows_unicode():
    bijoy = "eivei cix¶v wbqš¿K †iRvë U¨vey‡jkb †evW© XvKv"
    assert detect_bijoy_ansi_garbled(bijoy) is True

    clean_en = "Quarterly project budget summary covering engineering milestones and cloud hosting."
    assert detect_bijoy_ansi_garbled(clean_en) is False

    clean_bn = "আমি বাংলাদেশের ঢাকা শহরে থাকি এবং একটি পার্সোনাল এআই অ্যাসিস্ট্যান্ট তৈরি করছি।"
    assert detect_bijoy_ansi_garbled(clean_bn) is False


def test_extract_file_chunks_skips_cloud_embedding_for_bijoy_pdf(tmp_path: Path):
    fake_pdf = tmp_path / "application.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4")
    bijoy_text = "eivei cix¶v wbqš¿K †iRvë U¨vey‡jkb †evW© XvKv"
    with patch("windows_agent.indexer.extractors._extract_pdf_text_with_meta", return_value=(bijoy_text, {})):
        chunks, needs_cloud = extract_file_chunks(
            fake_pdf,
            size_bytes=1024,
            mtime_utc=datetime.now(timezone.utc),
            normalized_tokens="application pdf",
        )
    assert len(chunks) == 1
    assert "suspected_bijoy_ansi" in chunks[0]
    assert needs_cloud is False


def test_cold_indexer_prioritizes_docs_over_media_dirs(tmp_path: Path):
    photos_dir = tmp_path / "Photos"
    docs_dir = tmp_path / "Projects"
    photos_dir.mkdir()
    docs_dir.mkdir()

    for i in range(6):
        (photos_dir / f"img_{i}.jpg").write_bytes(b"jpg")
    (docs_dir / "notes.md").write_text("important architecture notes", encoding="utf-8")
    (docs_dir / "spec.py").write_text("print('hi')", encoding="utf-8")

    indexer = ColdFileIndexer()
    indexer.running = True
    files = indexer._iter_root_files_prioritized([tmp_path], [], max_files_per_pass=4)
    names = [p.name for p, _ in files]
    assert "notes.md" in names
    assert "spec.py" in names
    # Docs appear ahead of deferred Photos images
    assert names.index("notes.md") < len(names) - 1


def test_run_single_pass_drains_embeddings_before_disk_walk():
    indexer = ColdFileIndexer()
    indexer.running = True
    call_order = []

    def _fake_embed(*, max_batches: int = 3) -> int:
        call_order.append("embed")
        return 0

    def _fake_walk(roots, excludes, *, max_files_per_pass: int = 1200):
        call_order.append("walk")
        return []

    with (
        patch.object(indexer, "_fetch_remote_config", return_value={"paused": False, "online_embedding_enabled": True, "include_paths": [], "exclude_paths": []}),
        patch.object(indexer, "get_scan_roots", return_value=([], [])),
        patch.object(indexer, "process_pending_cloud_embeddings", side_effect=_fake_embed),
        patch.object(indexer, "_iter_root_files_prioritized", side_effect=_fake_walk),
        patch.object(indexer, "_report_worker_activity"),
    ):
        indexer.run_single_pass(max_files_per_pass=100)

    assert call_order[0] == "embed"
    assert "walk" in call_order


def test_cloud_embedder_records_error_status_on_429():
    embedder = QuotaSafeCloudEmbedder()
    embedder.online_allowed = True
    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.text = "Quota exceeded"
    mock_client = MagicMock()
    mock_client.__enter__.return_value.post.return_value = mock_resp

    item = FilePendingChunkItem(
        chunk_id="c1",
        file_id="f1",
        file_path="E:\\Docs\\hello.txt",
        chunk_index=0,
        chunk_text="hello world doc",
    )
    with (
        patch("windows_agent.indexer.cold_indexer.settings.EMBEDDING_PROVIDER", "gemini"),
        patch("windows_agent.indexer.cold_indexer.settings.GEMINI_API_KEY", "test-key"),
        patch("windows_agent.indexer.cold_indexer.httpx.Client", return_value=mock_client),
    ):
        patches = embedder.embed_batch([item])

    assert patches == []
    status = embedder.get_status()
    assert status["state"] == "backoff"
    assert status["reason"] == "http_429"
    assert status["cooldown_remaining_s"] > 0


def test_somebody_who_talks_is_here(monkeypatch):
    indexer = ColdFileIndexer()
    module = sys.modules[ColdFileIndexer.__module__]
    monkeypatch.setattr(indexer, "_idle_seconds", lambda: 600.0)
    monkeypatch.setattr(module, "microphone_in_use", lambda: True)
    assert not indexer._nobody_is_here()
    monkeypatch.setattr(module, "microphone_in_use", lambda: False)
    assert indexer._nobody_is_here()


def _answer(data):
    reply = MagicMock(status_code=200)
    reply.json.return_value = data
    client = MagicMock()
    client.__enter__.return_value.get.return_value = reply
    return client


def test_no_file_text_goes_to_gemini_before_the_user_allows_it(monkeypatch):
    module = sys.modules[ColdFileIndexer.__module__]
    monkeypatch.setattr(module.settings, "EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setattr(module.settings, "GEMINI_API_KEY", "test-key")
    indexer = ColdFileIndexer()
    embedder = indexer._cloud_embedder
    assert not embedder.can_embed_now()

    def config(client):
        monkeypatch.setattr(module.httpx, "Client", client)
        return indexer._fetch_remote_config()["online_embedding_enabled"], embedder.can_embed_now()

    with patch.object(type(module.settings), "save_index_preferences"):
        assert config(lambda **_k: _answer({"online_embedding_enabled": True})) == (True, True)
        assert config(lambda **_k: _answer({"online_embedding_enabled": False})) == (False, False)
        config(lambda **_k: _answer({"online_embedding_enabled": True}))
        # The service is down: nobody knows what the user wants, so nothing is sent.
        assert config(MagicMock(side_effect=OSError("down"))) == (False, False)
    assert embedder.get_status()["reason"] == "online_embedding_disabled"


def test_a_model_on_this_pc_needs_no_permission(monkeypatch):
    module = sys.modules[ColdFileIndexer.__module__]
    monkeypatch.setattr(module.settings, "EMBEDDING_PROVIDER", "ollama")
    assert QuotaSafeCloudEmbedder().can_embed_now()
