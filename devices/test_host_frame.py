"""BRYES - the host frame, the window rule and the focus guard, model-free.

    python devices/test_host_frame.py

Geometry is injected, so this runs on any desk and on CI: `monitor_rect` and `find_window` are
replaced with fixed answers, and ImageGrab is replaced with a recorder. What is asserted is the
behaviour a wrong frame would break: the frame is the target's monitor, the coordinate origin is
that monitor's corner, and a host run cannot start without a target. The focus guard runs
against a fake Windows API, so no input is sent and no window moves.
"""
import ctypes
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from devices import windows as win  # noqa: E402

MONITOR = (785, -1080, 2705, 0)          # a 1920x1080 display, not at the origin
WINDOW = (777, -1088, 2713, -40)         # the maximised window: 8 px of overshoot each side


class FakeGrab:
    """Records the bbox ImageGrab was asked for and returns a blank image of that size."""

    def __init__(self):
        self.calls = []

    def grab(self, bbox=None, all_screens=False):
        self.calls.append((bbox, all_screens))
        left, top, right, bottom = bbox
        return Image.new("RGB", (right - left, bottom - top), (20, 20, 20))


def with_injected(monitor=MONITOR, window=WINDOW):
    """Point the module at a fixed desk: one monitor, one matching window."""
    win.monitor_rect = lambda hwnd: monitor if hwnd else None
    win.find_window = lambda title: (4242, title, window) if title else None


def test_frame_is_the_monitor_and_the_origin_follows_it():
    with_injected()
    fake = FakeGrab()
    saved_grab = win.ImageGrab
    win.ImageGrab = fake
    try:
        device = win.WindowsDevice(window="Unreal Editor")
        assert device._frame_rect() == MONITOR, device._frame_rect()
        png = device.screenshot()
        assert fake.calls == [(MONITOR, True)], fake.calls
        width, height = Image.open(__import__("io").BytesIO(png)).size
        assert (width, height) == (1920, 1080), (width, height)
        assert (device.caps.width, device.caps.height) == (1920, 1080), "caps is the frame"
        assert device.screen_xy(10, 20) == (785 + 10, -1080 + 20), device.screen_xy(10, 20)
    finally:
        win.ImageGrab = saved_grab
    print("PASS: the frame is the target's monitor, caps matches it, and the origin is its corner")


def test_no_target_keeps_the_whole_desktop():
    with_injected()
    fake = FakeGrab()
    saved_grab = win.ImageGrab
    win.ImageGrab = fake
    try:
        device = win.WindowsDevice()
        rect = device._frame_rect()
        assert fake.calls == [], "nothing has been grabbed yet"
        device.screenshot()
        assert fake.calls == [(rect, True)], fake.calls
        origin = device._origin_xy()
        assert rect[:2] == origin, (rect, origin)
        assert device.screen_xy(1, 2) == (origin[0] + 1, origin[1] + 2)
    finally:
        win.ImageGrab = saved_grab
    print("PASS: with no target the frame is the whole virtual desktop, anchored at its origin")


def test_a_vanished_window_raises_instead_of_changing_shape():
    with_injected()
    win.find_window = lambda title: None            # named, but no longer on screen
    device = win.WindowsDevice(window="Unreal Editor")
    assert device._frame_rect_or_none() is None
    try:
        device.screenshot()
    except RuntimeError as e:
        assert "frame is unknown" in str(e), str(e)
    else:
        raise AssertionError("a vanished target must raise, not silently grab the desktop")
    print("PASS: a vanished target raises rather than silently changing the frame")


def test_host_run_without_a_target_is_refused():
    from agent import loop

    saved = os.environ.get("BRYES_ALLOW_HOST")
    os.environ["BRYES_ALLOW_HOST"] = "1"
    try:
        try:
            loop._make_device("windows")
        except RuntimeError as e:
            assert "target window" in str(e), str(e)
        else:
            raise AssertionError("a windows body was built with no window")
        device = loop._make_device("windows", window="Unreal Editor")
        assert device.caps.name == "windows-desktop", device.caps.name
        # A body you built yourself already carries its target (or does not). Accepting `window`
        # here would drop it, so it must refuse rather than ignore.
        try:
            loop.run("g", device=device, window="Unreal Editor", verbose=False)
        except ValueError as e:
            assert "cannot be applied" in str(e), str(e)
        else:
            raise AssertionError("a built Device plus window was accepted silently")
    finally:
        if saved is None:
            os.environ.pop("BRYES_ALLOW_HOST", None)
        else:
            os.environ["BRYES_ALLOW_HOST"] = saved
    print("PASS: a host run without a window is refused; with one it is built")


TARGET, OTHER = 4242, 999


class FakeUser32:
    """The user32 calls the focus guard makes, on a fake clock. The target is in front `delay`
    seconds after the first SetForegroundWindow; with delay=None it never is."""

    def __init__(self, delay=0.0):
        self.delay, self.clock, self.due = delay, 0.0, None
        self.calls, self.inputs = [], []

    def sleep(self, seconds):
        self.clock += seconds

    def GetForegroundWindow(self):
        return TARGET if self.due is not None and self.clock >= self.due else OTHER

    def GetWindow(self, hwnd, _command):
        return 0

    def GetWindowThreadProcessId(self, _hwnd, _pid):
        return 7

    def AttachThreadInput(self, _mine, _other, _attach):
        self.calls.append("AttachThreadInput")
        return 0                                   # refused, as with Calculator in front

    def BringWindowToTop(self, _hwnd):
        return 1

    def SetFocus(self, _hwnd):
        return 0

    def SendInput(self, count, pointer, size):
        self.calls.append("SendInput")
        sent = pointer._obj
        mouse = sent.mi
        self.inputs.append((count, size, sent.type, mouse.dx, mouse.dy, mouse.mouseData,
                            mouse.dwFlags, mouse.dwExtraInfo))
        return count

    def SetForegroundWindow(self, hwnd):
        self.calls.append("SetForegroundWindow")
        if self.due is None and self.delay is not None:
            self.due = self.clock + self.delay


def with_fake_windows(user32, fn):
    """Run `fn` with the module's Windows API and clock replaced by the fake."""
    kernel32 = SimpleNamespace(GetCurrentThreadId=lambda: 1)
    fake_ctypes = SimpleNamespace(
        windll=SimpleNamespace(user32=user32, kernel32=kernel32),
        byref=ctypes.byref, sizeof=ctypes.sizeof)
    with patch.object(win, "ctypes", fake_ctypes), patch.object(win, "_IS_WINDOWS", True), \
            patch.object(win, "time", SimpleNamespace(sleep=user32.sleep)):
        fn()


def test_raise_sends_a_still_mouse_move_then_asks_for_the_foreground():
    user32 = FakeUser32()
    with_fake_windows(user32, win.WindowsDevice(hwnd=TARGET)._ensure_foreground)
    assert user32.calls == ["SendInput", "SetForegroundWindow"], user32.calls
    # one INPUT_MOUSE event, MOUSEEVENTF_MOVE only, zero distance, no button or wheel, tagged
    size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert user32.inputs == [(1, size, 0, 0, 0, 0, 0x0001, win.INPUT_TAG)], user32.inputs
    print("PASS: a raise is a zero-distance mouse move followed by SetForegroundWindow")


def test_a_late_change_after_the_last_attempt_is_seen():
    user32 = FakeUser32(delay=0.1)          # measured: every change landed within 150 ms
    device = win.WindowsDevice(hwnd=TARGET)
    with_fake_windows(user32, lambda: device._ensure_foreground(attempts=1))
    assert user32.calls.count("SetForegroundWindow") >= 1
    print("PASS: a foreground change that lands late after the last attempt counts")


def test_a_window_that_cannot_be_raised_is_refused_and_nothing_is_typed():
    user32 = FakeUser32(delay=None)
    pressed = []
    device = win.WindowsDevice(hwnd=TARGET, input=SimpleNamespace(press=pressed.append))
    device._require_host = lambda: None            # the gate has its own tests

    def refused():
        try:
            device.clear_field()
        except RuntimeError as e:
            assert "could not bring the target window" in str(e), str(e)
        else:
            raise AssertionError("input was allowed with another window in front")

    with_fake_windows(user32, refused)
    assert user32.calls == ["SendInput", "SetForegroundWindow"] * 3, user32.calls
    assert pressed == [], pressed
    print("PASS: a window that cannot be raised is refused and no key reaches another one")


def test_an_interrupt_ends_the_raise():
    for looks_before, raises in ((0, 0), (1, 1), (20, 2)):
        user32 = FakeUser32(delay=None)
        pressed = []
        device = win.WindowsDevice(hwnd=TARGET, input=SimpleNamespace(press=pressed.append))
        device._require_host = lambda: None
        looks = iter([False] * looks_before)
        device.interrupt = SimpleNamespace(is_set=lambda left=looks: next(left, True))

        def interrupted(device=device):
            try:
                device.clear_field()
            except win.Interrupted:
                return
            raise AssertionError("the raise went on after the interrupt")

        with_fake_windows(user32, interrupted)
        assert user32.calls == ["SendInput", "SetForegroundWindow"] * raises, user32.calls
        assert pressed == [], pressed
    print("PASS: an interrupt before or during a raise ends it, and focus is not taken again")


def test_the_input_layer_gets_the_interrupt():
    from devices import host_input

    device = win.WindowsDevice(hwnd=TARGET)
    device.interrupt, device.sent = object(), print
    with patch.object(host_input, "HostInput", lambda **kwargs: kwargs):
        assert device._get_input() == {"interrupt": device.interrupt, "sent": print}
    print("PASS: the input layer is made with the caller's interrupt and counter")


if __name__ == "__main__":
    test_an_interrupt_ends_the_raise()
    test_the_input_layer_gets_the_interrupt()
    test_raise_sends_a_still_mouse_move_then_asks_for_the_foreground()
    test_a_late_change_after_the_last_attempt_is_seen()
    test_a_window_that_cannot_be_raised_is_refused_and_nothing_is_typed()
    test_frame_is_the_monitor_and_the_origin_follows_it()
    test_no_target_keeps_the_whole_desktop()
    test_a_vanished_window_raises_instead_of_changing_shape()
    test_host_run_without_a_target_is_refused()
    print("PASS: all host frame rules green")
