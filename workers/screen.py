"""The screen worker's only shell command: the Bridge client without what is not the worker's.

    python workers/screen.py windows
    python workers/screen.py --window <id> controls --lines

The worker's permission rule allows this file with any arguments, so the limits are here:

- It cannot resume, take over, stop or free: those are the user's words. Nor call the paid locator.
- Its pictures stay in one folder, the only one it may read.
- It does not press a button that looks irreversible and that the user did not approve (approval.py).
- When the user stopped or took over, every answer says so.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "api"), str(Path(__file__).resolve().parent)]

import approval  # noqa: E402
import bridge_client  # noqa: E402

PICTURES = ROOT / "artifacts" / "screen-worker"
COMMANDS = {"windows", "control", "controls", "profiles", "reserve", "release", "shot", "crop", "act",
            "series", "series-sheet", "series-gif", "series-picture", "series-delete"}
_PRESSES = {"click", "double_click", "right_click", "drag"}
_ADVICE = ("Nothing was sent. Do everything else first; then return needs_approval and ask for this "
           "step. Do not look for another way to do it")
_NOT_RUNNING = {
    "checking_with_user": "the mouse moved. Run `control --wait`, and go on only if it says running",
}


def _at(controls, x, y):
    """The smallest control at this point: the one that a click there would press."""
    around = [c for c in controls if c["rect"][0] <= x < c["rect"][2] and c["rect"][1] <= y < c["rect"][3]]
    # Its caption can be a smaller Text inside the button, so buttons come first.
    buttons = [c for c in around if approval.refusal(c, [])]
    return min(buttons or around, default={}, key=lambda c: (
        (c["rect"][2] - c["rect"][0]) * (c["rect"][3] - c["rect"][1])))


def check(client, selector, payload):
    """Refuse a request, before anything is sent, that would take an unapproved irreversible step."""
    actions = payload.get("actions", [payload])
    if not isinstance(actions, list) or not all(isinstance(a, dict) for a in actions):
        return                                       # the Bridge says what is wrong with it
    enters = any(a.get("type") == "key" and re.search(r"(^|\+)\s*(enter|return)\s*$",
                                                      str(a.get("key")), re.IGNORECASE)
                 or a.get("type") == "type" and "\n" in str(a.get("text")) for a in actions)
    if not enters and not any(a.get("type") in _PRESSES for a in actions):
        return
    given = approval.approved()
    controls = client.controls(selector, page=True, quiet=True)["controls"]
    if controls and controls[0]["role"] == "Document":
        # A click on the browser itself, or on a dialog of it, is not in the page's list.
        page = controls[0]["rect"]
        mapping = payload.get("mapping") or {"scale": 1, "origin": [0, 0]}
        if any(a.get("type") in _PRESSES and not (page[0] <= x < page[2] and page[1] <= y < page[3])
               for a in actions for x, y in [_point(a, mapping)] if x is not None):
            controls = client.controls(selector, quiet=True)["controls"]
    scrolled = False
    for action in actions:
        if action.get("type") == "scroll":
            scrolled = True
        if action.get("type") in _PRESSES:
            if scrolled:
                raise bridge_client.BridgeError(
                    "a click after a scroll in one batch aims at a place that has moved. Nothing was "
                    "sent. Send the scroll alone, read the controls, then click")
            x, y = _point(action, payload.get("mapping") or {"scale": 1, "origin": [0, 0]})
            why = approval.refusal(_at(controls, x, y), given) if x is not None else None
            if why:
                raise bridge_client.BridgeError(f"{why}. {_ADVICE}")
    if enters:
        for control in controls:
            why = control["role"] == "Button" and approval.refusal(control, given)
            if why:
                raise bridge_client.BridgeError(f"Enter could press a button here: {why}. {_ADVICE}")


def _point(action, mapping):
    """The action's point in frame pixels, or (None, None) when it has none that makes sense."""
    try:
        return tuple(mapping["origin"][i] + action[axis] / mapping["scale"]
                     for i, axis in enumerate(("x", "y")))
    except (KeyError, TypeError, ZeroDivisionError, IndexError):
        return None, None


def notice():
    """One line when input is not accepted, whatever the command was about."""
    try:
        state = bridge_client.BridgeClient().get_json("/control")["state"]
    except (OSError, ValueError, KeyError, bridge_client.BridgeError):
        return None                                  # the command itself has said what is wrong
    if state == "running":
        return None
    what = _NOT_RUNNING.get(state, 'the user has the PC. Send nothing more, release, return "stopped"')
    return f"NOT RUNNING ({state}): {what}"


def main(argv=None):
    try:
        return bridge_client.main(argv, only=COMMANDS, only_out=PICTURES, check=check)
    finally:
        if line := notice():
            print(line)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):          # a name on the screen can hold any character
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
