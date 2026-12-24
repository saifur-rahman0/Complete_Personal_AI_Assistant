import json
from pathlib import Path
import sys
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont
import pytest

from windows_agent.indexer import image_text, media_info
from windows_agent.indexer.image_text import BY_MODEL, BY_WINDOWS, ImageReader, keep_real_words, open_pdf_pages, open_picture

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="uses Windows text recognition")


def _picture(text: str = "", size=(1000, 300)) -> Image.Image:
    image = Image.new("RGB", size, "white")
    if text:
        ImageDraw.Draw(image).text((40, 100), text, fill="black", font=ImageFont.load_default(size=48))
    return image


class _Ocr:
    def read(self, _image):
        return "read offline"


def _model(monkeypatch, status: int, answer: object = None) -> list:
    asked = []

    class _Client:
        def __init__(self, **_kwargs): ...
        def __enter__(self): return self
        def __exit__(self, *_): return False

        def post(self, _url, **request):
            asked.append(request)
            body = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}
            return SimpleNamespace(status_code=status, json=lambda: body)

    monkeypatch.setattr(image_text.httpx, "Client", _Client)
    monkeypatch.setattr(image_text.settings, "GEMINI_API_KEY", "test")
    return asked


@windows_only
def test_windows_reads_a_picture_and_a_scanned_page(tmp_path: Path):
    _picture("Invoice 2041 total 12500").save(tmp_path / "bill.png")
    _picture("Contract with Rahman").save(tmp_path / "scan.pdf")
    reader = ImageReader()

    picture = reader.read([open_picture(tmp_path / "bill.png")], use_model=False)
    assert "Invoice 2041" in picture.text and picture.read_by == BY_WINDOWS
    assert "Contract with Rahman" in reader.read(open_pdf_pages(tmp_path / "scan.pdf"), use_model=False).text
    assert reader.read([_picture()], use_model=False).read_by == ""


def test_dark_text_on_a_transparent_ground_stays_readable(tmp_path: Path):
    Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(tmp_path / "logo.png")
    assert open_picture(tmp_path / "logo.png").getpixel((5, 5)) == (255, 255, 255)


def test_specks_in_a_photo_are_not_text():
    assert keep_real_words(["i l", ". -", "Oo"]) == ""
    assert keep_real_words(["Exit", "|"]) == ""
    assert keep_real_words(["Main Street", "12500", ".."]) == "Main Street\n12500"


def test_the_model_says_what_a_picture_shows(monkeypatch):
    _model(monkeypatch, 200, {"text": "মোট টাকা", "description": "A  bill.", "kind": "Receipt", "tags": ["bill", ""]})
    found = ImageReader(_Ocr()).read([_picture()], use_model=True)
    assert (found.text, found.description, found.kind, found.tags, found.read_by) == ("মোট টাকা", "A bill.", "receipt", ["bill"], BY_MODEL)


@pytest.mark.parametrize("status,answer", [(429, None), (200, ["not", "an", "object"])])
def test_windows_takes_over_when_the_model_does_not_answer(monkeypatch, status, answer):
    asked = _model(monkeypatch, status, answer)
    reader = ImageReader(_Ocr())
    assert reader.read([_picture()], use_model=True).text == "read offline"
    reader.read([_picture()], use_model=True)
    assert len(asked) == (1 if status == 429 else 2)  # no more requests for a while when the quota is used up


def test_background_reading_never_asks_the_model(monkeypatch):
    asked = _model(monkeypatch, 200, {})
    assert ImageReader(_Ocr()).read([_picture()], use_model=False).read_by == BY_WINDOWS
    assert not asked


def test_metadata_of_a_photo(tmp_path: Path):
    exif = Image.Exif()
    exif[0x010F], exif[0x0110], exif[0x0112] = "Canon", "Canon EOS 200D", 6
    exif.get_ifd(0x8769)[0x9003] = "2024:05:01 18:30:00"
    exif.get_ifd(0x8825).update({1: "N", 2: (23.0, 45.0, 0.0), 3: "E", 4: (90.0, 24.0, 0.0)})
    _picture().save(tmp_path / "a.jpg", exif=exif)

    info = media_info.read_info(tmp_path / "a.jpg", "image")

    assert info == {
        "width": 300, "height": 1000, "taken_at": "2024-05-01T18:30:00", "camera": "Canon EOS 200D", "latitude": 23.75, "longitude": 90.4,
    }
    assert "taken 01 May 2024 18:30" in media_info.describe_info(info)


def test_the_day_in_a_name_is_used_and_damaged_files_say_nothing(tmp_path: Path):
    _picture().save(tmp_path / "IMG-20240501-WA0003.jpg")
    assert media_info.read_info(tmp_path / "IMG-20240501-WA0003.jpg", "image")["taken_at"] == "2024-05-01"
    (tmp_path / "broken.jpg").write_bytes(b"no picture")
    (tmp_path / "broken.docx").write_bytes(b"no archive")
    assert media_info.read_info(tmp_path / "broken.jpg", "image") == {}
    assert media_info.read_info(tmp_path / "broken.docx", "document") == {}
