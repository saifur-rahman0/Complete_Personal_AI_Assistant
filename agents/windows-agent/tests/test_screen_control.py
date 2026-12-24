"""Clicking by name, and the checks that look at what is really on the screen."""

from types import SimpleNamespace

import pytest

from contracts.desktop.models import ComputerUseAction, ComputerUseActionType, ComputerUseMode, UIElementBox
from core_security.confirm_tokens import ConfirmTokenManager
from windows_agent.actions import ui_elements
from windows_agent.actions.computer_use import _VK_MAP, ComputerUseDriver, confirmation_details
from windows_agent.actions.gui_grounding import WindowBox
from windows_agent.actions.panic_guard import PanicKillSwitch
from windows_agent.actions.ui_elements import FocusInfo, match_score

CLAUDE = UIElementBox(label="Claude - 1 running window", control_type="button", left=1060, top=1040, right=1098, bottom=1080)


class Desktop:
    """A pretend desktop that records what a driver does to it."""

    def __init__(self, **driver_args) -> None:
        self.done: list[ComputerUseAction] = []
        self.raised: list[int] = []
        self.tokens = ConfirmTokenManager(secret="unit-test-secret")
        self.driver = ComputerUseDriver(
            panic=PanicKillSwitch(release_fn=lambda: []),
            tokens=self.tokens,
            drive_executor=lambda a: (self.done.append(a) or True, "ok"),
            cursor_pos_fn=lambda: (0, 0),
            last_input_fn=lambda: 1,
            raise_window_fn=lambda hwnd: self.raised.append(hwnd) or True,
            **driver_args,
        )

    def run(self, action: ComputerUseActionType, **fields):
        return self.driver.execute(ComputerUseAction(action=action, mode=ComputerUseMode.DRIVE, **fields))


def test_click_by_name_goes_to_the_middle_of_the_button():
    desktop = Desktop(element_finder=lambda q: CLAUDE.model_copy(update={"hwnd": 7}) if q == "Claude" else None)
    result = desktop.run(ComputerUseActionType.CLICK, target_query="Claude")
    assert result.status == "executed"
    assert (desktop.done[0].x, desktop.done[0].y) == (1079, 1060)
    assert desktop.raised == [7]


def test_unknown_name_clicks_nothing():
    desktop = Desktop()
    result = desktop.run(ComputerUseActionType.CLICK, target_query="Claude")
    assert result.status == "not_found" and "Claude" in result.message
    assert desktop.done == []


def test_real_button_name_decides_whether_to_ask():
    delete = UIElementBox(label="Delete", control_type="button", left=0, top=0, right=20, bottom=20)
    desktop = Desktop(element_at_fn=lambda x, y: delete)
    result = desktop.run(ComputerUseActionType.CLICK, x=10, y=10, target_label="Open settings")
    assert result.status == "confirmation_required" and desktop.done == []


def test_approved_click_by_name_runs_once():
    delete = CLAUDE.model_copy(update={"label": "Delete"})
    desktop = Desktop(element_finder=lambda q: delete, element_at_fn=lambda x, y: delete)
    action = ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRIVE, target_query="Delete")
    token, _, _ = desktop.tokens.mint(approval_id="a", action_type="computer_use", details=confirmation_details(action))
    approved = action.model_copy(update={"approval_id": "a", "confirm_token": token})
    assert desktop.driver.execute(approved).status == "executed"
    assert desktop.driver.execute(approved).status == "confirmation_required"
    assert len(desktop.done) == 1


@pytest.mark.parametrize(
    "focus",
    [
        FocusInfo(window_class="CASCADIA_HOSTING_WINDOW_CLASS"),
        FocusInfo(window_class="ConsoleWindowClass"),
        FocusInfo(window_class="#32770", window_title="Run"),
        FocusInfo(window_class="Chrome_WidgetWin_1", window_title="main.py - Code", name="Terminal 1, pwsh"),
    ],
)
def test_never_types_commands(focus):
    desktop = Desktop(focus_fn=lambda: focus)
    assert desktop.run(ComputerUseActionType.TYPE_TEXT, text="dir").status == "blocked"
    assert desktop.run(ComputerUseActionType.PRESS_KEYS, keys=["enter"]).status == "blocked"
    assert desktop.done == []


def test_asks_before_sending_a_message_or_filling_a_password():
    chat = Desktop(focus_fn=lambda: FocusInfo(window_title="WhatsApp", window_class="ApplicationFrameWindow"))
    assert chat.run(ComputerUseActionType.TYPE_TEXT, text="hello").status == "executed"
    assert chat.run(ComputerUseActionType.PRESS_KEYS, keys=["Enter"]).status == "confirmation_required"
    assert chat.run(ComputerUseActionType.TYPE_TEXT, text="hello\n").status == "confirmation_required"
    login = Desktop(focus_fn=lambda: FocusInfo(is_password=True, window_title="Sign in"))
    assert login.run(ComputerUseActionType.TYPE_TEXT, text="secret").status == "confirmation_required"


def test_names_are_matched_like_a_person_would():
    assert match_score("claude", "Claude - 1 running window") > match_score("claude", "Ask Claude anything")
    assert match_score("google chrome", "Google Chrome pinned") >= 0.95
    assert match_score("chrome", "Notepad") == 0
    assert match_score("", "Notepad") == 0


def test_assistant_window_is_looked_at_last(monkeypatch):
    windows = [
        WindowBox(1, "personal_ai_assistant_apps", 0, 0, 900, 900),
        WindowBox(2, "Program Manager", 0, 0, 900, 900),
        WindowBox(3, "Notes", 0, 0, 900, 900),
    ]
    monkeypatch.setattr(ui_elements, "list_visible_windows", lambda: windows)
    monkeypatch.setattr(ui_elements, "_is_really_visible", lambda hwnd: True)
    assert [w.hwnd for w in ui_elements.user_windows()] == [3, 1]


def _element(label: str, kind: str, top: int = 10) -> UIElementBox:
    return UIElementBox(label=label, control_type=kind, left=10, top=top, right=90, bottom=top + 20, hwnd=3, source="uiautomation")


@pytest.fixture
def chat_window(monkeypatch):
    """A chat list in front, without touching the real screen."""
    window = WindowBox(hwnd=3, title="WhatsApp", left=0, top=0, right=400, bottom=300)
    shown = [
        _element("Masud Alam", "text", 60), _element("Rahim", "listitem", 30), _element("Rahim", "text", 30),
        _element("Far below", "text", 900), _element("(2) WhatsApp", "tabitem"),
    ]
    fake_auto = SimpleNamespace(ControlFromHandle=lambda hwnd: hwnd)
    monkeypatch.setattr(ui_elements, "user_windows", lambda: [window])
    monkeypatch.setattr(ui_elements, "_taskbar", lambda auto, deadline: [])
    monkeypatch.setattr(ui_elements, "_walk", lambda auto, root, hwnd, deadline: shown)
    monkeypatch.setattr(ui_elements, "with_automation", lambda work, default: work(fake_auto))


def test_reading_the_screen_returns_the_names_in_it(chat_window):
    elements, texts = ui_elements.read_screen()
    assert [e.label for e in elements] == ["Rahim", "(2) WhatsApp"]
    assert texts == ["Rahim", "Masud Alam"]


def test_a_private_window_is_not_read(chat_window):
    assert ui_elements.read_screen(private_windows={3}) == ([], [])


def test_a_tab_is_found_when_the_user_says_tab(chat_window):
    found = ui_elements.find_element("WhatsApp tab")
    assert found is not None and found.label == "(2) WhatsApp"


def test_whole_keyboard_is_available():
    assert _VK_MAP["b"] == 0x42 and _VK_MAP["t"] == 0x54 and _VK_MAP["7"] == 0x37 and _VK_MAP["f12"] == 0x7B


def test_searching_above_the_allowed_folders_covers_only_those(tmp_path):
    from windows_agent.safety import SecurityValidationError
    from windows_agent.tools.file_tools import FileTools

    allowed, private = tmp_path / "home" / "Documents", tmp_path / "home" / "Secret"
    for folder in (allowed, private):
        folder.mkdir(parents=True)
        (folder / "report_note.txt").write_text("x", encoding="utf-8")
    tools = FileTools(allowed_roots=[allowed.resolve()])

    found = tools.search_files(tmp_path / "home", "*report_note*")
    assert [f.path for f in found] == [str((allowed / "report_note.txt").resolve())]
    with pytest.raises(SecurityValidationError):
        tools.search_files(private, "*report_note*")


def _box(label: str) -> UIElementBox:
    return UIElementBox(label=label, control_type="text", left=10, top=10, right=60, bottom=30)


def test_scrolling_goes_on_until_the_thing_is_visible():
    desktop = Desktop(survey_fn=lambda name: (_box(name) if len(desktop.done) >= 3 else None, len(desktop.done) + 1))
    result = desktop.run(ComputerUseActionType.SCROLL_TO, target_query="Budget link", dy=5)
    assert result.status == "executed" and [a.dy for a in desktop.done] == [5, 5, 5]


def test_scrolling_stops_at_the_end():
    desktop = Desktop(survey_fn=lambda _name: (None, min(len(desktop.done), 2) + 1))
    result = desktop.run(ComputerUseActionType.SCROLL_TO, target_query="Budget link")
    assert result.status == "not_found" and "down" in result.message and len(desktop.done) == 3


def test_what_is_loaded_but_out_of_sight_is_jumped_to(monkeypatch):
    seen, hidden = _box("Inbox"), _box("Budget link").model_copy(update={"offscreen": True})
    monkeypatch.setattr(ui_elements, "with_automation", lambda work, _default: work(None))
    monkeypatch.setattr(ui_elements, "_front_boxes", lambda _auto: ([seen, hidden], [seen]))
    monkeypatch.setattr(ui_elements, "_scrolled_into_view", lambda _auto, box: box.model_copy(update={"offscreen": False}))
    assert ui_elements.survey("inbox")[0] == seen
    found, view = ui_elements.survey("budget link")
    assert found.label == "Budget link" and not found.offscreen and view
    assert ui_elements.survey("something else")[0] is None


def test_looking_needs_no_control_but_scrolling_does():
    desktop = Desktop(find_visible_fn=_box, show_tab_fn=lambda matches: "WhatsApp" if matches("WhatsApp") else None)

    def run(kind, mode, **fields):
        return desktop.driver.execute(ComputerUseAction(action=kind, mode=mode, **fields)).status

    assert run(ComputerUseActionType.WAIT_FOR, ComputerUseMode.DRY_RUN, target_query="Inbox") == "executed"
    assert run(ComputerUseActionType.SCROLL_TO, ComputerUseMode.DRY_RUN, target_query="Inbox") == "preview"
    assert run(ComputerUseActionType.SCROLL_TO, ComputerUseMode.BACKGROUND, target_query="Inbox") == "requires_drive_mode"
    assert run(ComputerUseActionType.SWITCH_TAB, ComputerUseMode.DRIVE, target_query="whatsapp") == "executed"
    assert run(ComputerUseActionType.SWITCH_TAB, ComputerUseMode.DRIVE, target_query="gmail") == "not_found"
    assert run(ComputerUseActionType.WAIT_FOR, ComputerUseMode.DRIVE) == "failed"
    assert desktop.done == []


def test_waiting_ends(monkeypatch):
    desktop = Desktop()
    result = desktop.run(ComputerUseActionType.WAIT_FOR, target_query="Inbox", seconds=0.5)
    assert result.status == "not_found" and "0.5 seconds" in result.message
    desktop.driver.panic.trigger_abort("test")
    assert desktop.run(ComputerUseActionType.WAIT_FOR, target_query="Inbox").status == "aborted"


def test_the_pointer_of_jarvis_is_at_the_target_before_the_click():
    shown = []

    class Pointer:
        def show(self, x, y, label, wait=True):
            shown.append((x, y, label, len(desktop.done)))

        def click(self):
            shown.append("ring")

    desktop = Desktop(pointer=Pointer(), element_finder=lambda q: CLAUDE)
    desktop.run(ComputerUseActionType.CLICK, target_query="Claude")
    assert shown == [(1079, 1060, "Jarvis", 0), "ring"] and len(desktop.done) == 1


def test_a_broken_pointer_does_not_stop_the_work():
    desktop = Desktop(pointer=SimpleNamespace(), element_finder=lambda q: CLAUDE)
    assert desktop.run(ComputerUseActionType.CLICK, target_query="Claude").status == "executed"


def test_the_way_of_the_pointer():
    from windows_agent.actions.jarvis_cursor import between, draw_pointer, glide_seconds

    assert between((0, 0), (100, 50), 0) == (0, 0) and between((0, 0), (100, 50), 2) == (100, 50)
    assert 0.1 < glide_seconds((0, 0), (1, 1)) < glide_seconds((0, 0), (900, 0)) < glide_seconds((0, 0), (9000, 0)) < 0.5
    picture = draw_pointer("Jarvis", 1.0, ripple=0.5, opacity=0.5)
    assert picture.getpixel((36, 42))[3] > 100 and picture.getpixel((250, 90))[3] == 0


def test_a_long_page_keeps_its_beginning_and_its_end():
    page = ui_elements.pick_lines([f"line {i}" for i in range(4000)], {}, "")
    assert page["text"].startswith("line 0") and page["text"].endswith("line 3999") and len(page["text"]) < 9100


def test_looking_for_one_thing_on_a_page():
    lines = ["Rahim", "here is the budget", "10:42", "something else", "bye"]
    links = {"https://docs.test/budget": "open", "https://example.test": "Example"}
    page = ui_elements.pick_lines(lines, links, "Budget")
    assert page == {"text": "Rahim\nhere is the budget\n10:42", "links": [{"text": "open", "url": "https://docs.test/budget"}]}
