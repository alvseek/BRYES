"""BRYES — HostInput tests (model-free, and mouse-free).

Events go into a fake desk that remembers what is pressed, so nothing here touches the real
pointer or keyboard. What it checks: the events are the ones pyautogui would send, each carries
the tag, and an interrupt or a refusal at any point leaves nothing pressed.

Run:  python devices/test_host_input.py
"""
import ctypes
import os
import sys
from ctypes import wintypes
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pyautogui  # noqa: E402

from devices import host_input as hi  # noqa: E402
from devices.host_input import HostInput, Interrupted  # noqa: E402
from devices.windows import INPUT_TAG  # noqa: E402

KEY_UP, WHEEL = 0x0002, 0x0800
BUTTONS = {0x0002: "left", 0x0008: "right", 0x0020: "middle"}       # down flag; up is twice it


class Desk:
    """The library and SendInput in one: records every step, and what is pressed after it."""

    PAUSE = 0.1
    platformModule = pyautogui.platformModule
    isShiftCharacter = staticmethod(pyautogui.isShiftCharacter)

    def __init__(self, accept=None):
        self.steps, self.down, self.tags, self.sends = [], set(), [], 0
        self.FAILSAFE = True
        self.accept = accept or (lambda send, count: count)

    def moveTo(self, x, y, duration=0, _pause=True):
        assert duration == 0 and not _pause
        self.steps.append(("move", x, y))

    def position(self):
        return (11, 22)

    def sleep(self, seconds):
        self.steps.append(("sleep", round(seconds, 3)))

    def send(self, events):
        accepted = self.accept(self.sends, len(events))
        self.sends += 1
        for event in list(events)[:accepted]:
            if event.type == 1:
                self.tags.append(event.ki.dwExtraInfo)
                self.key(event.ki.wVk, event.ki.dwFlags)
            else:
                self.tags.append(event.mi.dwExtraInfo)
                self.mouse(event.mi.dwFlags, event.mi.mouseData)
        return accepted

    def key(self, code, flags):
        up = bool(flags & KEY_UP)
        self.steps.append(("key up" if up else "key down", code))
        (self.down.discard if up else self.down.add)(code)

    def mouse(self, flags, data):
        if flags & WHEEL:
            self.steps.append(("wheel", ctypes.c_long(data).value))
        for flag, name in BUTTONS.items():
            if flags & flag:
                self.steps.append(("button down", name))
                self.down.add(name)
            if flags & (flag << 1):
                self.steps.append(("button up", name))
                self.down.discard(name)


class Clipboard:
    def __init__(self):
        self.copied = []

    def copy(self, text):
        self.copied.append(text)


def ours(action, **desk):
    """The steps one HostInput action takes, with the module's sleep recorded, not performed."""
    desk = Desk(**desk)
    with patch.object(hi, "time", desk):
        action(HostInput(bind=desk, clipboard=Clipboard(), send=desk.send))
    return desk


def library(action):
    """The steps pyautogui itself takes for the same thing, on a fake user32."""
    desk, at = Desk(), [0, 0]

    def set_cursor(x, y):
        at[:] = x, y
        desk.steps.append(("move", x, y))

    def get_cursor(pointer):
        pointer._obj.x, pointer._obj.y = at

    user32 = SimpleNamespace(
        SetCursorPos=set_cursor, GetCursorPos=get_cursor, GetSystemMetrics=lambda _: 1000,
        keybd_event=lambda code, _scan, flags, _extra: desk.key(code & 0xFF, flags),
        mouse_event=lambda flags, _x, _y, data, _extra: desk.mouse(flags, data))
    fake = SimpleNamespace(windll=SimpleNamespace(user32=user32), wintypes=wintypes,
                           byref=ctypes.byref, c_long=ctypes.c_long)

    def sleep(seconds):
        if seconds:
            desk.sleep(seconds)

    with patch.object(pyautogui.platformModule, "ctypes", fake), \
            patch.object(pyautogui, "time", SimpleNamespace(sleep=sleep)), \
            patch.object(pyautogui, "FAILSAFE", False):
        action(pyautogui)
    return desk


def without_idle_moves(steps):
    """Drop moves to where the pointer already is: pyautogui repeats one at each end of a drag."""
    kept, at = [], None
    for step in steps:
        if step[0] == "move":
            if step == at:
                continue
            at = step
        kept.append(step)
    return kept


def test_every_verb_sends_what_pyautogui_sent():
    def drag(py):
        py.moveTo(10, 20, duration=0)
        py.dragTo(110, 60, duration=0.2, button="left")

    def scroll(py):
        py.moveTo(5, 6, duration=0)
        py.scroll(-3 * 120)                    # pyautogui passes Windows' own unit through

    def hold(py):
        py.keyDown("ctrl")
        py.keyDown("shift")
        py.sleep(0.5)
        py.keyUp("shift")
        py.keyUp("ctrl")

    def two_lines(py):
        py.write("One, two?", interval=0)
        py.press("enter")
        py.write("x@y", interval=0)

    pairs = {
        "hover": (lambda h: h.hover(9, 10), lambda py: py.moveTo(9, 10, duration=0)),
        "move": (lambda h: h.move(9, 10), lambda py: py.moveTo(9, 10, duration=0)),
        "click": (lambda h: h.click(1, 2), lambda py: py.click(1, 2, button="left")),
        "middle": (lambda h: h.click(1, 2, button="middle"),
                   lambda py: py.click(1, 2, button="middle")),
        "double": (lambda h: h.double_click(1, 2), lambda py: py.doubleClick(1, 2)),
        "right": (lambda h: h.right_click(1, 2), lambda py: py.rightClick(1, 2)),
        "scroll": (lambda h: h.scroll(5, 6, -3), scroll),
        "drag": (lambda h: h.drag(10, 20, 110, 60), drag),
        "hold": (lambda h: h.hold("ctrl+SHIFT", 0.5), hold),
        "chord": (lambda h: h.press("ctrl+SHIFT+Escape"),
                  lambda py: py.hotkey("ctrl", "shift", "escape")),
        "text": (lambda h: h.type_text("One, two?\nx@y"), two_lines),
        "paste": (lambda h: h.type_text("harga \u2014 diskon"), lambda py: py.hotkey("ctrl", "v")),
    }
    for name, (mine, theirs) in pairs.items():
        got, want = ours(mine), library(theirs)
        assert without_idle_moves(got.steps) == without_idle_moves(want.steps), \
            (name, got.steps, want.steps)
        assert got.steps and not got.down, name
    print(f"PASS: {len(pairs)} actions send pyautogui's events, in its order and at its pace")


def test_every_key_name_sends_what_pyautogui_sent():
    names = [name for name in pyautogui.KEY_NAMES if name.strip() and name != "+"]
    for name in names:
        key = hi._key(name)
        got, want = ours(lambda h, n=name: h.press(n)), library(lambda py, k=key: py.press(k))
        assert got.steps == want.steps, (name, got.steps, want.steps)
    for alias, meant in hi._KEY_ALIASES.items():
        assert ours(lambda h, a=alias: h.press(a.upper())).steps == \
            library(lambda py, m=meant: py.press(m)).steps, alias
    printable = "".join(chr(code) for code in range(32, 127))
    assert ours(lambda h: h.type_text(printable)).steps == \
        library(lambda py: py.write(printable, interval=0)).steps
    assert ours(lambda h: h.press("no-such-key")).steps == [("sleep", 0.1)]
    for nothing in ("", " + "):
        assert ours(lambda h, n=nothing: (h.press(n), h.hold(n, 5))).steps == []
    print(f"PASS: {len(names)} key names, every alias and every printable character match too")


ACTIONS = {
    "click": lambda h: h.click(1, 2),
    "double_click": lambda h: h.double_click(1, 2),
    "right_click": lambda h: h.right_click(1, 2),
    "scroll": lambda h: h.scroll(1, 2, 3),
    "drag": lambda h: h.drag(1, 2, 300, 400),
    "press": lambda h: h.press("Enter"),
    "chord": lambda h: h.press("ctrl+shift+a"),
    "hold": lambda h: h.hold("w", 2),
    "held chord": lambda h: h.hold("ctrl+shift+a", 2),
    "typing": lambda h: h.type_text("Ab?\nC"),
    "pasting": lambda h: h.type_text("\u2014"),
}


def test_every_event_carries_the_tag_and_is_counted():
    for name, action in ACTIONS.items():
        desk, counted = Desk(), []
        with patch.object(hi, "time", desk):
            action(HostInput(bind=desk, clipboard=Clipboard(), send=desk.send,
                             sent=counted.append))
        assert desk.tags and set(desk.tags) == {INPUT_TAG}, (name, desk.tags)
        assert sum(counted) == len(desk.tags), name
    print("PASS: every event of every action carries the tag, and the listener is told how many")


class InterruptAt:
    """An interrupt that becomes set at the n-th moment anybody looks at it or waits on it."""

    def __init__(self, moment, desk):
        self.left, self.desk, self.steps_when_set = moment, desk, None

    def is_set(self):
        if self.steps_when_set is None:
            if self.left == 0:
                self.steps_when_set = len(self.desk.steps)
            self.left -= 1
        return self.steps_when_set is not None

    def wait(self, _seconds):
        return self.is_set()


def test_an_interrupt_at_any_point_leaves_nothing_pressed():
    total = 0
    for name, action in ACTIONS.items():
        moment, stopped = 0, 0
        while True:
            desk, clipboard = Desk(), Clipboard()
            interrupt = InterruptAt(moment, desk)
            h = HostInput(bind=desk, clipboard=clipboard, send=desk.send, interrupt=interrupt)
            try:
                action(h)
            except Interrupted:
                stopped += 1
            if interrupt.steps_when_set is None:
                break                                   # it finished before this moment came
            assert not desk.down, (name, moment, desk.down)
            after = [step[0] for step in desk.steps[interrupt.steps_when_set:]]
            assert set(after) <= {"key up", "button up"}, (name, moment, after)
            if moment == 0:
                assert not desk.steps and not clipboard.copied, (name, "began although set")
            moment += 1
        assert stopped, name
        total += moment
    print(f"PASS: {total} interrupt moments: nothing left pressed, and only releases follow")


def test_a_long_wait_ends_at_the_interrupt():
    class Signal:
        waits = []

        def is_set(self):
            return False

        def wait(self, seconds):
            self.waits.append(seconds)

    desk = Desk()
    with patch.object(hi, "time", None):                # a plain sleep would fail here
        HostInput(bind=desk, send=desk.send, interrupt=Signal()).hold("w", 5)
    assert Signal.waits == [0.1, 5.0, 0.1], Signal.waits
    print("PASS: with an interrupt, every wait is a wait on it")


def test_events_windows_refuses_leave_nothing_pressed():
    checked = 0
    for name, action in ACTIONS.items():
        for send in range(ours(action).sends):
            for accepted in range(4):
                desk = Desk(accept=lambda n, count, s=send, a=accepted:
                            min(a, count) if n == s else count)
                refused = []

                def watch(events, inner=desk.send, seen=refused):
                    taken = inner(events)
                    if taken < len(events):
                        seen.append(all(e.ki.dwFlags & KEY_UP if e.type == 1
                                        else e.mi.dwFlags >> 1 in BUTTONS for e in events))
                    return taken

                try:
                    with patch.object(hi, "time", desk):
                        action(HostInput(bind=desk, clipboard=Clipboard(), send=watch))
                except RuntimeError as exc:
                    assert "Windows accepted" in str(exc), exc
                    raised = True
                else:
                    raised = False
                assert raised == bool(refused), (name, send, accepted)
                # Only a release that Windows itself refused can leave that one thing down.
                assert len(desk.down) == (refused == [True]), (name, send, accepted, desk.down)
                checked += 1
    print(f"PASS: {checked} partial sends: what went down is lifted, and the action fails aloud")


def test_an_error_during_a_hold_releases_every_key():
    desk = Desk()

    def boom(_seconds):
        raise KeyboardInterrupt

    with patch.object(hi, "time", SimpleNamespace(sleep=boom)):
        try:
            HostInput(bind=desk, send=desk.send).hold("w", 1.0)
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("the error was swallowed")
    assert not desk.down, desk.down

    class RefusesOneRelease(Desk):
        refused = False

        def send(self, events):
            if not self.refused and [event.ki.dwFlags for event in events] == [KEY_UP]:
                self.refused = True
                raise OSError("refused once")
            return super().send(events)

    desk = RefusesOneRelease()
    with patch.object(hi, "time", desk):
        try:
            HostInput(bind=desk, send=desk.send).press("ctrl+shift+a")
        except OSError:
            pass
        else:
            raise AssertionError("a failed release was hidden")
    assert len(desk.down) == 1, ("one failed release must not stop the others", desk.down)
    print("PASS: an error releases the keys, and one failed release does not stop the others")


def test_clipboard_and_pointer():
    desk, clipboard = Desk(), Clipboard()
    h = HostInput(bind=desk, clipboard=clipboard, send=desk.send)
    assert desk.FAILSAFE is False
    with patch.object(hi, "time", desk):
        h.type_text("harga Rp1.250.000")
        assert not clipboard.copied, "ASCII must not touch the clipboard"
        h.type_text("harga \u2014 diskon")
    assert clipboard.copied == ["harga \u2014 diskon"], clipboard.copied
    assert h.pointer() == (11, 22), h.pointer()
    print("PASS: only non-ASCII uses the clipboard, and pointer reports the library position")


def test_send_input_receives_the_whole_batch():
    calls = []

    def fake(count, batch, size):
        calls.append((count, size, [(e.type, e.ki.wVk, e.ki.dwFlags) for e in batch]))
        return count

    windll = SimpleNamespace(user32=SimpleNamespace(SendInput=fake))
    with patch.object(hi, "ctypes", SimpleNamespace(windll=windll, sizeof=ctypes.sizeof)):
        assert hi._send_input([hi._key_event(0xE8), hi._key_event(0xE8, up=True)]) == 2
    size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert calls == [(2, size, [(1, 0xE8, 0), (1, 0xE8, KEY_UP)])], calls
    print("PASS: SendInput gets one array with the size Windows expects")


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"\nPASS: all {len(tests)} HostInput checks green")
