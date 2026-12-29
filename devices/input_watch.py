"""BRYES — InputWatch: notices when a hand uses the mouse, keyboard, touchpad, touchscreen or pen (SP-3).

It reports three things and nothing else: a click, key or tap by hand, a clear movement by
hand, and that BRYES's own input was seen. It keeps no text and no position: a movement is a distance
travelled, forgotten as soon as the hand rests. It never reads which key, with one exception.

The exception is the talk key, when one is set: the key the user holds to speak to the agent. A speech
program catches it, so no application gets it, and then it is no hand on the keyboard either. Each
key is compared with that one, and nothing about it leaves the comparison. A talk key that nobody
caught does reach the application, as a held Ctrl that would change what BRYES types, so it counts.

"By hand" means "without BRYES's tag". PowerToys sends remapped keys as program input, so the
program flag Windows sets says nothing about who pressed them.

**Two routes, because one was not enough.** On 2026-12-28 a person pressed buttons in the target window
and the hooks reported nothing.

- **The low-level hooks** see mouse and keyboard, and what other programs send. But Windows drops a hook
  that answers too slowly, and tells nobody, and another program's hook can keep an event from this one.
- **Raw input** (raw_input.py) hears the devices themselves: mouse, keyboard, touchscreen, pen and touchpad.
  Windows does not drop it, and nothing a program sends looks like a device there.

A hand counts by whichever route it is noticed. Before each action `check_listening` renews both hooks, so
they are alive and first in line, lets the waiting raw input through, and makes sure that every kind is still
registered. It sends nothing for that. After each action `check_own` asks whether the events that were sent
(`expect_own`) arrived. If either cannot be confirmed, input is paused before the listener is started again.
"""
import ctypes
import logging
import math
import threading
import time
from ctypes import wintypes

from .raw_input import WM_INPUT, RawInput
from .windows import INPUT_TAG

log = logging.getLogger(__name__)

MOVE_LIMIT = 40        # pixels from where the movement began; tuned live
MOVE_SETTLE = 1.0      # seconds: a rest this long ends a movement, and the tail of a movement
#                        already reported counts as the same one for this long
OWN_TIMEOUT = 0.5      # seconds for the last own event to arrive
RENEW_TIMEOUT = 0.25   # seconds for the listener to answer; it takes about a millisecond
# A mouse reports its own steps, not pixels, and a fast one takes several for a pixel.
RAW_MOVE_LIMIT = 3 * MOVE_LIMIT
# A touchpad reports about 130 times a second while a finger is on it. So this is a fifth of a second:
# a stroke or a gesture, not a brush of the palm. A tap is a click, which the other routes see.
TOUCHPAD_REPORTS = 25

_WM_MOUSEMOVE = 0x0200
_KEY_DOWNS = {0x0100, 0x0104}                                     # WM_KEYDOWN, WM_SYSKEYDOWN
_MOUSE_PRESSES = {0x0201, 0x0204, 0x0207, 0x020B, 0x020A, 0x020E}  # L, R, M, X down; both wheels


_RESTING = (0, 0, -math.inf)

_TALK_KEYS = {"ctrlleft": 0xA2, "ctrlright": 0xA3, "shiftleft": 0xA0, "shiftright": 0xA1,
              "altleft": 0xA4, "altright": 0xA5, "capslock": 0x14,
              **{f"f{number}": 0x6F + number for number in range(1, 25)}}


def talk_key_code(name):
    """Windows' code for a talk key, named as in an action; None when `name` is empty.

    Only keys one can hold without typing. A plain `ctrl` is refused, because Windows always tells
    the listener which of the two it was, so it would never match.
    """
    key = (name or "").strip().lower()
    if not key:
        return None
    if key not in _TALK_KEYS:
        raise ValueError(f"{name!r} is no talk key; use ctrlleft, ctrlright, shiftleft, shiftright, "
                         "altleft, altright, capslock or f1 to f24")
    return _TALK_KEYS[key]


class InputWatch:
    """Classifies input events and calls back. Callbacks run on the listener's thread, in the
    middle of Alvi's click or key, so they must return at once and must not call this class.

    `talk_key` is a code from `talk_key_code`. `hooks` is the seam for tests:
    `start(on_key, on_mouse, on_device)`, `renew(timeout)` and `stop()`.
    """

    def __init__(self, on_press, on_move, on_lost, limit=MOVE_LIMIT, clock=time.monotonic,
                 hooks=None, talk_key=None):
        self._on_press, self._on_move, self._on_lost = on_press, on_move, on_lost
        self._limit = limit
        self._clock = clock
        self._hooks = hooks or _WindowsHooks(talk_key)
        self._running = False
        self._switch = threading.Lock()              # start, stop and check, one at a time
        self._own = threading.Condition()            # guards the two counts
        self._expected = self._seen = 0
        self._forget_movement()

    # ---- on and off --------------------------------------------------------------------
    def start(self):
        """Listen. Does nothing when already listening; raises RuntimeError when Windows refuses."""
        with self._switch:
            if not self._running:
                self._start()

    def stop(self):
        with self._switch:
            if self._running:
                self._running = False
                self._hooks.stop()

    def _start(self):
        with self._own:
            self._expected = self._seen = 0
        self._forget_movement()
        self._hook_presses = self._unnamed_presses = 0
        self._hooks.start(self._key, self._mouse, self._device)
        self._running = True

    # ---- is it still alive? ------------------------------------------------------------
    def expect_own(self, count):
        """The sender sent this many tagged events."""
        with self._own:
            self._expected += count

    def check_own(self, timeout=OWN_TIMEOUT):
        """True when every expected event arrived, or when not listening.

        Otherwise Alvi's input may have been missed as well: `on_lost` is called, so input is
        paused first, and then the listener is installed again.
        """
        with self._switch:
            if not self._running:
                return True
            with self._own:
                alive = self._own.wait_for(lambda: self._seen >= self._expected, timeout)
                if alive:
                    self._expected = self._seen = 0
                    return True
            self._lost()
            return False

    def check_listening(self, timeout=RENEW_TIMEOUT):
        """True when a hand would be noticed now, by every kind of device. Call before each action.

        Otherwise input is paused, as in `check_own`. A listener that is off cannot notice a hand, so
        that is an error here: nothing may be sent then.
        """
        with self._switch:
            if not self._running:
                raise RuntimeError("the input listener is not running")
            if self._hooks.renew(timeout) and (
                    self._every_press_was_seen() or
                    # The hook's report of the very last press may still be on its way.
                    self._hooks.renew(timeout) and self._every_press_was_seen()):
                self._hook_presses = self._unnamed_presses = 0
                return True
            self._lost()
            return False

    def _every_press_was_seen(self):
        """Raw input has presses that name no device: a touchpad's, and those of programs. The hook tells
        whose they are. So one that the hook missed may have been a hand."""
        return self._unnamed_presses <= self._hook_presses

    def _lost(self):
        self._on_lost()
        self._running = False
        self._hooks.stop()
        self._start()

    # ---- events ------------------------------------------------------------------------
    def _key(self, message, tag):
        if tag == INPUT_TAG:
            self._own_seen()
        elif message in _KEY_DOWNS:                  # a release only ends an earlier press
            self._on_press()

    def _mouse(self, message, tag, dx, dy):
        if message in _MOUSE_PRESSES:
            self._hook_presses += 1
        if message == _WM_MOUSEMOVE:
            if tag != INPUT_TAG:
                self._moved(dx, dy)
        elif tag == INPUT_TAG:
            self._own_seen()
        elif message in _MOUSE_PRESSES:
            self._on_press()

    def _device(self, kind, event, dx=0, dy=0):
        """One report of raw input. It never comes from something that BRYES sent."""
        if event == "unnamed press":
            self._unnamed_presses += 1
        elif event == "move":
            self._raw = self._further(self._raw, dx, dy, RAW_MOVE_LIMIT)
        elif kind == "touchpad":
            self._touched_pad()
        else:                                        # a button, a wheel, a key, a finger or a pen
            self._on_press()

    def _touched_pad(self):
        """A finger that stays on the pad is one movement, however long it rests there."""
        now = self._clock()
        if now - self._last_touch >= MOVE_SETTLE:
            self._touches = 0
        self._last_touch = now
        self._touches += 1
        if self._touches == TOUCHPAD_REPORTS:
            self._report_movement(now)

    def _own_seen(self):
        with self._own:
            self._seen += 1
            self._own.notify_all()

    def _forget_movement(self):
        # For each route the way since the hand last rested, and when it last moved.
        self._pixels = self._raw = _RESTING
        self._touches, self._last_touch = 0, -math.inf
        self._reported = -math.inf

    def _moved(self, dx, dy):
        self._pixels = self._further(self._pixels, dx, dy, self._limit)

    def _further(self, way, dx, dy, limit):
        """The way after one more step. Reaching the limit reports a movement and begins anew. The routes
        see the same movement, so what one reported is not reported again by the other."""
        now = self._clock()
        if now - self._reported < MOVE_SETTLE:
            return _RESTING
        x, y, last = way
        if now - last >= MOVE_SETTLE:
            x = y = 0
        x, y = x + dx, y + dy
        if math.hypot(x, y) < limit:
            return x, y, now
        self._report_movement(now)
        return _RESTING

    def _report_movement(self, now):
        if now - self._reported >= MOVE_SETTLE:
            self._pixels = self._raw = _RESTING
            self._reported = now
            self._on_move()


# ---- Windows ---------------------------------------------------------------------------------
class _KeyEvent(ctypes.Structure):
    """KBDLLHOOKSTRUCT. `key` is only ever compared with the talk key."""

    _fields_ = [("key", wintypes.DWORD), ("_scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _MouseEvent(ctypes.Structure):
    """MSLLHOOKSTRUCT."""

    _fields_ = [("point", wintypes.POINT), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


def _tell(report, *event):
    try:
        report(*event)
    except Exception:                                # Alvi's input must pass whatever happens
        log.exception("the input listener failed on one event")


def _key_handler(on_key, talk_key, pass_on):
    """The keyboard hook. `pass_on` asks the older hooks; not 0 means that one caught the key.

    Windows asks the newest hook first. If the speech program is newer, its catch ends there and
    this one never sees the key. If it is older, its answer says so, and must be returned.
    """
    def handle(code, message, pointer):
        if code != 0:
            return pass_on(code, message, pointer)
        event = ctypes.cast(pointer, ctypes.POINTER(_KeyEvent))[0]
        tag = event.extra
        if talk_key is None or event.key != talk_key or tag == INPUT_TAG:
            _tell(on_key, message, tag)
            return pass_on(code, message, pointer)
        caught = pass_on(code, message, pointer)
        if not caught:
            _tell(on_key, message, tag)
        return caught

    return handle


_WH_KEYBOARD_LL, _WH_MOUSE_LL, _WM_QUIT, _WM_RENEW = 13, 14, 0x0012, 0x8001
_PM_REMOVE = 1


class _WindowsHooks:
    """The two low-level hooks and raw input, on a thread that does nothing but serve them."""

    def __init__(self, talk_key=None):
        self._talk_key = talk_key
        self._thread = self._thread_id = self._error = None
        self._renewed, self._renewed_well = threading.Event(), False

    def start(self, on_key, on_mouse, on_device):
        ready = threading.Event()
        self._error = None
        self._thread = threading.Thread(target=self._run, args=(on_key, on_mouse, on_device, ready),
                                        name="bryes-input-watch", daemon=True)
        self._thread.start()
        ready.wait()
        if self._error:
            self._thread.join()
            raise RuntimeError(f"the input listener could not start: {self._error}")

    def stop(self):
        ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        self._thread.join()

    def renew(self, timeout):
        """Install both hooks anew, report the raw input that waits, and check its registration. True when
        all that was done in time, so the thread is awake and every route works."""
        self._renewed.clear()
        asked = ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, _WM_RENEW, 0, 0)
        return bool(asked) and self._renewed.wait(timeout) and self._renewed_well

    def _run(self, on_key, on_mouse, on_device, ready):
        installed, raw = [], None
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)   # private: own prototypes
            kernel32 = ctypes.WinDLL("kernel32")
            procedure = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM,
                                           wintypes.LPARAM)
            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, procedure, wintypes.HINSTANCE,
                                                 wintypes.DWORD]
            user32.SetWindowsHookExW.restype = wintypes.HHOOK
            user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM,
                                              wintypes.LPARAM]
            user32.CallNextHookEx.restype = ctypes.c_ssize_t
            user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE

            def pass_on(code, message, pointer):
                return user32.CallNextHookEx(None, code, message, pointer)

            def mouse_handler(code, message, pointer):
                if code == 0:
                    _tell(mouse, message, pointer)
                return pass_on(code, message, pointer)

            def mouse(message, pointer):
                event = ctypes.cast(pointer, ctypes.POINTER(_MouseEvent))[0]
                dx = dy = 0
                if message == _WM_MOUSEMOVE:
                    # The pointer has not moved yet, so this is the hand's own step. Comparing
                    # with the previous event instead would count BRYES's moves as the hand's.
                    at = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(at))
                    dx, dy = event.point.x - at.x, event.point.y - at.y
                on_mouse(message, event.extra, dx, dy)

            handlers = (procedure(_key_handler(on_key, self._talk_key, pass_on)),
                        procedure(mouse_handler))    # referenced until both are uninstalled
            module = kernel32.GetModuleHandleW(None)

            def uninstall():
                while installed:
                    user32.UnhookWindowsHookEx(installed.pop())

            def install():
                for kind, handle in zip((_WH_KEYBOARD_LL, _WH_MOUSE_LL), handlers, strict=True):
                    hook = user32.SetWindowsHookExW(kind, handle, module, 0)
                    if not hook:
                        raise ctypes.WinError(ctypes.get_last_error())
                    installed.append(hook)

            message = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)   # makes the message queue
            self._thread_id = kernel32.GetCurrentThreadId()
            install()
            raw = RawInput(lambda *event: _tell(on_device, *event), self._talk_key)
            raw.open()
            ready.set()

            def take_raw_input():
                raw.handle(message.lParam)
                user32.DispatchMessageW(ctypes.byref(message))      # so that Windows frees it

            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == WM_INPUT:
                    take_raw_input()
                elif message.message == _WM_RENEW:
                    self._renewed_well = False
                    try:
                        uninstall()
                        install()
                        while user32.PeekMessageW(ctypes.byref(message), None, WM_INPUT, WM_INPUT,
                                                  _PM_REMOVE):
                            take_raw_input()
                        self._renewed_well = raw.is_intact()
                    except OSError:
                        log.exception("the input listener could not be renewed")
                    self._renewed.set()
        except Exception as exc:
            self._error = exc
        finally:
            for hook in installed:
                user32.UnhookWindowsHookEx(hook)
            if raw:
                raw.close()
            ready.set()
