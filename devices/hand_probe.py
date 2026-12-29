"""Show which input by hand reaches this computer's listeners, and by which route. It sends nothing.

    python devices/hand_probe.py            # 30 seconds
    python devices/hand_probe.py --seconds 60

For the person at the PC. Try one thing at a time and watch which counts grow: a tap on the touchscreen, a
click and a stroke on the touchpad, a click and a movement of the mouse, a key, a pen. A kind that grows in no
column would go unnoticed by the Bridge. Only counts are shown and kept, never which key or where.
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from devices import input_watch  # noqa: E402

ROWS = [  # name in the table, key of the count
    ("mouse button or wheel, by the hook", "hook press"),
    ("mouse button or wheel, by the device", "mouse press"),
    ("the same, without a device's name", "mouse unnamed press"),
    ("mouse movement, by the hook", "hook move"),
    ("mouse movement, by the device", "mouse move"),
    ("key going down, by the hook", "hook key"),
    ("key going down, by the device", "keyboard press"),
    ("touchscreen reports", "touch contact"),
    ("pen reports", "pen contact"),
    ("touchpad reports", "touchpad contact"),
]


class Counts:
    """How often each kind arrived. That is all that is kept."""

    def __init__(self):
        self.all = dict.fromkeys((key for _, key in ROWS), 0)
        self.own = 0

    def key(self, message, tag):
        if tag == input_watch.INPUT_TAG:
            self.own += 1
        elif message in input_watch._KEY_DOWNS:
            self.all["hook key"] += 1

    def mouse(self, message, tag, _dx, _dy):
        if tag == input_watch.INPUT_TAG:
            self.own += 1
        elif message == input_watch._WM_MOUSEMOVE:
            self.all["hook move"] += 1
        elif message in input_watch._MOUSE_PRESSES:
            self.all["hook press"] += 1

    def device(self, kind, event, *_way):
        self.all[f"{kind} {event}"] += 1

    def lines(self):
        return [f"  {name:<40}{self.all[key]:>7}" for name, key in ROWS]


def main(argv=None, hooks=None, sleep=time.sleep):
    parser = argparse.ArgumentParser(description="Count input by hand, for each route")
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args(argv)
    counts, hooks = Counts(), hooks or input_watch._WindowsHooks()
    try:
        hooks.start(counts.key, counts.mouse, counts.device)
    except RuntimeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    live = sys.stdout.isatty()
    try:
        if live:
            os.system("")                            # lets the Windows console move the cursor
        for left in range(args.seconds, 0, -1):
            if live:
                print(f"{left:>3} seconds left. Try one thing at a time.")
                print("\n".join(counts.lines()), flush=True)
            sleep(1)
            if live:
                print(f"\x1b[{len(ROWS) + 1}F", end="")
    except KeyboardInterrupt:
        pass
    finally:
        hooks.stop()
    print("Counts at the end:          ")
    print("\n".join(counts.lines()))
    if counts.own:
        print(f"  (left out: {counts.own} events that BRYES sent)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
