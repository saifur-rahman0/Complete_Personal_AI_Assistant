"""Documents lying directly in the user's home folder can be read, nothing else there."""

from pathlib import Path

import pytest

from windows_agent.config import settings
from windows_agent.safety import SecurityValidationError, validate_path
from windows_agent.tools.file_tools import FileTools

PAGE = """<html><head><title>Battery report</title><style>%s</style></head>
<body><h1>Installed</h1><table><tr><td>DESIGN CAPACITY</td><td>51,051 mWh</td></tr></table><script>var hidden = 1;</script></body></html>"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    (tmp_path / "Documents").mkdir()
    (tmp_path / ".ssh").mkdir()
    for name in ("battery-report.html", ".secret.txt", "settings.json", "Documents/battery-notes.html", ".ssh/battery.txt"):
        (tmp_path / name).write_text(PAGE % ("a{color:red}" * 3000), encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(settings, "ALLOWED_ROOT_PATHS", "")
    monkeypatch.setattr(type(settings), "get_allowed_roots", lambda self: [tmp_path / "Documents"])
    return tmp_path


def test_a_report_in_the_home_folder_is_read_as_its_visible_text(home):
    read = FileTools().read_file_content(home / "battery-report.html")
    assert "DESIGN CAPACITY | 51,051 mWh" in read["content"]
    assert "color" not in read["content"] and "hidden" not in read["content"]
    assert read["truncated"] is False


@pytest.mark.parametrize("name", [".secret.txt", "settings.json", ".ssh/battery.txt"])
def test_hidden_files_settings_and_subfolders_stay_closed(home, name):
    with pytest.raises(SecurityValidationError):
        FileTools().read_file_content(home / name)


def test_documents_there_cannot_be_changed(home):
    with pytest.raises(SecurityValidationError):
        validate_path(home / "battery-report.html", [home / "Documents"], home=home)


def test_a_search_of_the_home_folder_finds_them(home):
    names = {f.name for f in FileTools().search_files(home.parent, "*battery*")}
    assert names == {"battery-report.html", "battery-notes.html"}
    assert {f.name for f in FileTools().search_files(home / "Documents", "*battery*")} == {"battery-notes.html"}


def test_folders_chosen_by_hand_are_the_only_ones(home, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_ROOT_PATHS", str(home / "Documents"))
    with pytest.raises(SecurityValidationError):
        FileTools().read_file_content(home / "battery-report.html")
