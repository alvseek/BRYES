"""BRYES — read a window's controls and text through Windows UI Automation (SP-3).

No image and no model: the application itself says what it shows. `read_controls` runs this same
file as a short-lived process, for two reasons. An application that hangs also hangs whoever asks
it, and a process can be ended. And importing `uiautomation` changes shared `ctypes` prototypes
(`GetForegroundWindow` among them) that the Bridge depends on.

A password field is listed without its value, and nothing inside it is read.
"""
import argparse
import importlib.util
import json
import subprocess
import sys
import time

MAX_CONTROLS = 500
MAX_SECONDS = 5.0
_GRACE = 5.0            # seconds for the process to start, and for one slow last answer

# Windows itself publishes these for a window whose application publishes nothing.
_FRAME_ROLES = {"Pane", "Window"}


class ControlsUnavailable(RuntimeError):
    """The controls could not be read at all. This says nothing about what the window shows."""


def read_controls(hwnd, origin, limit=MAX_CONTROLS, seconds=MAX_SECONDS, run=subprocess.run):
    """{supported, controls, limit_reached?} for a window, positioned relative to `origin`.

    `origin` is the frame's top-left corner on the screen, so a position is in the pixels of a
    full-size screenshot. `limit_reached` is "count" or "time" when there may be more.
    """
    if importlib.util.find_spec("uiautomation") is None:
        raise ControlsUnavailable("reading controls needs the uiautomation package: "
                                  "pip install -r requirements.txt")
    command = [sys.executable, "-P", __file__, str(int(hwnd)), *(str(int(v)) for v in origin),
               str(int(limit)), str(float(seconds))]
    try:
        done = run(command, capture_output=True, timeout=seconds + _GRACE,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise ControlsUnavailable("the window did not answer in time") from exc
    if done.returncode:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ControlsUnavailable(f"the controls could not be read: {lines[-1] if lines else ''}")
    return json.loads(done.stdout)


def collect(window, value_of, origin, limit, seconds, clock=time.monotonic):
    """Walk the tree below `window` in reading order. `value_of(control)` gives text or None."""
    left, top = origin
    deadline = clock() + seconds
    found, published, reached = [], False, None
    # Each entry is a control still to be read, and whether it is part of the title bar.
    waiting = [(window.GetFirstChildControl(), False)]
    while waiting:
        control, in_title_bar = waiting.pop()
        if control is None:
            continue
        if clock() >= deadline:
            reached = "time"
            break
        entry, open_up = _read(control, value_of, left, top)
        waiting.append((_ask(control.GetNextSiblingControl), in_title_bar))
        in_title_bar = in_title_bar or (entry or {}).get("role") == "TitleBar"
        if entry:
            if len(found) >= limit:
                reached = "count"
                break
            found.append(entry)
            published = published or not in_title_bar and (
                entry["role"] not in _FRAME_ROLES or bool(entry["name"] or entry.get("value")))
        if open_up:
            waiting.append((_ask(control.GetFirstChildControl), in_title_bar))
    if not found and reached == "time":
        raise ControlsUnavailable("the window did not answer in time")
    if not published and reached is None:
        return {"supported": False, "controls": []}
    out = {"supported": True, "controls": found}
    if reached:
        out["limit_reached"] = reached
    return out


def _ask(question):
    """One question to the application, or None when that control is gone or refuses."""
    try:
        return question()
    except Exception:                   # comtypes.COMError; the library is not importable here
        return None


def _read(control, value_of, left, top):
    """(entry or None when not visible, whether to look inside)."""
    rect = _ask(lambda: control.BoundingRectangle)
    if rect is None:
        return None, False
    empty = rect.right <= rect.left or rect.bottom <= rect.top
    if empty or _ask(lambda: control.IsOffscreen):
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


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print one window's controls as JSON")
    for name, kind in (("hwnd", int), ("left", int), ("top", int), ("limit", int),
                       ("seconds", float)):
        parser.add_argument(name, type=kind)
    args = parser.parse_args(argv)
    answer, sys.stdout = sys.stdout, sys.stderr         # the library prints; the answer is JSON
    import uiautomation as auto

    auto.Logger.SetLogFile("")                          # and it would write a file here

    def value_of(control):
        pattern = control.GetPattern(auto.PatternId.ValuePattern)
        return pattern.Value if pattern else None

    window = auto.ControlFromHandle(args.hwnd)
    if window is None:
        raise SystemExit("no such window")
    json.dump(collect(window, value_of, (args.left, args.top), args.limit, args.seconds), answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
