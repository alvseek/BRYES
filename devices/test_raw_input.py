"""BRYES -- raw input: made-up reports, and the real registration without any input.

Run:  python devices/test_raw_input.py
"""
import ctypes
import io
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from devices import hand_probe, raw_input  # noqa: E402
from devices.raw_input import key_events, mouse_events  # noqa: E402

CAPS, RIGHT_CTRL, LEFT_SHIFT = 0x14, 0xA3, 0xA0


def mouse(buttons=0, dx=0, dy=0, flags=0):
    return raw_input._Mouse(flags=flags, buttons=buttons, dx=dx, dy=dy)


def key(code, flags=0, make=0):
    return raw_input._Keyboard(key=code, flags=flags, make=make)


def test_the_layout_windows_uses():
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        sizes = [ctypes.sizeof(kind) for kind in (raw_input._Header, raw_input._Mouse,
                                                  raw_input._Keyboard, raw_input._DeviceInfo,
                                                  raw_input._Device)]
        assert sizes == [24, 24, 16, 32, 16], sizes
    print("PASS: the structures have Windows' sizes")


def test_mouse():
    for down in (0x0001, 0x0004, 0x0010, 0x0040, 0x0100, 0x0400, 0x0800):
        assert mouse_events(mouse(down), True) == [("press",)], hex(down)
        assert mouse_events(mouse(down), False) == [("unnamed press",)], hex(down)
    for up in (0x0002, 0x0008, 0x0020, 0x0080, 0x0200, 0):
        assert mouse_events(mouse(up), True) == [], "letting go is not a press"
    assert mouse_events(mouse(0, 3, -4), True) == [("move", 3, -4)]
    assert mouse_events(mouse(1, 3, -4), True) == [("press",), ("move", 3, -4)]
    assert mouse_events(mouse(0, 3, -4), False) == [], "a program's movement is the hook's to judge"
    assert mouse_events(mouse(0, 900, 900, flags=1), True) == [], "a place is not a way"
    print("PASS: buttons and wheels are presses, steps are movement, and a program has no device")


def test_keyboard():
    assert key_events(key(0x51), True, None) == [("press",)]
    assert key_events(key(0x51, flags=1), True, None) == [], "a release"
    assert key_events(key(0x51), False, None) == [], "sent by a program"
    assert key_events(key(0xFF), True, None) == [], "no key"
    for code, flags, make, talk in ((CAPS, 0, 0x3A, CAPS), (0x11, 2, 0x1D, RIGHT_CTRL),
                                    (0x10, 0, 0x2A, LEFT_SHIFT)):
        assert key_events(key(code, flags, make), True, talk) == [], hex(talk)
        assert key_events(key(code, flags, make), True, None) == [("press",)], "no talk key is set"
    assert key_events(key(0x11, 0, 0x1D), True, RIGHT_CTRL) == [("press",)], "the left one"
    assert key_events(key(0x10, 0, 0x36), True, LEFT_SHIFT) == [("press",)], "the right one"
    print("PASS: a key of a keyboard is a press, except the talk key, on its own side")


def test_the_real_registration():
    """Registers for this process and takes it back. No input is needed and none is read."""
    raw = raw_input.RawInput(lambda *_: None)
    assert not raw.is_intact()
    raw.open()
    try:
        assert raw.is_intact()
        # Other code in the process takes one kind over: that must not go unnoticed.
        other = raw_input._Device(0x0D, 0x04, 0x0001, None)                 # RIDEV_REMOVE
        assert raw._user32.RegisterRawInputDevices(ctypes.byref(other), 1, ctypes.sizeof(other))
        assert not raw.is_intact()
    finally:
        raw.close()
    assert not raw.is_intact()
    print("PASS: every kind is registered, and one that is lost is noticed")


def test_the_probe():
    class Hooks:
        def start(self, on_key, on_mouse, on_device):
            on_key(0x0100, 0)
            on_key(0x0101, 0)
            on_key(0x0100, hand_probe.input_watch.INPUT_TAG)
            on_mouse(0x0201, 0, 0, 0)
            on_mouse(0x0200, 0, 5, 5)
            for kind, event in (("mouse", ("press",)), ("mouse", ("unnamed press",)),
                                ("mouse", ("move", 1, 1)), ("keyboard", ("press",)),
                                ("touch", ("contact",)), ("pen", ("contact",)), ("touchpad", ("contact",))):
                on_device(kind, *event)

        def stop(self):
            self.stopped = True

    hooks = Hooks()
    with patch("sys.stdout", new_callable=io.StringIO) as out:
        assert hand_probe.main(["--seconds", "2"], hooks, lambda _seconds: None) == 0
    rows = [line.split()[-1] for line in out.getvalue().splitlines() if line.startswith("  ")]
    assert rows == ["1"] * len(hand_probe.ROWS) + ["sent)"], out.getvalue()
    assert hooks.stopped and "1 events that BRYES sent" in out.getvalue()
    print("PASS: the probe counts every kind on every route, and stops listening")


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"\nPASS: all {len(tests)} raw input checks green")
