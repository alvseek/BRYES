"""BRYES — InputWatch tests: injected events, a fake clock, and no real input.

Run:  python devices/test_input_watch.py
"""
import ctypes
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from devices import input_watch as iw  # noqa: E402
from devices import raw_input  # noqa: E402
from devices.input_watch import MOVE_LIMIT, MOVE_SETTLE, InputWatch  # noqa: E402
from devices.windows import INPUT_TAG  # noqa: E402

KEY_DOWN, KEY_UP, ALT_KEY_DOWN = 0x0100, 0x0101, 0x0104
MOVE, LEFT_DOWN, LEFT_UP, WHEEL = 0x0200, 0x0201, 0x0202, 0x020A
OTHER_PROGRAM = 0x110                     # some tag that is not ours, as PowerToys sets one


class FakeHooks:
    def __init__(self, log):
        self.log, self.refuse = log, False

    def start(self, on_key, on_mouse, on_device):
        if self.refuse:
            raise RuntimeError("refused")
        self.log.append("installed")
        self.key, self.mouse, self.device = on_key, on_mouse, on_device
        self.renews = lambda: True

    def renew(self, _timeout):
        return self.renews()

    def stop(self):
        self.log.append("removed")


def make():
    log = []
    clock = [0.0]
    hooks = FakeHooks(log)
    watch = InputWatch(lambda: log.append("press"), lambda: log.append("move"),
                       lambda: log.append("lost"), clock=lambda: clock[0], hooks=hooks)
    watch.start()
    log.clear()
    return watch, hooks, clock, log


def test_presses():
    for tag in (0, OTHER_PROGRAM):
        _, hooks, _, log = make()
        for message in (KEY_DOWN, ALT_KEY_DOWN):
            hooks.key(message, tag)
        for message in (LEFT_DOWN, 0x0204, 0x0207, 0x020B, WHEEL, 0x020E):
            hooks.mouse(message, tag, 0, 0)
        assert log == ["press"] * 8, log
        hooks.key(KEY_UP, tag)
        hooks.mouse(LEFT_UP, tag, 0, 0)
        assert len(log) == 8, "letting go of something pressed earlier is not a new press"
    print("PASS: every untagged press counts as the hand's, remapped keys included")


def test_own_input():
    watch, hooks, _, log = make()
    watch.expect_own(5)
    hooks.key(KEY_DOWN, INPUT_TAG)
    hooks.key(KEY_UP, INPUT_TAG)
    hooks.mouse(LEFT_DOWN, INPUT_TAG, 0, 0)
    hooks.mouse(LEFT_UP, INPUT_TAG, 0, 0)
    hooks.mouse(MOVE, INPUT_TAG, 900, 900)          # never counted: moves are not announced
    assert not watch.check_own(timeout=0), "one event is still missing"

    watch, hooks, _, log = make()
    watch.expect_own(2)
    hooks.key(KEY_DOWN, INPUT_TAG)
    hooks.mouse(WHEEL, INPUT_TAG, 0, 0)
    assert watch.check_own(timeout=0) and log == [], log
    assert watch.check_own(timeout=0), "nothing sent since: nothing to miss"
    print("PASS: own input is recognised, counted and never reported as the hand's")


def test_movement_limit():
    _, hooks, clock, log = make()
    hooks.mouse(MOVE, 0, MOVE_LIMIT - 1, 0)
    assert log == []
    hooks.mouse(MOVE, 0, 1, 0)
    assert log == ["move"]

    _, hooks, clock, log = make()
    for step in range(200):
        hooks.mouse(MOVE, 0, 5 if step % 2 else -5, 0)
    assert log == [], "trembling in place is not a movement"

    _, hooks, clock, log = make()
    for _ in range(20):
        hooks.mouse(MOVE, 0, MOVE_LIMIT // 2, 0)
        clock[0] += MOVE_SETTLE
    assert log == [], "small knocks far apart do not add up"
    print("PASS: only a clear movement counts")


def test_one_shove_is_one_movement():
    _, hooks, clock, log = make()
    while clock[0] < MOVE_SETTLE * 0.9:
        hooks.mouse(MOVE, 0, 30, 0)
        clock[0] += 0.01
    assert log == ["move"], log
    clock[0] += 30
    hooks.mouse(MOVE, 0, MOVE_LIMIT, 0)
    assert log == ["move", "move"], "a second movement is more input"

    _, hooks, clock, log = make()
    while clock[0] < MOVE_SETTLE * 1.5:
        hooks.mouse(MOVE, 0, 30, 0)
        clock[0] += 0.01
    assert log == ["move", "move"], "a hand that keeps moving is using the mouse"
    print("PASS: a knock is reported once, and a hand that keeps moving again")


def test_a_listener_that_died():
    watch, hooks, _, log = make()
    watch.expect_own(2)
    hooks.key(KEY_DOWN, INPUT_TAG)                  # then Windows dropped it
    assert not watch.check_own(timeout=0)
    assert log == ["lost", "removed", "installed"], log
    log.clear()
    assert watch.check_own(timeout=0), "the new listener starts with nothing expected"
    hooks.key(KEY_DOWN, 0)
    assert log == ["press"], log

    log.clear()
    hooks.refuse = True
    watch.expect_own(1)
    try:
        watch.check_own(timeout=0)
    except RuntimeError:
        pass
    else:
        raise AssertionError("a listener that cannot be installed must be loud")
    assert log == ["lost", "removed"], ("input is paused before anything can fail", log)
    hooks.refuse = False
    watch.start()
    assert log[-1] == "installed", "the next start tries again"
    print("PASS: a dead listener pauses input first and is then installed again")


def test_every_device_is_a_hand():
    """2026-12-28: buttons were pressed by hand, and neither hook said a word."""
    for kind, event in (("mouse", "press"), ("keyboard", "press"), ("touch", "contact"),
                        ("pen", "contact")):
        _, hooks, _, log = make()
        hooks.device(kind, event)
        assert log == ["press"], (kind, log)
    print("PASS: a button, a key, a finger and a pen count although no hook saw them")


def test_movement_by_the_device():
    _, hooks, clock, log = make()
    for _ in range(3):
        hooks.device("mouse", "move", iw.RAW_MOVE_LIMIT / 3 - 1, 0)
    assert log == []
    hooks.device("mouse", "move", 3, 0)
    assert log == ["move"], "the mouse hook is dead, and the movement counts"
    hooks.mouse(MOVE, 0, MOVE_LIMIT, 0)
    assert log == ["move"], "the hook's report of the same movement is not a second one"
    clock[0] += MOVE_SETTLE
    hooks.mouse(MOVE, 0, MOVE_LIMIT, 0)
    hooks.device("mouse", "move", iw.RAW_MOVE_LIMIT, 0)
    assert log == ["move", "move"], log

    _, hooks, clock, log = make()
    for _ in range(iw.TOUCHPAD_REPORTS - 1):
        hooks.device("touchpad", "contact")
        clock[0] += 0.008
    assert log == [], "a brush of the palm"
    clock[0] += MOVE_SETTLE
    for _ in range(1000):
        hooks.device("touchpad", "contact")
        clock[0] += 0.008
    assert log == ["move"], "a finger that rests on the pad asks once, and does not take over"
    print("PASS: movement counts by either route, and only once")


def test_before_an_action():
    watch, hooks, _, log = make()
    assert watch.check_listening() and log == []
    hooks.renews = lambda: False
    assert not watch.check_listening()
    assert log == ["lost", "removed", "installed"], ("input is paused first", log)
    assert watch.check_listening(), "the new listener answers"

    hooks.renews = lambda: False
    hooks.refuse = True
    log.clear()
    for _ in range(2):
        try:
            watch.check_listening()
        except RuntimeError:
            pass
        else:
            raise AssertionError("no listener, and still an answer that all is well")
    assert log == ["lost", "removed"], log
    watch, _, _, _ = make()
    watch.stop()
    try:
        watch.check_listening()
    except RuntimeError:
        print("PASS: before an action the listener must answer, or input is paused")
    else:
        raise AssertionError("a listener that is off notices no hand")


def test_a_press_only_the_device_saw():
    """A touchpad's click names no device. When the hook misses it, nobody can say whose it was."""
    watch, hooks, _, log = make()
    hooks.device("mouse", "unnamed press")
    assert log == [], "it may be our own"
    assert not watch.check_listening() and log[0] == "lost", log

    watch, hooks, _, log = make()
    watch.expect_own(2)
    hooks.device("mouse", "unnamed press")
    hooks.mouse(LEFT_DOWN, INPUT_TAG, 0, 0)
    hooks.mouse(LEFT_UP, INPUT_TAG, 0, 0)
    assert watch.check_own(timeout=0) and watch.check_listening() and log == [], log

    watch, hooks, _, log = make()                   # the two routes may answer in either order
    hooks.device("mouse", "unnamed press")
    answers = iter((lambda: True, lambda: hooks.mouse(LEFT_DOWN, INPUT_TAG, 0, 0) or True))
    hooks.renews = lambda: next(answers)()
    assert watch.check_listening() and log == [], log
    print("PASS: a press that the hook missed pauses input, and our own does not")


def test_the_real_listener():
    """Windows' own answer, with no input sent: it starts, renews quickly, and notices a lost route."""
    log = []
    watch = InputWatch(lambda: None, lambda: None, lambda: log.append("lost"))
    watch.start()
    try:
        for _ in range(20):
            assert watch.check_listening()
        # Other code in this process takes the touchscreen over.
        other = raw_input._Device(0x0D, 0x04, 0x0001, None)                 # RIDEV_REMOVE
        user32 = ctypes.WinDLL("user32")
        assert user32.RegisterRawInputDevices(ctypes.byref(other), 1, ctypes.sizeof(other))
        assert not watch.check_listening() and log == ["lost"], log
        assert watch.check_listening(), "and it is listened to again"
    finally:
        watch.stop()
    print("PASS: the real listener answers before each action, and a lost device is noticed")


def test_on_and_off():
    watch, _, _, log = make()
    watch.start()
    assert log == [], "already listening"
    watch.stop()
    watch.stop()
    assert log == ["removed"], log
    watch.expect_own(3)
    assert watch.check_own(timeout=0), "a listener that is off has nothing to answer for"
    watch.start()
    assert watch.check_own(timeout=0), "and starts with a clean count"
    print("PASS: start and stop can be repeated, and counts do not cross them")


# ---- the talk key: made-up events through the real key handler, in a made-up chain of hooks -----
RIGHT_CTRL, LEFT_CTRL, LETTER = 0xA3, 0xA2, 0x51
PROGRAM_INPUT = 0x10                      # LLKHF_INJECTED: a remapped key arrives like this


class Chain:
    """Windows' part: each key goes to the newest hook first, and to the app when none caught it."""

    def __init__(self, *newest_first, talk_key=RIGHT_CTRL):
        self.app, self.asked = [], []
        self.watch, self.hooks, _, self.log = make()
        kinds = {"bridge": lambda after: iw._key_handler(self.hooks.key, talk_key, after),
                 "speech": self._speech}
        self.first = self._app
        for name in reversed(newest_first):
            self.first = kinds[name](self.first)

    def _app(self, _code, message, pointer):
        self.app.append((message, self._event(pointer).key))
        return 0

    def _speech(self, after):
        def handle(code, message, pointer):
            if self._event(pointer).key == RIGHT_CTRL:
                return 1                              # caught: neither older hooks nor the app
            return after(code, message, pointer)
        return handle

    @staticmethod
    def _event(pointer):
        return ctypes.cast(pointer, ctypes.POINTER(iw._KeyEvent))[0]

    def key(self, key, message=KEY_DOWN, tag=0, flags=0):
        event = iw._KeyEvent(key=key, flags=flags, extra=tag)
        return self.first(0, message, ctypes.addressof(event))


BOTH_ORDERS = ("bridge", "speech"), ("speech", "bridge")


def test_the_caught_talk_key_is_no_hand():
    for order in BOTH_ORDERS:
        for tag, flags in ((0, 0), (OTHER_PROGRAM, PROGRAM_INPUT)):    # pressed, or remapped
            chain = Chain(*order)
            for message in [KEY_DOWN] * 20 + [KEY_UP]:                 # held, so it repeats
                assert chain.key(RIGHT_CTRL, message, tag, flags), "the catch must be passed on"
            assert chain.log == [] and chain.app == [], (order, chain.log, chain.app)
    print("PASS: a talk key that was caught counts as nothing, in both orders, remapped or not")


def test_everything_else_still_counts_while_talking():
    for order in BOTH_ORDERS:
        chain = Chain(*order)
        chain.key(RIGHT_CTRL)
        chain.key(LETTER)
        chain.key(LEFT_CTRL, tag=OTHER_PROGRAM, flags=PROGRAM_INPUT)
        chain.hooks.mouse(LEFT_DOWN, 0, 0, 0)
        chain.hooks.mouse(MOVE, 0, MOVE_LIMIT, 0)
        assert chain.log == ["press", "press", "press", "move"], (order, chain.log)
        assert chain.app == [(KEY_DOWN, LETTER), (KEY_DOWN, LEFT_CTRL)], chain.app
    print("PASS: other keys, clicks and movement take over while the talk key is held")


def test_a_talk_key_nobody_caught_is_a_hand():
    chain = Chain("bridge")
    assert not chain.key(RIGHT_CTRL)
    assert chain.log == ["press"] and chain.app == [(KEY_DOWN, RIGHT_CTRL)], chain.log
    chain.key(RIGHT_CTRL, KEY_UP)
    assert chain.log == ["press"], chain.log
    print("PASS: a talk key that reaches the app is held Ctrl for it too, so it takes over")


def test_without_a_talk_key_nothing_is_different():
    chain = Chain("bridge", "speech", talk_key=None)
    chain.key(RIGHT_CTRL)
    assert chain.log == ["press"], chain.log
    print("PASS: with no talk key set, every key counts")


def test_typing_while_the_talk_key_is_held():
    for order in BOTH_ORDERS:
        chain = Chain(*order)
        chain.watch.expect_own(2)
        chain.key(RIGHT_CTRL)
        chain.key(LETTER, tag=INPUT_TAG, flags=PROGRAM_INPUT)
        chain.key(RIGHT_CTRL)
        chain.key(LETTER, KEY_UP, tag=INPUT_TAG, flags=PROGRAM_INPUT)
        assert chain.watch.check_own(timeout=0) and chain.log == [], (order, chain.log)
        assert chain.app == [(KEY_DOWN, LETTER), (KEY_UP, LETTER)], "the app sees no Ctrl"
    chain = Chain("bridge")
    chain.watch.expect_own(1)
    chain.key(RIGHT_CTRL, tag=INPUT_TAG, flags=PROGRAM_INPUT)
    assert chain.watch.check_own(timeout=0) and chain.log == [], "BRYES's own right Ctrl is its own"
    print("PASS: BRYES's typing is recognised and reaches the app as it was sent")


def test_a_failure_never_stops_a_key():
    def fail(*_):
        raise OSError("x")

    for talk_key, returned in ((None, 0), (LETTER, 0), (LETTER, 1)):
        event = iw._KeyEvent(key=LETTER)
        with patch.object(iw.log, "exception") as logged:
            handle = iw._key_handler(fail, talk_key, lambda *_, r=returned: r)
            assert handle(0, KEY_DOWN, ctypes.addressof(event)) == returned
        assert logged.call_count == (0 if returned else 1)
        assert all(str(LETTER) not in str(call) for call in logged.call_args_list), "no key is logged"
    seen = []
    assert iw._key_handler(fail, LETTER, lambda *a: seen.append(a) or 7)(-1, 5, 0) == 7
    assert seen == [(-1, 5, 0)], "a negative code is only passed on"
    print("PASS: every key is passed on, whatever happens in the listener")


def test_talk_key_names():
    assert iw.talk_key_code(None) is None and iw.talk_key_code("  ") is None
    for name, code in (("ctrlright", 0xA3), (" CtrlRight ", 0xA3), ("altleft", 0xA4),
                       ("capslock", 0x14), ("f1", 0x70), ("f24", 0x87)):
        assert iw.talk_key_code(name) == code, name
    for wrong in ("ctrl", "right ctrl", "163", "a", "enter", "f25", "ctrlright+f1"):
        try:
            iw.talk_key_code(wrong)
        except ValueError as exc:
            assert wrong in str(exc) and "ctrlright" in str(exc), exc
        else:
            raise AssertionError(f"accepted {wrong!r}")
    watch = InputWatch(None, None, None, talk_key=RIGHT_CTRL)
    assert watch._hooks._talk_key == RIGHT_CTRL
    print("PASS: a talk key has one clear name, and anything else is refused with the choices")


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"\nPASS: all {len(tests)} listener checks green")
