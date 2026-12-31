"""BRYES -- who may use the mouse and keyboard right now (SP-3).

`Control` holds four states, one reservation and one interrupt signal. Only RUNNING accepts input:

    running            -> checking_with_user  the mouse moved by hand
    running            -> user_took_over      a click or key by hand
    checking_with_user -> user_took_over      Alvi says yes, or any more input by hand
    checking_with_user -> running             Alvi says no, or 30 quiet seconds pass
    any of these       -> stopped             stop
    user_took_over     -> running             Alvi says continue
    stopped            -> running             Alvi says continue

Nothing here calls Windows, and both clocks come from outside, so every rule is tested without
waiting. No timer runs either: the quiet time is settled whenever somebody asks.

`SharedHands` joins it to the input listener and to the agent that holds the reservation, both
given from outside: it listens only while that is needed, and frees what a finished agent held.
"""
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

RUNNING = "running"
STOPPED = "stopped"
USER = "user_took_over"
CHECKING = "checking_with_user"

QUIET_SECONDS = 30.0
WATCH_SECONDS = 1.0          # how often a waiting reservation or quiet time is looked at

log = logging.getLogger(__name__)


class Refused(RuntimeError):
    """Input is not accepted now. Nothing was sent."""


class Paused(Refused):
    """The state is not RUNNING. `reason` is the state; `quiet_until` is set while checking."""

    def __init__(self, reason, quiet_until=None):
        super().__init__(f"input is paused: {reason}")
        self.reason = reason
        self.quiet_until = quiet_until


class TaskHeld(Refused):
    """Another task holds the mouse and keyboard."""

    def __init__(self, owner):
        super().__init__(f"the mouse and keyboard are reserved by {owner}")
        self.owner = owner


class TaskEnded(Refused):
    """The caller named a task that no longer holds the reservation."""

    def __init__(self):
        super().__init__("this task no longer holds the mouse and keyboard")


class LookNeeded(Refused):
    """There was a pause, and no capture has been taken since it ended."""

    def __init__(self):
        super().__init__("take a new capture first: the screen may have changed during the pause")


class Interrupt:
    """The signal one stretch of RUNNING hands to its actions. Once set, it stays set.

    The next stretch gets a new one. Clearing a shared signal instead would let an action that
    was between two checks sleep through a quick stop and resume, and carry on typing.
    """

    def __init__(self):
        self._event = threading.Event()
        self.reason = None
        self.quiet_until = None

    def set(self, reason, quiet_until=None):
        self.reason, self.quiet_until = reason, quiet_until
        self._event.set()

    def is_set(self):
        return self._event.is_set()

    def wait(self, seconds):
        """Sleep up to `seconds`. True as soon as the signal is set."""
        return self._event.wait(seconds)


@dataclass(frozen=True)
class Reservation:
    task_id: str
    owner: str
    pid: int | None = None
    session: str | None = None


class Control:
    """The state, the reservation and the fresh-look rule. Safe to call from any thread."""

    def __init__(self, clock=time.monotonic, now=lambda: datetime.now(UTC)):
        """`clock` measures the quiet time; `now` only dates `quiet_until` for people."""
        self._clock = clock
        self._now = now
        self._lock = threading.Lock()
        self._state = RUNNING
        self._interrupt = Interrupt()
        self._deadline = None
        self._quiet_until = None
        self._look_needed = False
        self._reservation = None
        self._input_begun = False    # by the task that holds the reservation

    # ---- the state, always called with the lock held -------------------------------------
    def _pause(self, state):
        if state == CHECKING:
            self._deadline = self._clock() + QUIET_SECONDS
            self._quiet_until = (self._now() + timedelta(seconds=QUIET_SECONDS)).isoformat()
        else:
            self._deadline = self._quiet_until = None
        self._state = state
        self._look_needed = True
        self._interrupt.set(state, self._quiet_until)

    def _run(self):
        self._state = RUNNING
        self._deadline = self._quiet_until = None
        self._interrupt = Interrupt()

    def _settle(self):
        """Quiet seconds that have passed end the check: the movement was an accident."""
        if self._state == CHECKING and self._clock() >= self._deadline:
            self._run()

    # ---- what happens --------------------------------------------------------------------
    def stop(self):
        with self._lock:
            self._pause(STOPPED)

    def resume(self):
        """Alvi says continue, or answers no to "did you mean to take over?"."""
        with self._lock:
            self._settle()
            if self._state != RUNNING:
                self._run()

    def takeover(self):
        """Alvi answered yes. It also counts just after the minute ran out; a stop outranks it."""
        with self._lock:
            if self._state != STOPPED:
                self._pause(USER)

    def hand_pressed(self):
        """A click or key by hand."""
        self.takeover()

    def hand_moved(self):
        """A clear mouse movement by hand: a question at first, an answer the second time."""
        with self._lock:
            self._settle()
            if self._state == RUNNING:
                self._pause(CHECKING)
            elif self._state == CHECKING:
                self._pause(USER)

    # ---- the reservation -----------------------------------------------------------------
    def reserve(self, owner, pid=None, session=None):
        """Reserve the mouse and keyboard for one whole task and return its id."""
        with self._lock:
            if self._reservation:
                raise TaskHeld(self._reservation.owner)
            self._reservation = Reservation(uuid.uuid4().hex, owner, pid, session)
            self._input_begun = False
            return self._reservation.task_id

    def release(self, task_id):
        """End that reservation. False when it does not hold one, so an old id frees nobody."""
        with self._lock:
            if not self._reservation or self._reservation.task_id != task_id:
                return False
            self._reservation = None
            return True

    @property
    def reservation(self):
        with self._lock:
            return self._reservation

    # ---- acting and looking --------------------------------------------------------------
    def admit(self, task_id=None, look_first=True):
        """The interrupt signal for one request's input, or a `Refused` saying why not.

        `look_first=False` is for input that only serves a capture, such as raising a window.
        """
        with self._lock:
            self._settle()
            held = self._reservation
            if held and held.task_id != task_id:
                raise TaskHeld(held.owner)
            if task_id is not None and not held:
                raise TaskEnded()
            if self._state != RUNNING:
                raise Paused(self._state, self._quiet_until)
            if look_first and self._look_needed:
                raise LookNeeded()
            return self._interrupt

    def begin_input(self, task_id=None):
        """Call right before each action. Only the holder's own input counts as the start of its use."""
        with self._lock:
            if self._reservation and self._reservation.task_id == task_id:
                self._input_begun = True

    def look_started(self):
        """Call before a capture; give the result to `look_finished` once it succeeded."""
        with self._lock:
            self._settle()
            return self._interrupt

    def look_finished(self, look):
        """Counts only when the whole capture was taken in the present stretch of RUNNING."""
        with self._lock:
            if look is self._interrupt and not look.is_set():
                self._look_needed = False

    def snapshot(self):
        """The present state, in the shape of the contract's GET /control."""
        with self._lock:
            self._settle()
            out = {"state": self._state, "look_needed": self._look_needed}
            if self._quiet_until:
                out["quiet_until"] = self._quiet_until
            if self._reservation:
                out["owner"] = self._reservation.owner
                out["input_begun"] = self._input_begun
            return out


class SharedHands:
    """One desktop's hands: the control state, the input listener and the reserving agent.

    `listen(on_press, on_move, on_lost)` makes the listener (`InputWatch`), and
    `alive(pid, session)` the agent's watcher (`AgentAlive`).
    """

    def __init__(self, control, listen, alive):
        self.control = control
        # A lost listener may have missed Alvi's hand, so it asks the same question a movement does.
        self.watch = listen(control.hand_pressed, control.hand_moved, control.hand_moved)
        self._alive = alive
        self._agent = None
        self._acting = 0
        self._thread = None
        self._lock = threading.RLock()

    # ---- the reservation -----------------------------------------------------------------
    def reserve(self, owner, pid=None, session=None):
        """Reserve for one task. With a `pid` it also ends when that agent does.

        Raises a `Refused` when another task holds it or the listener cannot start, and
        ValueError when the process cannot be watched.
        """
        with self._lock:
            self.tick()                              # the holder may have ended just now
            agent = self._alive(pid, session) if pid is not None else None
            try:
                task_id = self.control.reserve(owner, pid, session)
            except TaskHeld:
                if agent:
                    agent.close()
                raise
            self._agent = agent
            try:
                self._listen_as_needed()
            except RuntimeError as exc:
                self.release(task_id)
                raise Refused(str(exc)) from exc
            return task_id

    def release(self, task_id):
        with self._lock:
            if not self.control.release(task_id):
                return False
            if self._agent:
                self._agent.close()
                self._agent = None
            self.tick()
            return True

    def release_any(self):
        """End whatever reservation there is, for a holder that is alive but stuck."""
        with self._lock:
            held = self.control.reservation
            return bool(held) and self.release(held.task_id)

    # ---- acting --------------------------------------------------------------------------
    @contextmanager
    def acting(self, task_id=None, look_first=True):
        """Admit one request's input and listen while it runs. Yields the interrupt signal."""
        signal = self.control.admit(task_id, look_first)
        with self._lock:
            self._acting += 1
        try:
            with self._lock:
                try:
                    self._listen_as_needed()
                except RuntimeError as exc:
                    raise Refused(str(exc)) from exc
            yield signal
        finally:
            with self._lock:
                self._acting -= 1
                self.tick()

    def confirm_listening(self):
        """Before each action: would a hand be noticed now? When not, input is paused, which sets the
        interrupt. So the caller looks at that next, and sends nothing."""
        try:
            self.watch.check_listening()
        except RuntimeError:
            log.exception("the user's hand would not be noticed, so input is paused")
            if self.control.snapshot()["state"] == RUNNING:
                self.control.hand_moved()

    def confirm_sent(self):
        """Check that the listener saw what was just sent. When it did not, input is paused."""
        try:
            self.watch.check_own()
        except RuntimeError:                         # paused already; the next tick tries again
            log.exception("the input listener was lost and could not be started again")

    # ---- listening only while needed -------------------------------------------------------
    def _listen_as_needed(self):
        """Start or stop the listener. True while something must be looked at later."""
        waiting = (self.control.reservation is not None
                   or self.control.snapshot()["state"] == CHECKING)
        if waiting and self._thread is None:
            self._thread = threading.Thread(target=self._keep_looking, daemon=True,
                                            name="bryes-shared-hands")
            self._thread.start()
        if waiting or self._acting:
            self.watch.start()
        else:
            self.watch.stop()
        return waiting

    def tick(self):
        """Free what a finished agent held, and listen or stop. True while it must be repeated."""
        with self._lock:
            held = self.control.reservation
            try:
                ended = held and self._agent and self._agent.finished()
                if ended:
                    log.info("the reservation of %s ended: %s", held.owner, ended)
                    self.release(held.task_id)
                return self._listen_as_needed()
            except (OSError, RuntimeError):
                log.exception("could not check the shared input; trying again")
                return True

    def _keep_looking(self):
        while True:
            time.sleep(WATCH_SECONDS)
            with self._lock:
                if not self.tick():
                    self._thread = None
                    return
