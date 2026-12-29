"""BRYES -- RawInput: what the devices themselves report, beside the low-level hooks (SP-3).

Microsoft's page on the low-level mouse hook says that Windows removes a hook that answers late without
telling anybody, and that most applications "should monitor raw input instead". Raw input also covers
what those hooks do not promise: a touchscreen, a pen and a touchpad are devices of their own here. An
application that handles touch itself need not cause any mouse event.

An event names its device. Input made by a program has none, so what BRYES sends never looks like a
hand here. A precision touchpad's clicks have none either (Microsoft, RAWINPUTHEADER), so those are only
counted, and `InputWatch` compares the count with what the hook saw.

Of touch, pen and touchpad only the device is read, never the report, so no position is known. A
key is compared with the talk key and forgotten.
"""
import ctypes
from ctypes import wintypes

WM_INPUT = 0x00FF
_INPUTSINK = 0x0100                      # RIDEV_INPUTSINK: also while another window is in front
_READ_INPUT, _READ_HEADER, _DEVICE_INFO = 0x10000003, 0x10000005, 0x2000000B
_MOUSE, _KEYBOARD, _HID = 0, 1, 2
_FAILED = 0xFFFFFFFF
_MESSAGE_ONLY = -3                       # HWND_MESSAGE: a window nobody sees

# (usage page, usage): the kinds listened to. The numbers are those of Microsoft's HID table.
KINDS = {(0x01, 0x02): "mouse", (0x01, 0x06): "keyboard", (0x0D, 0x01): "pen", (0x0D, 0x02): "pen",
         (0x0D, 0x04): "touch", (0x0D, 0x05): "touchpad"}

_BUTTON_DOWNS = 0x0001 | 0x0004 | 0x0010 | 0x0040 | 0x0100     # left, right, middle, X1, X2
_WHEELS = 0x0400 | 0x0800
_ABSOLUTE = 0x0001
_KEY_RELEASED, _KEY_EXTENDED = 0x0001, 0x0002
_NO_KEY = 0xFF                           # part of an escaped sequence, not a key
# Raw input names these keys without their side, which the hooks tell apart.
_LEFT_AND_RIGHT = {0x11: (0xA2, 0xA3), 0x12: (0xA4, 0xA5)}
_SHIFT, _RIGHT_SHIFT_CODE = 0x10, 0x36


class _Device(ctypes.Structure):
    """RAWINPUTDEVICE."""

    _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT), ("flags", wintypes.DWORD),
                ("window", wintypes.HWND)]


class _Header(ctypes.Structure):
    """RAWINPUTHEADER."""

    _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD), ("device", wintypes.HANDLE),
                ("wparam", wintypes.WPARAM)]


class _Mouse(ctypes.Structure):
    """RAWMOUSE."""

    _fields_ = [("flags", wintypes.USHORT), ("_gap", wintypes.USHORT),
                ("buttons", wintypes.USHORT), ("_data", wintypes.USHORT),
                ("_raw", wintypes.ULONG), ("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("extra", wintypes.ULONG)]


class _Keyboard(ctypes.Structure):
    """RAWKEYBOARD."""

    _fields_ = [("make", wintypes.USHORT), ("flags", wintypes.USHORT), ("_reserved", wintypes.USHORT),
                ("key", wintypes.USHORT), ("_message", wintypes.UINT), ("extra", wintypes.ULONG)]


class _Data(ctypes.Union):
    _fields_ = [("mouse", _Mouse), ("keyboard", _Keyboard)]


class _Event(ctypes.Structure):
    """RAWINPUT, for a mouse or a keyboard."""

    _fields_ = [("header", _Header), ("data", _Data)]


class _DeviceInfo(ctypes.Structure):
    """RID_DEVICE_INFO, for a HID device; the others are only told by their type."""

    _fields_ = [("size", wintypes.DWORD), ("type", wintypes.DWORD), ("_ids", wintypes.DWORD * 3),
                ("page", wintypes.USHORT), ("usage", wintypes.USHORT), ("_rest", wintypes.DWORD * 2)]


def mouse_events(mouse, has_device):
    """What one RAWMOUSE says: [("press",)], [("unnamed press",)] and [("move", dx, dy)] in any mix."""
    events = []
    if mouse.buttons & (_BUTTON_DOWNS | _WHEELS):
        events.append(("press",) if has_device else ("unnamed press",))
    # Without a device this may be a program's own movement; the hook tells those apart.
    if has_device and not mouse.flags & _ABSOLUTE and (mouse.dx or mouse.dy):
        events.append(("move", mouse.dx, mouse.dy))
    return events


def key_events(keyboard, has_device, talk_key):
    """What one RAWKEYBOARD says: [("press",)] for a key going down, but not for the talk key.

    Whether a speech program caught the talk key can only be told by the hook, which judges it.
    """
    if not has_device or keyboard.flags & _KEY_RELEASED or keyboard.key == _NO_KEY:
        return []
    key = keyboard.key
    if key in _LEFT_AND_RIGHT:
        key = _LEFT_AND_RIGHT[key][bool(keyboard.flags & _KEY_EXTENDED)]
    elif key == _SHIFT:
        key = 0xA1 if keyboard.make == _RIGHT_SHIFT_CODE else 0xA0
    return [] if talk_key is not None and key == talk_key else [("press",)]


class RawInput:
    """The registration of one thread. `report(kind, event, *details)` is told what a hand did.

    Everything here must be called on that one thread, which also reads its messages.
    """

    def __init__(self, report, talk_key=None):
        self._report, self._talk_key = report, talk_key
        self._window, self._kinds = None, {}
        self._user32 = user32 = ctypes.WinDLL("user32", use_last_error=True)   # own prototypes
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_Device), wintypes.UINT,
                                                   wintypes.UINT]
        user32.GetRegisteredRawInputDevices.argtypes = [
            ctypes.POINTER(_Device), ctypes.POINTER(wintypes.UINT), wintypes.UINT]
        user32.GetRawInputData.argtypes = [wintypes.LPARAM, wintypes.UINT, wintypes.LPVOID,
                                           ctypes.POINTER(wintypes.UINT), wintypes.UINT]
        user32.GetRawInputDeviceInfoW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID,
                                                  ctypes.POINTER(wintypes.UINT)]
        for call in (user32.GetRegisteredRawInputDevices, user32.GetRawInputData,
                     user32.GetRawInputDeviceInfoW):
            call.restype = wintypes.UINT

    def open(self):
        """Listen to every kind, attached now or later. Raises OSError when Windows refuses one."""
        self._window = self._user32.CreateWindowExW(0, "Static", None, 0, 0, 0, 0, 0,
                                                    wintypes.HWND(_MESSAGE_ONLY), None, None, None)
        if not self._window:
            raise ctypes.WinError(ctypes.get_last_error())
        wanted = (_Device * len(KINDS))(*(_Device(page, usage, _INPUTSINK, self._window)
                                          for page, usage in KINDS))
        if not self._user32.RegisterRawInputDevices(wanted, len(wanted), ctypes.sizeof(_Device)):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        """Windows ends the registration together with its window."""
        if self._window:
            self._user32.DestroyWindow(self._window)
            self._window = None

    def is_intact(self):
        """True while every kind is still sent to this window. A process has one listener for each kind,
        and any other code in it could have taken one over."""
        room = wintypes.UINT(32)
        found = (_Device * room.value)()
        count = self._user32.GetRegisteredRawInputDevices(found, ctypes.byref(room),
                                                          ctypes.sizeof(_Device))
        if count == _FAILED:
            return False
        ours = {(d.page, d.usage) for d in found[:count] if d.window == self._window}
        return set(KINDS) <= ours

    def handle(self, message_handle):
        """Read one WM_INPUT message and report it."""
        header, size = _Header(), wintypes.UINT(ctypes.sizeof(_Header))
        read = self._user32.GetRawInputData(message_handle, _READ_HEADER, ctypes.byref(header),
                                            ctypes.byref(size), ctypes.sizeof(_Header))
        if read == _FAILED:
            return
        if header.type == _HID:
            kind = self._kind_of(header.device)
            if kind:
                self._report(kind, "contact")
            return
        event, size = _Event(), wintypes.UINT(ctypes.sizeof(_Event))
        read = self._user32.GetRawInputData(message_handle, _READ_INPUT, ctypes.byref(event),
                                            ctypes.byref(size), ctypes.sizeof(_Header))
        if read == _FAILED:
            return
        has_device = bool(header.device)
        if header.type == _MOUSE:
            kind, events = "mouse", mouse_events(event.data.mouse, has_device)
        elif header.type == _KEYBOARD:
            kind, events = "keyboard", key_events(event.data.keyboard, has_device, self._talk_key)
        else:
            return
        for one in events:
            self._report(kind, *one)

    def _kind_of(self, device):
        """The kind of a HID device, by its usage. An unknown one is a pointing device nonetheless."""
        if device not in self._kinds:
            info = _DeviceInfo(size=ctypes.sizeof(_DeviceInfo))
            size = wintypes.UINT(ctypes.sizeof(_DeviceInfo))
            read = self._user32.GetRawInputDeviceInfoW(device, _DEVICE_INFO, ctypes.byref(info),
                                                       ctypes.byref(size))
            # Only registered kinds arrive here. One that cannot be named counts as a touch.
            self._kinds[device] = ("touch" if read in (0, _FAILED)
                                   else KINDS.get((info.page, info.usage), "touch"))
        return self._kinds[device]
