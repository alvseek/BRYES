"""BRYES — read a window's controls and text through Windows UI Automation (SP-3).

No image and no model: the application itself says what it shows. `read_controls` runs this same
file as a short-lived process, for two reasons. An application that hangs also hangs whoever asks
it, and a process can be ended. And importing `uiautomation` changes shared `ctypes` prototypes
(`GetForegroundWindow` among them) that the Bridge depends on.

A password field is listed without its value, and nothing inside it is read.
"""
import argparse
import ctypes
import importlib.util
import json
import subprocess
import sys
import time
from ctypes import wintypes

MAX_CONTROLS = 500
MAX_SECONDS = 5.0
_GRACE = 5.0            # seconds for the process to start, and for one slow last answer

# Windows itself publishes these for a window whose application publishes nothing.
_FRAME_ROLES = {"Pane", "Window"}

MAX_AWAY = 60           # fields and buttons listed although they are scrolled away
MAX_AWAY_SECONDS = 1.0
_FIELD_ROLES = {"Button", "CheckBox", "ComboBox", "Edit", "RadioButton", "Slider", "Spinner"}
_CHECKED_ROLES = {"CheckBox", "RadioButton"}
_LEAST_SEEN = 6         # pixels: less than this is no place to click

# Chromium shows a page in a window of this class, also inside apps built on it. It publishes the
# page only after something asked for it, so the first answer lacks it. A process that got that answer
# keeps getting it, and only a new one sees the page (measured 2026-12-28). So the reader is started
# again, for this long.
_BROWSER_CLASS = "Chrome_WidgetWin"
_PAGE_CLASS = "Chrome_RenderWidgetHostHWND"
_PAGE_SECONDS = 3.0
# Chromium takes the page out of its window while others cover it completely (measured 2026-12-28), and
# publishes nothing of it then. Asking again does not help; only bringing the window forward does.
_HIDDEN_SECONDS = 1.0
_DESCENDANTS = 4        # TreeScope_Descendants


class ControlsUnavailable(RuntimeError):
    """The controls could not be read at all. This says nothing about what the window shows."""


def read_controls(hwnd, origin, page=False, limit=MAX_CONTROLS, seconds=MAX_SECONDS, run=subprocess.run):
    """{supported, controls, limit_reached?} for a window, positioned relative to `origin`.

    `origin` is the frame's top-left corner on the screen, so a position is in the pixels of a
    full-size screenshot. `limit_reached` is "count" or "time" when there may be more. A control that
    is cut off has `visible`, the part one can click, and one that cannot be reached `out_of_view`.

    `page` leaves out the browser around a page, such as its tabs and bookmarks. The answer then has
    `part: "page"`; a window without a page is read whole.
    """
    if importlib.util.find_spec("uiautomation") is None:
        raise ControlsUnavailable("reading controls needs the uiautomation package: "
                                  "pip install -r requirements.txt")
    command = [sys.executable, "-P", __file__, str(int(hwnd)), *(str(int(v)) for v in origin),
               str(int(limit)), str(float(seconds)), *(["--page"] if page else [])]
    begun = time.monotonic()
    while True:
        try:
            done = run(command, capture_output=True, timeout=seconds + _GRACE,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise ControlsUnavailable("the window did not answer in time") from exc
        if done.returncode:
            lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
            raise ControlsUnavailable(f"the controls could not be read: {lines[-1] if lines else ''}")
        answer = json.loads(done.stdout)
        found = answer.pop("page_window", None)
        if not answer.pop("page_missing", False):
            return answer
        waited = time.monotonic() - begun
        if page and found == "hidden" and waited >= _HIDDEN_SECONDS:
            raise ControlsUnavailable("the browser has hidden its page, as it does while other windows "
                                      "cover it. Bring it forward, with a picture and `raise`, and "
                                      "read again")
        if waited >= _PAGE_SECONDS:
            if not page:
                return answer
            if found == "shown":
                raise ControlsUnavailable("the browser has not published its page yet. Try again, or "
                                          "take a picture")
            return read_controls(hwnd, origin, False, limit, seconds, run)  # a browser's own dialog
        time.sleep(0.1)


def collect(window, value_of, origin, limit, seconds, clock=time.monotonic, bounds=None, page=False,
            checked=lambda _control: None):
    """Walk the tree below `window` in reading order. `value_of(control)` gives text or None, and
    `checked(control)` whether a box or option is on, or None.

    `bounds` is what can be clicked, on the screen. With `page`, `window` is a page inside a browser:
    it is listed itself, and after everything in view come the fields and buttons that are scrolled
    away, so a reader knows that they exist and what they hold.
    """
    left, top = origin
    deadline = clock() + seconds
    found, published, reached, later = [], page, None, []

    def read(control, out_of_view=False):
        entry, open_up = _read(control, value_of, left, top, out_of_view)
        if entry and entry["role"] in _CHECKED_ROLES:
            state = _ask(lambda: checked(control))
            if state is not None:
                entry["checked"] = state
        if entry and bounds and not out_of_view:
            _mark_cut(entry, [bounds[0] - left, bounds[1] - top, bounds[2] - left, bounds[3] - top])
        return entry, open_up

    if page:
        entry, _ = read(window)
        found += [entry] if entry else []
    # Each entry is a control still to be read, and whether it is part of the title bar.
    waiting = [(window.GetFirstChildControl(), False)]
    while waiting:
        control, in_title_bar = waiting.pop()
        if control is None:
            continue
        if clock() >= deadline:
            reached = "time"
            break
        entry, open_up = read(control)
        waiting.append((_ask(control.GetNextSiblingControl), in_title_bar))
        in_title_bar = in_title_bar or (entry or {}).get("role") == "TitleBar"
        if entry:
            if len(found) >= limit:
                reached = "count"
                break
            found.append(entry)
            published = published or not in_title_bar and (
                entry["role"] not in _FRAME_ROLES or bool(entry["name"] or entry.get("value")))
        elif page and not open_up:
            later.append(control)
        if open_up:
            waiting.append((_ask(control.GetFirstChildControl), in_title_bar))
    if not found and reached == "time":
        raise ControlsUnavailable("the window did not answer in time")
    if not published and reached is None:
        return {"supported": False, "controls": []}
    out = {"supported": True, "controls": found}
    if not reached and later:
        reached = _out_of_view(later, read, found, min(deadline, clock() + MAX_AWAY_SECONDS), clock)
    if reached:
        out["limit_reached"] = reached
    return out


def _out_of_view(controls, read, found, deadline, clock):
    """Add the fields and buttons at and below these scrolled-away controls. Returns the limit hit."""
    waiting, added = [(control, False) for control in reversed(controls)], 0
    while waiting:
        control, siblings = waiting.pop()
        if control is None:
            continue
        if clock() >= deadline:
            return "time"
        entry, open_up = read(control, out_of_view=True)
        if siblings:
            waiting.append((_ask(control.GetNextSiblingControl), True))
        if entry and entry["role"] in _FIELD_ROLES:
            if added >= MAX_AWAY:
                return "count"
            found.append({**entry, "out_of_view": True})
            added += 1
        if open_up:
            waiting.append((_ask(control.GetFirstChildControl), True))
    return None


def _mark_cut(entry, bounds):
    """Say when a part of the control, or all of it, lies where it cannot be clicked."""
    x1, y1, x2, y2 = entry["rect"]
    seen = [max(x1, bounds[0]), max(y1, bounds[1]), min(x2, bounds[2]), min(y2, bounds[3])]
    if seen[2] - seen[0] < _LEAST_SEEN or seen[3] - seen[1] < _LEAST_SEEN:
        if x2 - x1 >= _LEAST_SEEN and y2 - y1 >= _LEAST_SEEN:
            entry["out_of_view"] = True
    elif seen != entry["rect"]:
        entry["visible"] = seen


def _ask(question):
    """One question to the application, or None when that control is gone or refuses."""
    try:
        return question()
    except Exception:                   # comtypes.COMError; the library is not importable here
        return None


def _read(control, value_of, left, top, out_of_view=False):
    """(entry or None when not visible, whether to look inside)."""
    rect = _ask(lambda: control.BoundingRectangle)
    if rect is None:
        return None, False
    empty = rect.right <= rect.left or rect.bottom <= rect.top
    if empty or not out_of_view and _ask(lambda: control.IsOffscreen):
        # Something scrolled away hides all it holds; a box without a size may still hold more.
        return None, empty
    entry = {"role": (_ask(lambda: control.ControlTypeName) or "").removesuffix("Control"),
             "name": _ask(lambda: control.Name) or "",
             "rect": [rect.left - left, rect.top - top, rect.right - left, rect.bottom - top]}
    automation_id = _ask(lambda: control.AutomationId)
    if automation_id:
        entry["automation_id"] = automation_id
    if _ask(lambda: control.IsPassword) is not False:
        return entry, False             # a password, or an app that would not say
    value = _ask(lambda: value_of(control))
    if value:
        entry["value"] = value
    return entry, True


def _class_of(hwnd):
    name = ctypes.create_unicode_buffer(64)
    ctypes.WinDLL("user32").GetClassNameW(wintypes.HWND(hwnd), name, 64)
    return name.value


def _has_owner(hwnd):
    """True for a dialog or menu of a browser, which never has a page. Its main window has one."""
    return bool(ctypes.WinDLL("user32").GetWindow(wintypes.HWND(hwnd), 4))            # GW_OWNER


def _page_window(hwnd):
    """The largest visible window that shows a page inside `hwnd`, or None."""
    user32, best = ctypes.WinDLL("user32"), (0, None)

    def visit(child, _lparam):
        nonlocal best
        rect = wintypes.RECT()
        if _class_of(child) == _PAGE_CLASS and user32.IsWindowVisible(wintypes.HWND(child)):
            user32.GetWindowRect(wintypes.HWND(child), ctypes.byref(rect))
            best = max(best, ((rect.right - rect.left) * (rect.bottom - rect.top), child))
        return True

    kind = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumChildWindows(wintypes.HWND(hwnd), kind(visit), 0)
    return best[1]


def _find_document(auto, window, value_of):
    """The largest published page in the tree, or None. Chrome does not always answer for the page's own
    window, but the page is in the tree then; one search by Windows is far faster than a walk."""
    from uiautomation.uiautomation import _AutomationClient  # not offered at the top level

    client = _AutomationClient.instance().IUIAutomation
    is_document = client.CreatePropertyCondition(auto.PropertyId.ControlTypeProperty,
                                                 auto.ControlType.DocumentControl)
    found = _ask(lambda: window.Element.FindAll(_DESCENDANTS, is_document))
    pages = []
    for index in range(found.Length if found else 0):
        control = auto.Control.CreateControlFromElement(found.GetElement(index))
        rect = _ask(lambda control=control: control.BoundingRectangle)
        if rect and _is_published(control, value_of):
            pages.append(((rect.right - rect.left) * (rect.bottom - rect.top), index, control))
    return max(pages)[2] if pages else None


def _is_published(document, value_of):
    """The page's window answers first as an empty pane, or as a document without name and address."""
    return _ask(lambda: document.ControlTypeName) == "DocumentControl" and bool(
        _ask(lambda: document.Name) or _ask(lambda: value_of(document)))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print one window's controls as JSON")
    for name, kind in (("hwnd", int), ("left", int), ("top", int), ("limit", int),
                       ("seconds", float)):
        parser.add_argument(name, type=kind)
    parser.add_argument("--page", action="store_true")
    args = parser.parse_args(argv)
    answer, sys.stdout = sys.stdout, sys.stderr         # the library prints; the answer is JSON
    import uiautomation as auto

    auto.Logger.SetLogFile("")                          # and it would write a file here

    def value_of(control):
        pattern = control.GetPattern(auto.PatternId.ValuePattern)
        return pattern.Value if pattern else None

    def checked(control):
        pattern = control.GetPattern(auto.PatternId.TogglePattern)
        if pattern:
            return pattern.ToggleState == 1
        pattern = control.GetPattern(auto.PatternId.SelectionItemPattern)
        return bool(pattern.IsSelected) if pattern else None

    window = auto.ControlFromHandle(args.hwnd)
    if window is None:
        raise SystemExit("no such window")
    page = _page_window(args.hwnd)
    document = auto.ControlFromHandle(page) if page else None
    if document is not None and not _is_published(document, value_of):
        document = _find_document(auto, window, value_of)
    missing = document is None and _class_of(args.hwnd).startswith(_BROWSER_CLASS)
    if missing and args.page:
        # Not worth a walk through the tabs: the caller starts a new reader, which may see the page.
        json.dump({"supported": True, "controls": [], "page_missing": True,
                   "page_window": "shown" if page else None if _has_owner(args.hwnd) else "hidden"},
                  answer)
        return 0
    whole = _ask(lambda: window.BoundingRectangle)
    bounds = (whole.left, whole.top, whole.right, whole.bottom) if whole else None
    only_page = args.page and document is not None
    if only_page:
        shown = _ask(lambda: document.BoundingRectangle)
        if shown and bounds:
            bounds = (max(bounds[0], shown.left), max(bounds[1], shown.top),
                      min(bounds[2], shown.right), min(bounds[3], shown.bottom))
    found = collect(document if only_page else window, value_of, (args.left, args.top), args.limit,
                    args.seconds, bounds=bounds, page=only_page, checked=checked)
    json.dump({**found, **({"part": "page"} if only_page else {}),
               **({"page_missing": True} if missing else {})}, answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
