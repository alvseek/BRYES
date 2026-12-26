"""BRYES — InputWatch tests: injected events, a fake clock, and no real input.

Run:  python devices/test_input_watch.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from devices.input_watch import MOVE_LIMIT, MOVE_SETTLE, InputWatch  # noqa: E402
from devices.windows import INPUT_TAG  # noqa: E402

KEY_DOWN, KEY_UP, ALT_KEY_DOWN = 0x0100, 0x0101, 0x0104
MOVE, LEFT_DOWN, LEFT_UP, WHEEL = 0x0200, 0x0201, 0x0202, 0x020A
OTHER_PROGRAM = 0x110                     # some tag that is not ours, as PowerToys sets one


class FakeHooks:
    def __init__(self, log):
        self.log, self.refuse = log, False

    def start(self, on_key, on_mouse):
        if self.refuse:
            raise RuntimeError("refused")
        self.log.append("installed")
        self.key, self.mouse = on_key, on_mouse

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


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"\nPASS: all {len(tests)} listener checks green")
