"""BRYES — WindowsDevice driving tests (model-free: no real mouse, simulated origin).

The body under test is real. The input is a recorder, and the virtual origin is simulated, so
the translation can be proved on a desk whose origin happens to be (0,0) today.

Run:  python devices/test_windows_drive.py
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image  # noqa: E402
from devices import Device, WindowsDevice  # noqa: E402

FLAGS = ("BRYES_ALLOW_HOST", "BRYES_ALLOW_HOST_SHELL")


class FakeInput:
    """Records what the body asked for, in screen coordinates."""

    def __init__(self):
        self.calls = []
        self.pos = (0, 0)

    def hover(self, x, y):
        self.calls.append(("hover", x, y))

    def click(self, x, y, button="left"):
        self.calls.append(("click", x, y, button))

    def double_click(self, x, y):
        self.calls.append(("double_click", x, y))

    def right_click(self, x, y):
        self.calls.append(("right_click", x, y))

    def scroll(self, x, y, clicks):
        self.calls.append(("scroll", x, y, clicks))

    def drag(self, x1, y1, x2, y2):
        self.calls.append(("drag", x1, y1, x2, y2))

    def press(self, chord):
        self.calls.append(("press", chord))

    def hold(self, chord, seconds):
        self.calls.append(("hold", chord, seconds))

    def type_text(self, text):
        self.calls.append(("type_text", text))

    def move(self, x, y):
        self.calls.append(("move", x, y))
        self.pos = (x, y)

    def pointer(self):
        return self.pos


def set_flags(host=False, shell=False):
    """Set or clear both gates, without leaking the previous environment."""
    for name, on in (("BRYES_ALLOW_HOST", host), ("BRYES_ALLOW_HOST_SHELL", shell)):
        if on:
            os.environ[name] = "1"
        else:
            os.environ.pop(name, None)


def suggestion_checks():
    """Text for one field ended in the one before, because Chrome's list took the click."""
    from unittest.mock import patch

    from devices import windows

    def press(closes_after, seen=(), actions=None, escape_closes=True):
        """What was sent, with a list over the point that is gone after so many looks."""
        inp, left = FakeInput(), [closes_after]

        def popup_at(x, y, hwnd):
            assert (x, y, hwnd) == (30, 40, 5)
            if escape_closes and ("press", "escape") in inp.calls:
                return None
            left[0] -= 1
            return 77 if left[0] >= 0 else None

        device = WindowsDevice(hwnd=5, input=inp)
        device.seen_popups = frozenset(seen)
        with patch.object(windows, "popup_at", popup_at), patch.object(windows.time, "sleep"), \
                patch.object(WindowsDevice, "_ensure_foreground"), \
                patch.object(WindowsDevice, "_ensure_pointer_in_frame"), \
                patch.object(WindowsDevice, "_require_inside_target"), \
                patch.object(WindowsDevice, "screen_xy", lambda _self, x, y: (x, y)):
            for action in actions or [{"type": "type", "text": "a"}, {"type": "click", "x": 30, "y": 40}]:
                device.act(action)
        return [call[0] if call[0] != "press" else call[1] for call in inp.calls]

    click, menu = {"type": "click", "x": 30, "y": 40}, {"type": "right_click", "x": 30, "y": 40}
    assert press(0) == ["type_text", "click"]
    assert press(5) == ["type_text", "click"], "it closed by itself"
    assert press(10**6) == ["type_text", "escape", "click"], "it was closed"
    assert press(10**6, seen=[77]) == ["type_text", "click"], "the caller saw it and means it"
    assert press(10**6, actions=[menu, click]) == ["right_click", "click"], "a menu that a click opened"
    try:
        press(10**6, escape_closes=False)
    except RuntimeError as exc:
        assert "look again" in str(exc), exc
    else:
        raise AssertionError("a click went to a list that would not close")
    print("PASS: a list that typing opened never takes a click meant for what it covers")


def expect_raise(fn, name):
    try:
        fn()
    except RuntimeError:
        return
    raise AssertionError(f"{name} did not refuse without its gate")


def main():
    saved = {name: os.environ.get(name) for name in FLAGS}
    try:
        # ---- gates: nothing acts without the switch ------------------------------------
        set_flags()
        d = WindowsDevice(input=FakeInput())
        assert isinstance(d, Device), "WindowsDevice no longer satisfies the Device Protocol"
        expect_raise(lambda: d.act({"type": "click", "x": 1, "y": 2}), "act")
        expect_raise(lambda: d.clear_field(), "clear_field")
        expect_raise(lambda: d.type_into("x"), "type_into")
        expect_raise(lambda: d.shell("Write-Output x"), "shell")
        print("PASS: act / clear_field / type_into / shell all refuse without BRYES_ALLOW_HOST")

        # Capture must keep working with both gates off: the lesson pipeline depends on it.
        png = d.screenshot()
        assert png[:8] == b"\x89PNG\r\n\x1a\n", "screenshot must not be gated"
        w, h = Image.open(io.BytesIO(png)).size
        print(f"PASS: screenshot still works ungated ({w}x{h})")

        # ---- the coordinate translation ------------------------------------------------
        set_flags(host=True)
        fake = FakeInput()
        d = WindowsDevice(input=fake)
        d._frame_rect = lambda: (100, -200, 1100, 600)   # the frame the Eyes read: one monitor
        d.act({"type": "click", "x": 10, "y": 20})
        assert fake.calls[-1] == ("click", 110, -180, "left"), fake.calls[-1]
        d.act({"type": "double_click", "x": 1, "y": 2})
        assert fake.calls[-1] == ("double_click", 101, -198), fake.calls[-1]
        d.act({"type": "right_click", "x": 1, "y": 2})
        assert fake.calls[-1] == ("right_click", 101, -198), fake.calls[-1]
        d.act({"type": "hover", "x": 3, "y": 4})
        assert fake.calls[-1] == ("hover", 103, -196), fake.calls[-1]
        print("PASS: image coordinates are translated by the live origin on every verb")

        d.act({"type": "scroll", "x": 5, "y": 6, "direction": "up"})
        assert fake.calls[-1] == ("scroll", 105, -194, 3), fake.calls[-1]
        d.act({"type": "scroll", "x": 5, "y": 6, "direction": "down"})
        assert fake.calls[-1] == ("scroll", 105, -194, -3), fake.calls[-1]
        d.act({"type": "drag", "x": 7, "y": 8, "x2": 9, "y2": 10})
        assert fake.calls[-1] == ("drag", 107, -192, 109, -190), fake.calls[-1]
        print("PASS: scroll is signed by direction, drag translates both ends")

        # key_hold: no coordinates to translate, and the span is clamped at the verb.
        d.act({"type": "key_hold", "key": "w", "seconds": 2})
        assert fake.calls[-1] == ("hold", "w", 2.0), fake.calls[-1]
        d.act({"type": "key_hold", "key": "w", "seconds": 99})
        assert fake.calls[-1] == ("hold", "w", 5.0), fake.calls[-1]
        d.act({"type": "key_hold", "key": "w"})
        assert fake.calls[-1] == ("hold", "w", 1.0), fake.calls[-1]
        print("PASS: key_hold passes the key through and clamps the span")

        d.act({"type": "type", "text": "hello"})
        assert fake.calls[-1] == ("type_text", "hello"), fake.calls[-1]
        d.act({"type": "key", "key": "ctrl+a"})
        assert fake.calls[-1] == ("press", "ctrl+a"), fake.calls[-1]
        d.clear_field()
        assert fake.calls[-2:] == [("press", "ctrl+a"), ("press", "delete")], fake.calls[-2:]
        print("PASS: type, key and clear_field reach the adapter")

        try:
            d.act({"type": "teleport"})
        except ValueError:
            pass
        else:
            raise AssertionError("an unknown verb was accepted")
        print("PASS: an unknown verb is refused, not ignored")

        # ---- the focus guard ------------------------------------------------------------
        d = WindowsDevice(window="NoSuchWindowAnywhere", input=FakeInput())
        expect_raise(lambda: d.act({"type": "click", "x": 1, "y": 1}), "act on a missing window")
        print("PASS: with a window named but absent, acting refuses instead of clicking blind")

        # ---- the target rect guard ------------------------------------------------------
        fake = FakeInput()
        d = WindowsDevice(hwnd=4242, input=fake)
        d._frame_rect = lambda: (0, 0, 1000, 800)
        d._ensure_foreground = lambda *a, **k: None     # focus is a separate, live property
        d._target_rect = lambda: (100, 100, 400, 300)
        d.act({"type": "click", "x": 150, "y": 150})
        assert fake.calls[-1] == ("click", 150, 150, "left"), fake.calls[-1]
        for point in ((50, 150), (150, 350), (400, 200)):
            expect_raise(lambda p=point: d.act({"type": "click", "x": p[0], "y": p[1]}),
                         f"click outside the target at {point}")
        print("PASS: a click inside the target's rect lands; a click outside it is refused")

        # ---- shell has its own gate -----------------------------------------------------
        set_flags(host=True)                        # host allowed, shell NOT
        d = WindowsDevice(input=FakeInput())
        expect_raise(lambda: d.shell("Write-Output x"), "shell with only the host gate")
        print("PASS: shell refuses while BRYES_ALLOW_HOST_SHELL is unset")

        set_flags(host=True, shell=True)
        out = d.shell("Write-Output bryes-host-shell-ok")
        assert out["ok"] and "bryes-host-shell-ok" in out["stdout"], out
        print("PASS: shell round-trips with both gates set")

        # A window owned by the target counts as the target: that is what keeps a right-click
        # menu alive when the next action would otherwise re-raise the window and dismiss it.
        from devices.windows import foreground_is_target
        owners = {9: 5, 5: 0, 7: 0}
        assert foreground_is_target(5, 5, owners.get)
        assert foreground_is_target(9, 5, owners.get)        # its menu, 9 -> 5
        assert not foreground_is_target(7, 5, owners.get)    # another app's window
        assert not foreground_is_target(0, 5, owners.get)
        print("PASS: a window the target owns counts as the target, another app's does not")

        set_flags(host=True)
        suggestion_checks()
        print("\nPASS: all WindowsDevice driving checks green")
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


if __name__ == "__main__":
    main()
