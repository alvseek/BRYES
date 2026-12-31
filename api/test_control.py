"""BRYES -- control state tests (no Windows, no waiting: the clock is a number).

Run:  python api/test_control.py
"""
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import control as control_module  # noqa: E402
from api.control import (  # noqa: E402
    CHECKING,
    QUIET_SECONDS,
    RUNNING,
    STOPPED,
    USER,
    Control,
    LookNeeded,
    Paused,
    Refused,
    SharedHands,
    TaskEnded,
    TaskHeld,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


class Clock:
    def __init__(self):
        self.seconds = 0.0

    def __call__(self):
        return self.seconds

    def now(self):
        return START + timedelta(seconds=self.seconds)


def make(state=RUNNING):
    """A control brought to `state` the way the diagram gets there."""
    clock = Clock()
    control = Control(clock=clock, now=clock.now)
    {RUNNING: lambda: None, STOPPED: control.stop, USER: control.hand_pressed,
     CHECKING: control.hand_moved}[state]()
    assert state_of(control) == state
    return control, clock


def state_of(control):
    return control.snapshot()["state"]


def refusal(kind, call, *args):
    try:
        call(*args)
    except kind as exc:
        assert type(exc) is kind, exc
        return exc
    raise AssertionError(f"not refused with {kind.__name__}")


def look(control):
    control.look_finished(control.look_started())


def test_every_event_in_every_state():
    after = {
        #          stop     resume   takeover  hand_pressed  hand_moved
        RUNNING:  (STOPPED, RUNNING, USER,     USER,         CHECKING),
        CHECKING: (STOPPED, RUNNING, USER,     USER,         USER),
        USER:     (STOPPED, RUNNING, USER,     USER,         USER),
        STOPPED:  (STOPPED, RUNNING, STOPPED,  STOPPED,      STOPPED),
    }
    events = ("stop", "resume", "takeover", "hand_pressed", "hand_moved")
    for state, expected in after.items():
        for event, target in zip(events, expected, strict=True):
            control, _ = make(state)
            getattr(control, event)()
            assert state_of(control) == target, (state, event, state_of(control))
    print("PASS: every event leads to the right state from every state")


def test_the_quiet_time():
    control, clock = make(CHECKING)
    clock.seconds = QUIET_SECONDS - 0.001
    assert state_of(control) == CHECKING
    clock.seconds = QUIET_SECONDS
    assert state_of(control) == RUNNING
    refusal(LookNeeded, control.admit)

    # The first caller after the quiet time may be any of them, not only a reader of the state.
    control, clock = make(CHECKING)
    clock.seconds = QUIET_SECONDS
    refusal(LookNeeded, control.admit)
    control, clock = make(CHECKING)
    clock.seconds = QUIET_SECONDS
    control.hand_moved()
    assert state_of(control) == CHECKING, "a movement after the quiet time is a new question"
    clock.seconds += QUIET_SECONDS - 1
    assert state_of(control) == CHECKING, "and it gets the whole quiet time of its own"

    for state in (USER, STOPPED):
        control, clock = make(state)
        clock.seconds = QUIET_SECONDS * 1000
        assert state_of(control) == state, f"{state} must not end by itself"
    print("PASS: enough quiet seconds end a check, and nothing else ends by itself")


def test_input_during_the_quiet_time():
    for event in ("hand_moved", "hand_pressed", "takeover"):
        control, clock = make(CHECKING)
        clock.seconds = QUIET_SECONDS / 2
        getattr(control, event)()
        clock.seconds = QUIET_SECONDS * 10
        assert state_of(control) == USER, event
    print("PASS: input during the quiet time gives Alvi control, and that time no longer counts")


def test_refusals_while_paused():
    for state in (STOPPED, USER, CHECKING):
        control, _ = make(state)
        refused = refusal(Paused, control.admit)
        assert refused.reason == state, refused.reason
        expected = "2026-01-01T00:00:30+00:00" if state == CHECKING else None
        assert refused.quiet_until == expected, refused.quiet_until
        assert control.snapshot().get("quiet_until") == expected
    print("PASS: every paused state refuses input, with its reason")


def test_fresh_look():
    control, clock = make()
    control.admit()                                 # no pause yet: no look asked for
    for pause in ("stop", "hand_pressed", "hand_moved"):
        getattr(control, pause)()
        look(control)                               # looking works, but the screen may change yet
        assert control.snapshot()["look_needed"], pause
        control.resume()
        refusal(LookNeeded, control.admit)
        look(control)
        assert not control.snapshot()["look_needed"]
        control.admit()

    early = control.look_started()
    control.stop()
    control.resume()
    control.look_finished(early)
    refusal(LookNeeded, control.admit)

    during = Control(clock=clock, now=clock.now)
    during.stop()
    started = during.look_started()
    during.resume()
    during.look_finished(started)
    refusal(LookNeeded, during.admit)
    print("PASS: after any pause, only a capture taken wholly after it allows input")


def test_the_interrupt_stays_with_its_action():
    control, _ = make()
    running = control.admit()
    assert not running.is_set() and not running.wait(0)
    control.hand_moved()
    assert running.is_set() and running.wait(60)     # returns at once, or this test hangs
    assert running.reason == CHECKING and running.quiet_until
    control.hand_pressed()
    assert running.reason == USER and running.quiet_until is None
    control.resume()
    look(control)
    assert running.is_set(), "a resume must not revive the interrupted action"
    assert not control.admit().is_set(), "but the next action starts clean"
    print("PASS: an interrupt outlives a resume, and the next action gets a new one")


def test_reservation():
    control, _ = make()
    task = control.reserve("joro", pid=12, session="s")
    held = control.reservation
    assert (held.task_id, held.owner, held.pid, held.session) == (task, "joro", 12, "s")
    assert control.snapshot()["owner"] == "joro"
    control.admit(task)
    assert refusal(TaskHeld, control.admit).owner == "joro"
    assert refusal(TaskHeld, control.admit, "other").owner == "joro"
    assert refusal(TaskHeld, control.reserve, "second").owner == "joro"

    assert not control.release("other")
    assert control.reservation is held, "a wrong id must free nobody"
    assert control.release(task) and not control.release(task)
    assert "owner" not in control.snapshot()
    control.admit()                                  # a caller that knows nothing of tasks
    refusal(TaskEnded, control.admit, task)
    control.stop()
    control.resume()
    refusal(LookNeeded, control.admit)
    control.admit(look_first=False)                  # raising a window in order to look at it
    look(control)
    assert control.reserve("second") != task

    control.stop()
    assert control.reservation, "a stop keeps the reservation"
    print("PASS: one task holds the input, others are refused, and it ends by release")


def test_the_first_input_of_a_task():
    control, _ = make()
    control.begin_input()
    assert "input_begun" not in control.snapshot(), "nobody holds the reservation"
    task = control.reserve("joro")
    assert control.snapshot()["input_begun"] is False
    control.begin_input()                            # admitted before the reservation, still running
    control.begin_input("other")
    assert control.snapshot()["input_begun"] is False, "somebody else's input"
    control.begin_input(task)
    assert control.snapshot()["input_begun"] is True
    control.stop()
    assert control.snapshot()["input_begun"] is True
    control.resume()
    assert control.snapshot()["input_begun"] is True, "a pause does not make it new"
    control.release(task)
    assert "input_begun" not in control.snapshot()
    control.reserve("second")
    control.begin_input(task)
    assert control.snapshot()["input_begun"] is False, "the next task begins anew"
    print("PASS: it is known whether the task that holds the input has begun to use it")


class FakeWatch:
    """The input listener's switch, and its three callbacks to call by hand."""

    def __init__(self, on_press, on_move, on_lost):
        self.press, self.move, self.lost = on_press, on_move, on_lost
        self.on, self.error, self.alive, self.listening = False, None, True, True

    def start(self):
        if self.error:
            raise self.error
        self.on = True

    def stop(self):
        self.on = False

    def expect_own(self, _count):
        pass

    def check_own(self):
        if not self.alive:
            self.lost()
            if self.error:
                raise self.error


    def check_listening(self):
        if not self.on:
            raise RuntimeError("the input listener is not running")
        if not self.listening:
            self.lost()
            if self.error:
                raise self.error


class FakeAgent:
    def __init__(self, pid, session):
        if pid == 404:
            raise ValueError("no process 404 is running")
        self.pid, self.session, self.reason, self.closed = pid, session, None, False
        FakeAgent.last = self

    def finished(self):
        return self.reason

    def close(self):
        self.closed = True


def shared():
    clock = Clock()
    hands = SharedHands(Control(clock=clock, now=clock.now), FakeWatch, FakeAgent)
    hands._thread = threading.current_thread()       # no background looks: the test calls tick
    return hands, clock


def test_listening_only_while_needed():
    hands, clock = shared()
    assert not hands.watch.on
    with hands.acting() as signal:
        assert hands.watch.on and not signal.is_set()
    assert not hands.watch.on, "nothing is reserved and nothing runs"
    task = hands.reserve("joro")
    assert hands.watch.on
    with hands.acting(task):
        pass
    assert hands.watch.on, "still reserved"
    assert not hands.release("other") and hands.watch.on
    assert hands.release(task) and not hands.watch.on

    # A caller without a task: Alvi's answer may come as more input, so listening goes on.
    with hands.acting() as signal:
        hands.watch.move()
        assert signal.is_set()
    assert hands.watch.on and hands.tick()
    hands.watch.press()
    assert state_of(hands.control) == USER
    assert not hands.tick() and not hands.watch.on, "Alvi has control: nothing left to notice"
    hands.control.resume()
    look(hands.control)
    with hands.acting():
        hands.watch.move()
    clock.seconds += QUIET_SECONDS
    assert not hands.tick() and not hands.watch.on and state_of(hands.control) == RUNNING

    refusal(LookNeeded, hands.acting().__enter__)
    assert not hands.watch.on, "refused input never starts the listener"
    print("PASS: it listens while a task is reserved, an action runs or Alvi is being asked")


def test_the_end_of_an_agent_frees_the_input():
    hands, _ = shared()
    task = hands.reserve("joro", 12, "s1")
    agent = FakeAgent.last
    assert (agent.pid, agent.session) == (12, "s1")
    assert hands.tick() and hands.control.reservation
    refusal(TaskHeld, hands.reserve, "second", 13)
    assert FakeAgent.last.closed and not agent.closed, "only the refused one is let go"
    agent.reason = "its process ended"
    second = hands.reserve("second", 13)             # no waiting for the next look
    assert second != task and agent.closed
    FakeAgent.last.reason = "its activity claim ended"
    assert not hands.tick() and hands.control.reservation is None and not hands.watch.on

    refusal(ValueError, hands.reserve, "gone", 404)
    assert hands.control.reservation is None
    hands.reserve("no process given")
    assert hands.tick() and hands.control.reservation, "ends only by release"
    print("PASS: a finished agent loses the reservation, and one without a process keeps it")


def test_nobody_has_to_ask():
    freed = threading.Event()
    with patch.object(control_module, "WATCH_SECONDS", 0.01):
        hands = SharedHands(Control(), FakeWatch, FakeAgent)
        hands.reserve("joro", 12)
        hands.watch.stop = freed.set
        assert not freed.wait(0.1), "a live agent keeps it"
        FakeAgent.last.reason = "its process ended"
        assert freed.wait(5) and hands.control.reservation is None
        thread = hands._thread
        if thread:
            thread.join(5)
        assert hands._thread is None, "and the background look ends with it"
    print("PASS: the reservation of an ended agent is freed with no request at all")


def test_a_lost_listener():
    hands, _ = shared()
    hands.watch.alive = False
    with hands.acting() as signal:
        hands.confirm_sent()
        assert signal.is_set() and signal.reason == CHECKING

    hands, _ = shared()
    hands.watch.alive, hands.watch.error = False, RuntimeError("refused by Windows")
    for start in (hands.acting().__enter__, lambda: hands.reserve("joro")):
        assert "refused by Windows" in str(refusal(Refused, start))
        assert hands.control.reservation is None and hands._acting == 0
    hands.watch.error = None
    with patch.object(control_module.log, "exception") as logged, \
            hands.acting() as signal:
        hands.watch.error = RuntimeError("refused by Windows")
        hands.confirm_sent()
        assert signal.is_set(), "paused although it could not be started again"
        assert hands.tick() and logged.called, "it keeps trying"
    hands.watch.error, hands.watch.on = None, False
    assert hands.tick() and hands.watch.on
    print("PASS: a lost listener pauses input, and no input is sent without one")


def test_nothing_is_sent_blind():
    hands, _ = shared()
    with hands.acting() as signal:
        hands.confirm_listening()
        assert not signal.is_set()
        hands.watch.listening = False
        hands.confirm_listening()
        assert signal.is_set() and signal.reason == CHECKING

    for spoil in (lambda watch: setattr(watch, "error", RuntimeError("refused by Windows")),
                  lambda watch: watch.stop()):
        hands, _ = shared()
        with patch.object(control_module.log, "exception") as logged, hands.acting() as signal:
            hands.watch.listening = False
            spoil(hands.watch)
            hands.confirm_listening()
            assert signal.is_set() and signal.reason == CHECKING, "asked once, not taken for a hand"
            assert logged.called
            hands.watch.error = None
    print("PASS: when a hand might not be noticed, input is paused before anything is sent")


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"\nPASS: all {len(tests)} control checks green")
