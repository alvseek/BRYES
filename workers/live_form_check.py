"""Fill the practice form with REAL input, several times, and say whether every field is right.

    python workers/live_form_check.py --title "Practice form"

For the person at the PC: it moves the real mouse and types, through a running Bridge whose input gate is
on (BRIDGE_URL, or port 8110). Open the form in a browser first. It never presses Submit. Between rounds
it reloads the page with F5. Grab the mouse to stop it.

It exists because a list of suggestions, which Chrome opens over the next field, once took the clicks. A
made-up desktop cannot show that; a form you filled in before, so that Chrome has suggestions, can.
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import bridge_client  # noqa: E402

TEXTS = {"Full name": "Sam Rivers", "Email": "sam.rivers@example.com", "Phone": "555-0142",
         "Company": "Example Studio", "City": "Bandung", "Country": "Indonesia",
         "Number of people": "12", "Notes": "Projector needed, second floor"}
TICKS = ("Large", "Include lunch")


def fields(client, selector):
    """The form's fields by name; a table beside the form can repeat the names as plain text."""
    roles = {"Edit", "ComboBox", "CheckBox", "RadioButton"}
    listed = client.controls(selector, page=True)["controls"]
    return {c["name"]: c for c in listed if c["role"] in roles and not c.get("out_of_view")}


def one_round(client, selector, task):
    """Fill everything in view as one batch. Returns (seconds for the batch, what is wrong)."""
    found, actions = fields(client, selector), []
    names = [name for name in found if name in TEXTS or name in TICKS]
    for name in names:
        x1, y1, x2, y2 = found[name].get("visible", found[name]["rect"])
        actions.append({"type": "click", "x": (x1 + x2) // 2, "y": (y1 + y2) // 2})
        if name in TEXTS:
            actions.append({"type": "type", "text": TEXTS[name]})
    if not actions:
        raise bridge_client.BridgeError("no field of the practice form is in view")
    begun = time.monotonic()
    client.act({**selector, "task_id": task, "actions": actions})
    seconds = time.monotonic() - begun
    time.sleep(0.5)
    after, wrong = fields(client, selector), []
    for name in names:
        got = after.get(name, {}).get("value" if name in TEXTS else "checked")
        if got != TEXTS.get(name, True):
            wrong.append(f"{name} is {got!r}")
    missing = [name for name in (*TEXTS, *TICKS) if name not in names]
    if missing:
        print(f"  not in view, so not tried: {', '.join(missing)}")
    return seconds, wrong


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fill the practice form with real input")
    parser.add_argument("--title", default="Practice form")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args(argv)
    client, selector, bad = bridge_client.BridgeClient(), {"title": args.title}, 0
    try:
        task = client.reserve("live form check", os.getpid())["task_id"]
        try:
            for number in range(1, args.rounds + 1):
                if number > 1:
                    client.act({**selector, "task_id": task, "actions": [
                        {"type": "key", "key": "f5"}, {"type": "delay", "miliseconds": 1500}]})
                seconds, wrong = one_round(client, selector, task)
                bad += bool(wrong)
                print(f"{'FAIL' if wrong else 'PASS'}: round {number}, batch {seconds:.1f} s"
                      + "".join(f"\n  {line}" for line in wrong))
        finally:
            client.release(task)
    except (bridge_client.BridgeError, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
