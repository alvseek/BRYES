"""BRYES — InputWatch: notices when a hand uses the mouse or keyboard (SP-3).

It reports three things and nothing else: a click or key by hand, a clear mouse movement by
hand, and that BRYES's own input was seen. It never reads which key, and it keeps no text and no
position: a movement is a distance travelled, forgotten as soon as the hand rests.

"By hand" means "without BRYES's tag". PowerToys sends remapped keys as program input, so the
program flag Windows sets says nothing about who pressed them.

Windows drops a listener that answers too slowly, and tells nobody. So the sender says how many
events it sent (`expect_own`), and `check_own` asks whether they arrived.
"""
import ctypes
import logging
import math
import threading
import time
from ctypes import wintypes

from .windows import INPUT_TAG

log = logging.getLogger(__name__)

MOVE_LIMIT = 40        # pixels from where the movement began; tuned live
MOVE_SETTLE = 1.0      # seconds: a rest this long ends a movement, and the tail of a movement
#                        already reported counts as the same one for this long
OWN_TIMEOUT = 0.5      # seconds for the last own event to arrive

_WM_MOUSEMOVE = 0x0200
_KEY_DOWNS = {0x0100, 0x0104}                                     # WM_KEYDOWN, WM_SYSKEYDOWN
_MOUSE_PRESSES = {0x0201, 0x0204, 0x0207, 0x020B, 0x020A, 0x020E}  # L, R, M, X down; both wheels


class InputWatch:
    """Classifies input events and calls back. Callbacks run on the listener's thread, in the
    middle of Alvi's click or key, so they must return at once and must not call this class.

    `hooks` is the seam for tests: `start(on_key, on_mouse)` and `stop()`.
    """

    def __init__(self, on_press, on_move, on_lost, limit=MOVE_LIMIT, clock=time.monotonic,
                 hooks=None):
        self._on_press, self._on_move, self._on_lost = on_press, on_move, on_lost
        self._limit = limit
        self._clock = clock
        self._hooks = hooks or _WindowsHooks()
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
        self._hooks.start(self._key, self._mouse)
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
            self._on_lost()
            self._running = False
            self._hooks.stop()
            self._start()
            return False

    # ---- events ------------------------------------------------------------------------
    def _key(self, message, tag):
        if tag == INPUT_TAG:
            self._own_seen()
        elif message in _KEY_DOWNS:                  # a release only ends an earlier press
            self._on_press()

    def _mouse(self, message, tag, dx, dy):
        if message == _WM_MOUSEMOVE:
            if tag != INPUT_TAG:
                self._moved(dx, dy)
        elif tag == INPUT_TAG:
            self._own_seen()
        elif message in _MOUSE_PRESSES:
            self._on_press()

    def _own_seen(self):
        with self._own:
            self._seen += 1
            self._own.notify_all()

    def _forget_movement(self):
        self._dx = self._dy = 0
        self._last_move = self._reported = -math.inf

    def _moved(self, dx, dy):
        now = self._clock()
        if now - self._reported < MOVE_SETTLE:
            return
        if now - self._last_move >= MOVE_SETTLE:
            self._dx = self._dy = 0
        self._last_move = now
        self._dx += dx
        self._dy += dy
        if math.hypot(self._dx, self._dy) >= self._limit:
            self._dx = self._dy = 0
            self._reported = now
            self._on_move()


# ---- Windows ---------------------------------------------------------------------------------
class _KeyEvent(ctypes.Structure):
    """KBDLLHOOKSTRUCT. The first two fields say which key; they are here for the layout only."""

    _fields_ = [("_key", wintypes.DWORD), ("_scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _MouseEvent(ctypes.Structure):
    """MSLLHOOKSTRUCT."""

    _fields_ = [("point", wintypes.POINT), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


_WH_KEYBOARD_LL, _WH_MOUSE_LL, _WM_QUIT = 13, 14, 0x0012


class _WindowsHooks:
    """The two low-level hooks, on a thread of their own that does nothing but serve them."""

    def __init__(self):
        self._thread = self._thread_id = self._error = None

    def start(self, on_key, on_mouse):
        ready = threading.Event()
        self._error = None
        self._thread = threading.Thread(target=self._run, args=(on_key, on_mouse, ready),
                                        name="bryes-input-watch", daemon=True)
        self._thread.start()
        ready.wait()
        if self._error:
            self._thread.join()
            raise RuntimeError(f"the input listener could not start: {self._error}")

    def stop(self):
        ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        self._thread.join()

    def _run(self, on_key, on_mouse, ready):
        installed = []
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

            def handler(report):
                def handle(code, message, pointer):
                    if code == 0:
                        try:
                            report(message, pointer)
                        except Exception:            # Alvi's input must pass whatever happens
                            log.exception("the input listener failed on one event")
                    return user32.CallNextHookEx(None, code, message, pointer)
                return procedure(handle)

            def key(message, pointer):
                on_key(message, ctypes.cast(pointer, ctypes.POINTER(_KeyEvent))[0].extra)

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

            handlers = handler(key), handler(mouse)  # referenced until both are uninstalled
            module = kernel32.GetModuleHandleW(None)
            for kind, handle in zip((_WH_KEYBOARD_LL, _WH_MOUSE_LL), handlers, strict=True):
                hook = user32.SetWindowsHookExW(kind, handle, module, 0)
                if not hook:
                    raise ctypes.WinError(ctypes.get_last_error())
                installed.append(hook)
            message = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)   # makes the message queue
            self._thread_id = kernel32.GetCurrentThreadId()
            ready.set()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                pass
        except Exception as exc:
            self._error = exc
        finally:
            for hook in installed:
                user32.UnhookWindowsHookEx(hook)
            ready.set()
