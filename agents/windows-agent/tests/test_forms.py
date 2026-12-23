"""Reading a form like a person, filling it in without guessing, and what stays with the user."""

from types import SimpleNamespace

import pytest

from contracts.desktop.models import ComputerUseActionType, FormValue
from test_screen_control import Desktop
from windows_agent.actions import forms, ui_elements
from windows_agent.actions.forms import FormFiller, collect_fields, is_private_field, parse_date
from windows_agent.actions.gui_grounding import WindowBox
from windows_agent.actions.panic_guard import PanicKillSwitch, chat_app
from windows_agent.actions.ui_elements import FocusInfo, Node


def node(kind: str, name: str = "", x: int = 200, y: int = 0, w: int = 150, h: int = 20, **more) -> Node:
    return Node(element=SimpleNamespace(), name=name, kind=kind, left=x, top=y, right=x + w, bottom=y + h, **more)


def test_fields_are_named_like_a_person_would_read_them():
    fields = [f.info for f in collect_fields([
        node("text", "Full name *", x=20, y=0), node("edit", "", y=0, required=True),
        node("text", "Email address", x=200, y=40), node("edit", "you@example.com", y=64, help_text="you@example.com"),
        node("text", "Question one", x=20, y=120), node("edit", "Your answer", y=144, x=20),
        node("text", "Question two", x=20, y=200), node("edit", "Your answer", y=224, x=20),
        node("edit", "Phone", y=260, value="017"), node("edit", "Phone", y=290),
        node("edit", "Fixed", y=320, read_only=True), node("edit", "Greyed", y=350, enabled=False),
        node("edit", "Password", y=380, is_password=True), node("edit", "NID number", y=410, value="199"),
    ])]
    assert [f.label for f in fields] == [
        "Full name", "Email address", "Question one", "Question two", "Phone", "Phone (2)", "Password", "NID number",
    ]
    assert fields[0].required and fields[4].value == "017"
    assert [f.label for f in fields if f.private] == ["Password", "NID number"] and fields[-1].value == ""


def test_radio_buttons_are_one_question():
    group = node("group", "Gender", x=0, y=0, w=400, h=60)
    fields = [f.info for f in collect_fields([
        group, node("radiobutton", "Male", x=10, y=20, w=20, selected=False), node("radiobutton", "Female", x=80, y=20, w=20, selected=True),
        node("text", "Shift", x=10, y=200), node("radiobutton", "Morning", x=10, y=230, w=20), node("radiobutton", "Evening", x=10, y=260, w=20),
        node("text", "Size", x=10, y=500), node("radiobutton", "Big", x=10, y=530, w=20),
        node("checkbox", "I agree", y=600, toggle=1),
    ])]
    assert [(f.label, f.options, f.value) for f in fields] == [
        ("Gender", ["Male", "Female"], "Female"), ("Shift", ["Morning", "Evening"], ""), ("Size", ["Big"], ""), ("I agree", [], "yes"),
    ]


def test_the_parts_of_a_date_are_one_field():
    date_box = [
        node("edit", "Date of birth", y=0),
        node("spinner", "Day Date of birth", x=205, w=20, value="23"), node("spinner", "Month Date of birth", x=230, w=30, value="May"),
        node("spinner", "Year Date of birth", x=265, w=30, value="1999"),
    ]
    (field,) = collect_fields(date_box)
    assert (field.info.kind, field.info.value) == ("date", "23-May-1999")
    assert forms._took_effect(field.info, "1999-05-23") and not forms._took_effect(field.info, "1999-06-23")
    assert str(parse_date("5/3/2001")) == "2001-03-05" and parse_date("31/2/2001") is None and parse_date("soon") is None


@pytest.mark.parametrize(
    ("label", "private"),
    [
        ("Password", True), ("Confirm password", True), ("Card number", True), ("CVV", True), ("Passport number", True), ("NID", True),
        ("Bank account number", True), ("Verification code", True), ("এনআইডি নম্বর", True),
        ("Full name", False), ("Passport office district", False), ("Phone number", False), ("Pin code area", True), ("Opinion", False),
    ],
)
def test_private_fields(label, private):
    assert is_private_field(label) is private


@pytest.mark.parametrize(
    ("wanted", "index"), [("bangladesh", 1), ("Bangla", None), ("Dhaka", None), ("Science", 2), ("science  (BSc)", 2)]
)
def test_an_option_is_never_guessed(wanted, index):
    assert forms._pick(wanted, ["India", "Bangladesh", "Science (BSc)", "Dhaka North", "Dhaka South"]) == index


@pytest.fixture
def page(monkeypatch):
    """A page with a few fields whose values can really be set."""
    def setup(refuses=()):
        nodes = [
            node("edit", "Full name", y=0), node("edit", "Password", y=30, is_password=True), node("checkbox", "I agree", y=60, toggle=0),
            node("edit", "Stubborn", y=90),
        ]
        by_element = {id(n.element): n for n in nodes}

        def set_value(_auto, element, text):
            if by_element[id(element)].name in refuses:
                return False
            by_element[id(element)].value = text
            return True

        monkeypatch.setattr(ui_elements, "read_nodes", lambda auto, hwnd=None, below=None: nodes)
        monkeypatch.setattr(ui_elements, "is_browser", lambda hwnd: False)
        monkeypatch.setattr(ui_elements, "set_value", set_value)
        monkeypatch.setattr(ui_elements, "get_value", lambda _a, element: by_element[id(element)].value)
        monkeypatch.setattr(ui_elements, "toggle", lambda _a, element: setattr(by_element[id(element)], "toggle", 1))
        monkeypatch.setattr(ui_elements, "bring_to_front", lambda hwnd: True)
        monkeypatch.setattr(ui_elements, "window_class", lambda hwnd: "Chrome_WidgetWin_1")
        monkeypatch.setattr(ui_elements, "with_automation", lambda work, default: work(None))
        monkeypatch.setattr(ui_elements, "user_windows", lambda: [WindowBox(5, "Job form", 0, 0, 900, 900)])
        monkeypatch.setattr(forms, "_SETTLE_S", 0)
        return nodes
    return setup


def _filler(**more) -> FormFiller:
    unused = lambda *_a: pytest.fail("the real mouse and keyboard must not be used")  # noqa: E731
    return FormFiller(**{
        "type_text": unused, "click": unused, "select_all": unused, "user_is_quiet": lambda: False,
        "panic": PanicKillSwitch(release_fn=lambda: []), **more,
    })


def test_filling_in_reports_what_each_field_shows(page):
    nodes = page(refuses=("Stubborn",))
    values = [
        FormValue(label="full name", value="রহিম"), FormValue(label="Password", value="x"), FormValue(label="I agree", value="yes"),
        FormValue(label="Salary", value="5"), FormValue(label="Stubborn", value="a"), FormValue(label="I agree", value="maybe"),
    ]
    results = forms.fill_form(values, _filler())
    assert [(r.label, r.ok) for r in results] == [
        ("Full name", True), ("Password", False), ("I agree", True), ("Salary", False), ("Stubborn", False), ("I agree", False),
    ]
    assert nodes[0].value == "রহিম" and nodes[1].value == ""
    assert "user has to type" in results[1].problem and "no such field" in results[3].problem and "did not accept" in results[4].problem


def test_a_stop_ends_the_filling(page):
    nodes = page()
    panic = PanicKillSwitch(release_fn=lambda: [])
    panic.trigger_abort("test")
    results = forms.fill_form([FormValue(label="Full name", value="a")], _filler(panic=panic))
    assert results[0].problem == "Stopped by the user." and nodes[0].value == ""


def test_private_windows_terminals_and_the_assistant_are_left_alone(page, monkeypatch):
    page()
    assert forms.read_form().title == "Job form"
    assert forms.read_form(private_windows={5}) is None
    monkeypatch.setattr(ui_elements, "window_class", lambda hwnd: "ConsoleWindowClass")
    assert forms.read_form() is None and forms.fill_form([], _filler()) is None
    monkeypatch.setattr(ui_elements, "window_class", lambda hwnd: "x")
    monkeypatch.setattr(ui_elements, "user_windows", lambda: [WindowBox(5, "personal_ai_assistant_apps", 0, 0, 9, 9)])
    assert forms.read_form() is None


TYPE, KEYS, CLICK = ComputerUseActionType.TYPE_TEXT, ComputerUseActionType.PRESS_KEYS, ComputerUseActionType.CLICK


def test_writing_a_message_asks_only_when_it_is_sent():
    chat = Desktop(focus_fn=lambda: FocusInfo(window_title="WhatsApp", control_type="edit"))
    assert chat.run(TYPE, text="hi", target_label="send a message to Masud").status == "executed"
    assert chat.run(KEYS, keys=["backspace"], target_label="delete the last letter").status == "executed"
    assert chat.run(KEYS, keys=["ctrl", "a"], target_label="delete everything typed").status == "executed"
    assert chat.run(KEYS, keys=["delete"]).status == "executed"
    asked = chat.run(KEYS, keys=["enter"])
    assert (asked.status, asked.safety_reason) == ("confirmation_required", "sending_message_or_email")
    assert chat_app("(3) WhatsApp - Google Chrome") == "whatsapp" and chat_app("Inbox - Gmail") == ""


def test_what_really_matters_still_asks():
    explorer = Desktop(focus_fn=lambda: FocusInfo(window_title="Documents", control_type="listitem"))
    assert explorer.run(KEYS, keys=["Delete"]).safety_reason == "deleting_files_or_data"
    assert explorer.run(KEYS, keys=["shift", "delete"]).status == "confirmation_required"
    assert explorer.run(TYPE, text="4111", target_label="card number").safety_reason == "checkout_or_payment"
    assert explorer.run(CLICK, x=1, y=1, target_label="Publish").safety_reason == "publishing_publicly"
    assert explorer.run(CLICK, x=1, y=1, target_label="Submit application").safety_reason == "submitting_a_form"
    assert explorer.run(CLICK, x=1, y=1, target_label="Next").status == "executed"


def test_enter_in_a_filled_in_form_asks_because_it_submits(page):
    page()
    desktop = Desktop(focus_fn=lambda: FocusInfo(window_title="Job form", control_type="edit"), front_window_fn=lambda: 5)
    assert desktop.run(KEYS, keys=["enter"]).status == "executed"
    assert desktop.driver.fill_form([FormValue(label="Full name", value="a")])[0].ok
    assert desktop.run(KEYS, keys=["enter"]).safety_reason == "submitting_a_form"
    assert desktop.run(KEYS, keys=["tab"]).status == "executed"


def test_text_goes_only_into_the_named_field():
    asked = []
    desktop = Desktop(focus_field_fn=lambda q: asked.append(q) or (q == "Search", ["Search", "Name"]))
    missing = desktop.run(TYPE, text="hi", target_query="Subject")
    assert missing.status == "not_found" and "Fields here: Search, Name" in missing.message and desktop.done == []
    assert desktop.run(TYPE, text="hi", target_query="Search").status == "executed"
    assert asked == ["Subject", "Search"]


def test_an_approved_action_waits_for_the_hand_on_the_mouse():
    ticks = iter([1000, 1000, 1000, 1000])
    desktop = Desktop()
    desktop.driver._last_input_fn, desktop.driver._now_tick_fn = (lambda: 900), (lambda: next(ticks, 5000))
    assert desktop.driver.wait_until_user_rests(5) is True
    desktop.driver._now_tick_fn = lambda: 1000
    assert desktop.driver.wait_until_user_rests(0.15) is False


