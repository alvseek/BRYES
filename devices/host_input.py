"""BRYES — HostInput: the one module that sends the real clicks, wheel turns and keys.

Everything above this file speaks **absolute screen coordinates** and semantic key names
(`Enter`, `ctrl+a`), because that is what the Brain already emits and what the Windows body
translates image space into. Below it, `pyautogui` supplies the key names, the pointer position
and the pointer moves; the events themselves go through `SendInput`.

What lives here because the library does not give it:

- **A tag on every event.** The input listener must tell BRYES's input from Alvi's, and
  `pyautogui` sends with an empty tag. Pointer moves are made by position and carry none, but
  they never reach the listener either (measured 2026-12-26).
- **An interrupt.** Typing, chords, holds, drags and waits stop as soon as it is set, and
  whatever is pressed at that moment is released.
- **Fail-safe off.** Measured: with `FAILSAFE` on, a target outside the primary screen is
  treated as a screen corner and raises `FailSafeException` instead of moving, and the restore
  afterwards fails the same way. The body's foreground guard is the safety property that
  matters for this use; this flag only protects a human who yanks the mouse to a corner.
- **A seam.** The class is bound to `pyautogui` and `SendInput` (or to fakes), so `act()` can be
  tested with no real input. A test that clicks the developer's desktop is not a test.
- **Layout-independent typing.** Key codes follow the active keyboard layout, so Indonesian
  text cannot be typed through them; anything non-ASCII goes via the clipboard instead.
"""
import ctypes
import time

import pyautogui
import pyperclip

from .windows import _INPUT, _KEYBDINPUT, _MOUSEINPUT, INPUT_TAG, Interrupted

# The Brain names keys the way a person does. PyAutoGUI already accepts most of these; the
# aliases are the synonyms a model reaches for that the library would reject.
_KEY_ALIASES = {
    "return": "enter",
    "esc": "escape",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "control": "ctrl",
    "win": "winleft",
    "cmd": "winleft",
    "super": "winleft",
}

_MOUSE, _KEYBOARD = 0, 1                       # INPUT.type
_KEY_UP = 0x0002                               # KEYEVENTF_KEYUP
_WHEEL = 0x0800                                # MOUSEEVENTF_WHEEL
_NOTCH = 120                                   # WHEEL_DELTA: one click of a real wheel
_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
_BUTTON_UP = dict(_BUTTONS.values())           # down flag -> up flag
_SHIFT, _CTRL, _ALT = 0x10, 0x11, 0x12

# A drag takes 0.2 s in 5 moves, the pace pyautogui's own dragTo(duration=0.2) has.
_DRAG_MOVES, _DRAG_GAP = 5, 0.05


def _key(name):
    token = str(name).strip().lower()
    return _KEY_ALIASES.get(token, token)


def _keys(chord):
    return [_key(part) for part in str(chord).split("+") if part.strip()]


def _mouse_event(flags, data=0):
    return _INPUT(type=_MOUSE, mi=_MOUSEINPUT(mouseData=data, dwFlags=flags,
                                              dwExtraInfo=INPUT_TAG))


def _key_event(code, up=False):
    return _INPUT(type=_KEYBOARD, ki=_KEYBDINPUT(wVk=code, dwFlags=_KEY_UP if up else 0,
                                                 dwExtraInfo=INPUT_TAG))


def _send_input(events):
    """Send the events as one uninterrupted run. Returns how many Windows accepted."""
    batch = (_INPUT * len(events))(*events)
    return ctypes.windll.user32.SendInput(len(events), batch, ctypes.sizeof(_INPUT))


def _releases(events):
    """The events that release whatever `events` pressed and did not release, latest first."""
    down = {}
    for event in events:
        if event.type == _KEYBOARD:
            code = event.ki.wVk
            if event.ki.dwFlags & _KEY_UP:
                down.pop(code, None)
            else:
                down[code] = _key_event(code, up=True)
        elif event.mi.dwFlags in _BUTTON_UP:
            up = _BUTTON_UP[event.mi.dwFlags]
            down[-up] = _mouse_event(up)       # negative, so a button is never a key code
        else:
            down.pop(-event.mi.dwFlags, None)
    return list(reversed(down.values()))


class HostInput:
    """Real pointer and keyboard events, in absolute screen pixels.

    `interrupt` offers `is_set()` and `wait(seconds)`, as `threading.Event` does; an action that
    meets it raises `Interrupted`. `sent` is told how many events went out, all of a kind the
    input listener can see. `bind`, `clipboard` and `send` exist for tests: pass recorders
    instead of the live modules and nothing moves.
    """

    def __init__(self, bind=None, clipboard=None, send=None, interrupt=None, sent=None):
        self._py = bind or pyautogui
        self._clipboard = clipboard or pyperclip
        self._send = send or _send_input
        self._interrupt = interrupt
        self._sent = sent
        # Measured: with the fail-safe on, a target outside the primary screen is treated as a
        # screen corner and raises instead of moving. Set here, not at import, so importing this
        # module never changes another user of pyautogui in the same process.
        self._py.FAILSAFE = False

    # ---- the interrupt -----------------------------------------------------------------
    def _check(self):
        if self._interrupt is not None and self._interrupt.is_set():
            raise Interrupted("input was interrupted")

    def _sleep(self, seconds):
        """Wait, or return early when interrupted."""
        if seconds <= 0:
            return
        if self._interrupt is None:
            time.sleep(seconds)
        else:
            self._interrupt.wait(seconds)

    def _wait(self, seconds):
        """A wait inside an action: an interrupt ends the action."""
        self._sleep(seconds)
        self._check()

    def _rest(self):
        """pyautogui's pause after an action. The action is done, so an interrupt only ends it."""
        self._sleep(self._py.PAUSE)

    # ---- sending -----------------------------------------------------------------------
    def _emit(self, events):
        """Send the events, or lift what did go down and raise when Windows took only some."""
        if not events:
            return
        accepted = self._send(events)
        if accepted and self._sent:
            self._sent(accepted)
        if accepted != len(events):
            stuck = _releases(events[:accepted])
            if stuck:
                lifted = self._send(stuck)
                if lifted and self._sent:
                    self._sent(lifted)
            raise RuntimeError(f"Windows accepted {accepted} of {len(events)} input events")

    def _key_events(self, key, up=False):
        """One key going down or up, inside the modifiers its character needs.

        The same events in the same order as pyautogui, whose table holds the names. A name it
        does not know gives no event.
        """
        code = self._py.platformModule.keyboardMapping.get(key)
        if code is None:
            return []
        modifiers, code = divmod(code, 0x100)
        around = [vk for needed, vk in (
            (modifiers & 4, _ALT), (modifiers & 2, _CTRL),
            (modifiers & 1 or self._py.isShiftCharacter(key), _SHIFT)) if needed]
        return ([_key_event(vk) for vk in around] + [_key_event(code, up)]
                + [_key_event(vk, up=True) for vk in reversed(around)])

    def _tap(self, key):
        """Down and up in one run, so nothing can come between them."""
        self._check()
        self._emit(self._key_events(key) + self._key_events(key, up=True))

    def _chord(self, keys, seconds=0.0, gap=0.0):
        """Press the keys in order, keep them down, release them in reverse order.

        The release lives in a `finally` because a key left down on the real desktop outlives
        this process, and it covers a partial press: if the SECOND key of a chord raises, the
        first is already down and nothing else will ever lift it. One release that fails must
        not keep the others from being tried.
        """
        pressed = []
        try:
            for key in keys:
                self._check()
                self._emit(self._key_events(key))
                pressed.append(key)            # only a key that actually went down
                self._wait(gap)
            self._wait(seconds)
        finally:
            failed = None
            for key in reversed(pressed):
                try:
                    self._emit(self._key_events(key, up=True))
                except Exception as exc:
                    failed = failed or exc
                self._sleep(gap)
            if failed:
                raise failed

    def _place(self, x, y):
        self._check()
        self._py.moveTo(x, y, duration=0, _pause=False)

    def _click(self, x, y, button, times=1):
        down, up = _BUTTONS[button]
        self._place(x, y)
        self._emit([_mouse_event(down), _mouse_event(up)] * times)
        self._rest()

    # ---- the verbs ---------------------------------------------------------------------
    def hover(self, x, y):
        self._place(x, y)
        self._rest()

    def move(self, x, y):
        """Put the pointer at (x, y) without clicking. Used to bring it back into the target."""
        self.hover(x, y)

    def click(self, x, y, button="left"):
        self._click(x, y, button)

    def double_click(self, x, y):
        self._click(x, y, "left", times=2)

    def right_click(self, x, y):
        self._click(x, y, "right")
        self._rest()                           # pyautogui rests twice after a right click

    def scroll(self, x, y, clicks):
        """`clicks` is in wheel notches: positive for up, negative for down."""
        self.hover(x, y)
        self._check()
        self._emit([_mouse_event(_WHEEL, clicks * _NOTCH)])
        self._rest()

    def drag(self, x1, y1, x2, y2):
        down, up = _BUTTONS["left"]
        self.hover(x1, y1)
        self._check()
        self._emit([_mouse_event(down)])
        try:
            for step in range(_DRAG_MOVES):
                self._wait(_DRAG_GAP)
                part = step / (_DRAG_MOVES - 1)
                self._place(round(x1 + (x2 - x1) * part), round(y1 + (y2 - y1) * part))
        finally:
            self._emit([_mouse_event(up)])
        self._rest()

    def press(self, chord):
        """`Enter` presses once; `ctrl+a` is a hotkey. Unknown tokens press nothing."""
        keys = _keys(chord)
        if not keys:
            return
        if len(keys) == 1:
            self._tap(keys[0])
        else:
            self._chord(keys)
        self._rest()

    def hold(self, chord, seconds):
        """Press a key/chord DOWN, keep it down for `seconds`, then release it.

        A game samples key state every frame, so this is continuous movement where
        `press` is one tap. A single `Enter` holds one key; a chord holds every part.
        """
        keys = _keys(chord)
        if keys:
            self._chord(keys, float(seconds), gap=self._py.PAUSE)

    def type_text(self, text):
        """ASCII through the keyboard, anything else through the clipboard. Newlines are Enter."""
        text = str(text)
        if text.isascii():
            for index, line in enumerate(text.split("\n")):
                if index:
                    self.press("enter")
                if line:
                    for character in line:
                        self._tap(character)
                    self._rest()
        else:
            self._check()
            self._clipboard.copy(text)
            self.press("ctrl+v")

    def pointer(self):
        x, y = self._py.position()
        return (int(x), int(y))
