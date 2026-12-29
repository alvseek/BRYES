"""BRYES — controls tests on a fake tree: no window is read.

Run:  python devices/test_controls.py
"""
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from devices import controls  # noqa: E402
from devices.controls import ControlsUnavailable, collect, read_controls  # noqa: E402


class Node:
    """One UI Automation control. An attribute that is an exception is raised when read."""

    def __init__(self, role, name="", rect=(10, 20, 30, 40), children=(), **more):
        self.values = {"ControlTypeName": role + "Control", "Name": name, "AutomationId": "",
                       "IsOffscreen": False, "IsPassword": False, "value": None, "on": None,
                       "BoundingRectangle": SimpleNamespace(
                           left=rect[0], top=rect[1], right=rect[2], bottom=rect[3]), **more}
        self.children, self.next, self.asked = list(children), None, []
        for one, other in zip(self.children, self.children[1:], strict=False):
            one.next = other

    def __getattr__(self, name):
        self.asked.append(name)
        value = self.values[name]
        if isinstance(value, Exception):
            raise value
        return value

    def GetFirstChildControl(self):
        self.asked.append("children")
        return self.children[0] if self.children else None

    def GetNextSiblingControl(self):
        return self.next


def read(*children, origin=(0, 0), limit=100, clock=lambda: 0.0):
    return collect(Node("Window", children=children), lambda node: node.value, origin, limit, 5,
                   clock)


def names(result):
    return [entry["name"] for entry in result["controls"]]


def test_a_tree():
    result = read(
        Node("Group", "form", children=[
            Node("Edit", "City", (110, 220, 210, 240), value="Bandung", AutomationId="city"),
            Node("Button", "Save")]),
        Node("Text", "Ready"), origin=(100, 200))
    assert result["supported"] is True and "limit_reached" not in result
    assert names(result) == ["form", "City", "Save", "Ready"], "in reading order"
    assert result["controls"][1] == {"role": "Edit", "name": "City", "value": "Bandung",
                                     "automation_id": "city", "rect": [10, 20, 110, 40]}
    assert set(result["controls"][2]) == {"role", "name", "rect"}, "empty fields are left out"
    print("PASS: controls come in order, positioned in the frame, with empty fields left out")


def test_passwords():
    for says in (True, OSError("will not say")):
        inside = Node("Text", "hunter2")
        secret = Node("Edit", "Password", IsPassword=says, value="hunter2", children=[inside])
        result = read(secret, Node("Button", "Sign in"))
        assert names(result) == ["Password", "Sign in"]
        assert "hunter2" not in json.dumps(result)
        assert "value" not in secret.asked and "children" not in secret.asked, secret.asked
    print("PASS: a password is never even asked for, nor when the app will not say")


def test_visible_only():
    result = read(
        Node("List", "scrolled away", IsOffscreen=True, children=[Node("ListItem", "hidden")]),
        Node("Group", "no size", (0, 0, 0, 0), children=[Node("Button", "shown")]),
        Node("Button", "gone", BoundingRectangle=OSError("gone")),
        Node("Button", "after"))
    assert names(result) == ["shown", "after"], names(result)
    print("PASS: hidden controls are left out, and one that vanished does not stop the rest")


def test_limits():
    many = [Node("Button", str(n)) for n in range(5)]
    result = read(*many, limit=3)
    assert names(result) == ["0", "1", "2"] and result["limit_reached"] == "count"
    result = read(*[Node("Button", str(n)) for n in range(3)], limit=3)
    assert len(result["controls"]) == 3 and "limit_reached" not in result, "exactly full"

    ticks = iter(range(100))
    result = read(*[Node("Button", str(n)) for n in range(50)], clock=lambda: next(ticks))
    assert names(result) == ["0", "1", "2", "3"] and result["limit_reached"] == "time"
    late = iter((0, 9))
    try:
        read(Node("Button"), clock=lambda: next(late))
    except ControlsUnavailable:
        pass
    else:
        raise AssertionError("no answer in time was reported as an answer")
    print("PASS: both limits stop the reading and are named in the answer")


def test_what_cannot_be_clicked():
    """The practice form of the first live test: Notes ran below the page, Submit was scrolled away."""
    page = Node("Document", "Form", (0, 100, 1000, 900), value="https://example.test/", children=[
        Node("Edit", "Name", (10, 120, 200, 150), value="Sam"),
        Node("Edit", "Notes", (10, 880, 200, 960)),
        Node("Text", "Edge", (10, 898, 200, 960)),
        Node("Group", "rest", (10, 970, 900, 1400), IsOffscreen=True, children=[
            Node("Text", "words", IsOffscreen=True),
            Node("CheckBox", "Agree", IsOffscreen=True, on=True),
            Node("Edit", "Code", IsOffscreen=True, IsPassword=True, value="hunter2"),
            Node("Button", "Submit", (10, 1000, 200, 1040), IsOffscreen=True)]),
        Node("CheckBox", "Lunch", (10, 200, 30, 220), on=False)])

    def look(**more):
        return collect(page, lambda n: n.value, (0, 50), 100, 5, lambda: 0.0,
                       bounds=(0, 100, 1000, 900), checked=lambda n: n.on, **more)

    result = look(page=True)
    assert names(result) == ["Form", "Name", "Notes", "Edge", "Lunch", "Agree", "Code", "Submit"]
    by_name = {entry["name"]: entry for entry in result["controls"]}
    assert by_name["Notes"]["rect"] == [10, 830, 200, 910]
    assert by_name["Notes"]["visible"] == [10, 830, 200, 850], "the part one can click"
    assert by_name["Edge"]["out_of_view"] is True and "visible" not in by_name["Name"]
    assert by_name["Submit"]["out_of_view"] is True and "visible" not in by_name["Submit"]
    assert (by_name["Agree"]["checked"], by_name["Lunch"]["checked"]) == (True, False)
    assert "hunter2" not in json.dumps(result), "a password is never read, in view or not"
    assert names(look()) == ["Name", "Notes", "Edge", "Lunch"], "a whole window lists what is in view"

    many = Node("Document", "Long", value="x", children=[Node("List", "all", IsOffscreen=True, children=[
        Node("Button", str(n), IsOffscreen=True) for n in range(100)])])
    result = collect(many, lambda n: n.value, (0, 0), 500, 5, lambda: 0.0, page=True)
    assert len(result["controls"]) == 1 + controls.MAX_AWAY and result["limit_reached"] == "count"
    print("PASS: a cut-off control gives the part one can click, and scrolled-away fields say so")


def test_an_app_that_publishes_nothing():
    title_bar = [Node("TitleBar", "My game", children=[Node("Button", "Close")])]
    for children in ([], title_bar, title_bar + [Node("Pane"), Node("Pane")]):
        assert read(*children) == {"supported": False, "controls": []}
    result = read(*title_bar, Node("Pane", children=[Node("Button", "Play")]))
    assert result["supported"] and "Play" in names(result) and "Close" in names(result)
    print("PASS: what Windows adds by itself does not count as published")


def test_the_separate_process():
    calls = []

    def run(command, **options):
        calls.append((command, options))
        return SimpleNamespace(returncode=0, stdout=b'{"supported": false, "controls": []}')

    def fails(error=None, code=1, stderr=b"Traceback\nCOMError: gone\n"):
        def run(*_args, **_options):
            if error:
                raise error
            return SimpleNamespace(returncode=code, stdout=b"", stderr=stderr)
        return run

    with patch.object(controls.importlib.util, "find_spec", lambda name: name):
        assert read_controls(0x1A, (-1920, 0), run=run) == {"supported": False, "controls": []}
        command, options = calls[0]
        assert command[0] == sys.executable and command[3:] == ["26", "-1920", "0", "500", "5.0"]
        assert options["timeout"] > 5
        read_controls(0x1A, (0, 0), True, run=run)
        assert calls[1][0][-1] == "--page"
        answers = [b'{"supported": true, "controls": [], "page_missing": true}'] * 2 + [
            b'{"supported": true, "controls": [], "part": "page"}']
        with patch.object(controls.time, "sleep"):
            assert read_controls(1, (0, 0), True, run=lambda *_a, **_k: SimpleNamespace(
                returncode=0, stdout=answers.pop(0))) == {
                    "supported": True, "controls": [], "part": "page"}, "asked again by a new process"
            clock = iter((0, 99))
            with patch.object(controls.time, "monotonic", lambda: next(clock)):
                assert read_controls(1, (0, 0), run=lambda *_a, **_k: SimpleNamespace(
                    returncode=0, stdout=b'{"supported": true, "controls": [], "page_missing": true}')
                    ) == {"supported": True, "controls": []}, "and not for ever"
        def never(window):
            calls = []

            def run(command, **_options):
                calls.append(command[-1] == "--page")
                return SimpleNamespace(returncode=0, stdout=json.dumps(
                    {"supported": True, "controls": [], "page_missing": True, "page_window": window}
                    if calls[-1] else {"supported": True, "controls": ["all"]}).encode())
            clock = iter((0, 1.5, 99, 200, 299) if window == "hidden" else (0, 99, 200, 299))
            with patch.object(controls.time, "sleep"), \
                    patch.object(controls.time, "monotonic", lambda: next(clock)):
                return read_controls(1, (0, 0), True, run=run), calls

        assert never(None) == ({"supported": True, "controls": ["all"]}, [True, False]), \
            "a dialog of the browser has no page and is read whole"
        for window, words in (("shown", "not published"), ("hidden", "Bring it forward")):
            try:
                never(window)
            except ControlsUnavailable as exc:
                assert words in str(exc), "the user's tabs are no answer to a question about a page"
            else:
                raise AssertionError("a page that never came was not reported")
        for broken, words in ((fails(subprocess.TimeoutExpired("x", 1)), "did not answer"),
                              (fails(), "COMError: gone"), (fails(stderr=b""), "could not")):
            try:
                read_controls(1, (0, 0), run=broken)
            except ControlsUnavailable as exc:
                assert words in str(exc), exc
            else:
                raise AssertionError(words)
    with patch.object(controls.importlib.util, "find_spec", lambda name: None):
        try:
            read_controls(1, (0, 0), run=None)
        except ControlsUnavailable as exc:
            assert "uiautomation" in str(exc) and "pip install" in str(exc)
        else:
            raise AssertionError("a missing library was not reported")
    print("PASS: a hung, failed or missing reader is a clear error")


def test_the_command_line():
    """The real file as a real process, with a stand-in library, as the Bridge starts it."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "uiautomation.py").write_text(
            "from types import SimpleNamespace as S\n"
            "print('noise the library prints')\n"
            "Logger = S(SetLogFile=lambda name: None)\n"
            "PatternId = S(ValuePattern=1)\n"
            "button = S(ControlTypeName='ButtonControl', Name='\\u2014 OK', AutomationId='',\n"
            "           BoundingRectangle=S(left=0, top=5, right=9, bottom=9), IsOffscreen=False,\n"
            "           IsPassword=False, GetPattern=lambda _id: S(Value='on'),\n"
            "           GetFirstChildControl=lambda: None, GetNextSiblingControl=lambda: None)\n"
            "def ControlFromHandle(hwnd):\n"
            "    return S(GetFirstChildControl=lambda: button,\n"
            "             BoundingRectangle=S(left=-9, top=0, right=99, bottom=99)) if hwnd == 26 else None\n",
            encoding="utf-8")
        with patch.dict(os.environ, {"PYTHONPATH": folder}), \
                patch.object(controls.importlib.util, "find_spec", lambda name: name):
            assert read_controls(26, (-10, 5)) == {"supported": True, "controls": [
                {"role": "Button", "name": "\u2014 OK", "value": "on", "rect": [10, 0, 19, 4]}]}
            try:
                read_controls(27, (0, 0))
            except ControlsUnavailable as exc:
                assert "no such window" in str(exc)
            else:
                raise AssertionError("a missing window was accepted")
    print("PASS: the reader process answers in clean JSON whatever the library prints")


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"\nPASS: all {len(tests)} controls checks green")
