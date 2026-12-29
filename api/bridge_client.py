"""Command-line client for the Windows Bridge (api/bridge-windows.py).

Saves images with mapping sidecars and sends the server's action JSON unchanged, adding
the selected target and, with `--from`, the saved mapping for server-side coordinate conversion.

    python api/bridge_client.py windows
    python api/bridge_client.py shot overview [--scale 0.5] [--raise]
    python api/bridge_client.py crop pins 1500 700 2580 1000 [--scale 2]
    python api/bridge_client.py act --json '{"type":"click","x":1700,"y":900}'
    python api/bridge_client.py act --from pins --json '{"type":"drag","x":40,"y":60,"x2":80,"y2":100}'
    python api/bridge_client.py act --json '{"type":"key","key":"ctrl+a"}'
    python api/bridge_client.py act --json '{"type":"delay","miliseconds":1000}'
    python api/bridge_client.py controls [--lines [--match save] [--all]]
    python api/bridge_client.py reserve "Joro: fill in the form"
    python api/bridge_client.py --task <task_id> act --json '{"type":"key","key":"enter"}'
    python api/bridge_client.py --task <task_id> release
    python api/bridge_client.py series --rect 100 200 1380 920 --seconds 5
    python api/bridge_client.py series-sheet <id> slash [--wait]
    python api/bridge_client.py series-gif <id> slash [--width 640] [--wait]
    python api/bridge_client.py series-picture <id> 12 slash-12
    python api/bridge_client.py series-delete <id>
    python api/bridge_client.py control | stop | takeover | resume | free

Target window: --window <id>, or BRIDGE_WINDOW, or --title <substring> (must match exactly one
window). Reservation: --task <task_id>, or BRIDGE_TASK. Server: BRIDGE_URL
(default http://127.0.0.1:8110). Images go to --out (default artifacts/bridge-shots), each as <name>.png beside <name>.json holding its mapping.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:8110"
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "artifacts" / "bridge-shots"


class BridgeError(RuntimeError):
    """The Bridge answered with an HTTP error; the message carries its status and body."""


# ---- pure helpers (tested model-free) -------------------------------------------------------

def mapping_from_headers(headers):
    """The frame mapping of a scaled image, from its X-Bryes-* headers. A plain 1:1 screenshot
    carries no headers and maps as scale 1, origin (0,0)."""
    h = {k.lower(): v for k, v in headers.items()}
    scale = float(h.get("x-bryes-scale", "1"))
    ox, oy = (int(v) for v in h.get("x-bryes-origin", "0,0").split(","))
    frame = h.get("x-bryes-frame")
    fw, fh = (int(v) for v in frame.split(",")) if frame else (None, None)
    return {"scale": scale, "origin": [ox, oy], "frame": [fw, fh]}


def build_payload(selector, payload, mapping=None, task=None):
    """Attach target, saved mapping and reservation; validation and conversion belong to the
    server."""
    if not isinstance(payload, dict):
        raise ValueError("--json must contain a JSON object")
    if "window" in payload or "title" in payload:
        raise ValueError("select the target with --window, --title, or BRIDGE_WINDOW, not --json")
    result = {**payload, **selector}
    if mapping is not None:
        if "mapping" in payload:
            raise ValueError("send mapping in --json or use --from, not both")
        result["mapping"] = mapping
    if task:
        if "task_id" in payload:
            raise ValueError("send task_id in --json or use --task, not both")
        result["task_id"] = task
    return result


def agent_process():
    """The agent program this client runs under."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from devices.agent_alive import AGENT_PROGRAMS, find_agent

    pid = find_agent()
    if pid is None:
        raise BridgeError(f"no agent program ({', '.join(AGENT_PROGRAMS)}) runs above this "
                          "client; name its process with --pid")
    return pid


_PLAIN_ROLES = {"Text", "Group", "Pane", "Custom", "DataItem", "Image"}


def _shown(text):
    """One line of a name or value, without the private characters of icon fonts."""
    return " ".join("".join(c for c in text if not "\ue000" <= c <= "\uf8ff").split())


def control_lines(answer, match=None):
    """The controls as short lines, each with the point to click: far fewer words than the JSON.

    A label that only repeats the name of the control next to it is left out.
    """
    if not answer["supported"]:
        return ["This window publishes no controls; use pictures"]
    listed = [(control, _shown(control["name"]), _shown(control.get("value", "")))
              for control in answer["controls"]]
    listed = [row for row in listed if row[1] or row[2]]
    page = answer["controls"][0]["rect"] if answer.get("part") == "page" else None
    lines = []
    for index, (control, name, value) in enumerate(listed):
        if control["role"] in _PLAIN_ROLES and not value:
            after = listed[index + 1] if index + 1 < len(listed) else None
            before = listed[index - 1] if index else None
            if after and after[1] == name or (
                    before and before[1] == name and before[0]["role"] not in _PLAIN_ROLES):
                continue
        if match and match.casefold() not in f"{control['role']} {name} {value}".casefold():
            continue
        x1, y1, x2, y2 = control.get("visible", control["rect"])
        if control.get("out_of_view"):
            way = "" if not page else ": scroll up" if y2 <= page[1] else ": scroll down"
            place = f"is out of view{way}"
        else:
            place = f"at {(x1 + x2) // 2},{(y1 + y2) // 2}"
        lines.append(f'{control["role"]} "{name[:150]}" {place}'
                     + ({True: ", checked", False: ", not checked"}.get(control.get("checked"), ""))
                     + (f' = "{value[:150]}"' if value else ""))
    if not lines:
        lines.append(f"No control matches {match!r}" if match else "No control has a name or value")
    if answer.get("limit_reached"):
        lines.append(f"There may be more: limit_reached={answer['limit_reached']}")
    if page:
        lines.append("Only the page is listed; --all adds the browser's own controls")
    return lines


# ---- HTTP -------------------------------------------------------------------------------------

class BridgeClient:
    def __init__(self, base=None, out=None):
        self.base = (base or os.environ.get("BRIDGE_URL") or DEFAULT_URL).rstrip("/")
        self.out = Path(out) if out else DEFAULT_OUT

    def _open(self, req):
        try:
            return urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            raise BridgeError(f"HTTP {e.code}: {e.read().decode(errors='replace')}") from None

    def get_json(self, path):
        with self._open(self.base + path) as r:
            return json.loads(r.read().decode())

    def windows(self):
        return self.get_json("/windows")["windows"]

    def send(self, method, path, body=None):
        """Any request with a JSON answer; `body` is sent as JSON when given."""
        req = urllib.request.Request(
            self.base + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={} if body is None else {"Content-Type": "application/json"})
        with self._open(req) as r:
            return json.loads(r.read().decode())

    def act(self, payload):
        return self.send("POST", "/act", payload)

    def controls(self, selector, page=False, quiet=False):
        """`page` leaves out the browser around a page: its tabs are none of an agent's business.
        `quiet` is for a program that checks something: it does not count as the caller's look."""
        return self.get_json("/controls?" + urllib.parse.urlencode(
            {**selector, **({"part": "page"} if page else {}), **({"quiet": 1} if quiet else {})}))

    def reserve(self, owner, pid, session=None):
        body = {"owner": owner, "pid": pid}
        if session:
            body["session"] = session
        return self.send("POST", "/task", body)

    def release(self, task):
        return self.send("DELETE", "/task/" + urllib.parse.quote(task, safe=""))

    def locate(self, window, instruction):
        selector = window if isinstance(window, dict) else {"window": window}
        req = urllib.request.Request(
            self.base + "/locate", data=json.dumps({**selector, "instruction": instruction}).encode(),
            headers={"Content-Type": "application/json"})
        with self._open(req) as r:
            return json.loads(r.read().decode())

    def profiles(self, path):
        return self.get_json("/profiles?" + urllib.parse.urlencode({"path": path}))

    def save_image(self, path, name, body=None):
        """GET an image endpoint; write <name>.png and its mapping as <name>.json."""
        req = self.base + path if body is None else urllib.request.Request(
            self.base + path, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        with self._open(req) as r:
            data = r.read()
            mapping = mapping_from_headers(dict(r.headers.items()))
        self.out.mkdir(parents=True, exist_ok=True)
        png = self.out / f"{name}.png"
        png.write_bytes(data)
        (self.out / f"{name}.json").write_text(json.dumps(mapping), encoding="utf-8")
        return png, mapping

    def save_series(self, series_id, file, wait=False, route=""):
        """Write a finished series' sheet, or what `route` below it gives, as `file`."""
        path = "/series/" + urllib.parse.quote(series_id, safe="")
        info = self.get_json(path + "/pictures")
        while info["state"] == "running":
            if not wait:
                raise BridgeError(f"the series is still running ({len(info['pictures'])} pictures "
                                  "so far); add --wait or ask again")
            time.sleep(0.5)
            info = self.get_json(path + "/pictures")
        with self._open(self.base + path + route) as r:
            data = r.read()
        self.out.mkdir(parents=True, exist_ok=True)
        saved = self.out / file
        saved.write_bytes(data)
        return saved, info

    def load_mapping(self, name):
        sidecar = self.out / f"{name}.json"
        if not sidecar.exists():
            raise BridgeError(f"no mapping for '{name}' in {self.out}; take that shot first")
        mapping = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(mapping, dict):
            raise BridgeError(f"mapping file '{name}' must contain a JSON object")
        return mapping


# ---- CLI ----------------------------------------------------------------------------------------

def main(argv=None, only=None, only_out=None, check=None):
    """`only` limits the commands, `only_out` fixes the image folder, and `check(client, selector,
    payload)` may refuse an action with a BridgeError, for a caller with fewer rights; see
    workers/screen.py."""
    p = argparse.ArgumentParser(description="Windows Bridge client")
    p.add_argument("--window", default=os.environ.get("BRIDGE_WINDOW"))
    p.add_argument("--title", help="pick the window by title substring (exactly one match)")
    p.add_argument("--task", default=os.environ.get("BRIDGE_TASK"),
                   help="the reservation to act under, from `reserve`")
    p.add_argument("--out", help=f"image folder (default {DEFAULT_OUT})")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("windows", help="list targetable windows")

    ctl = sub.add_parser("control", help="who may use the input now, and why not")
    ctl.add_argument("--wait", action="store_true",
                     help="wait while the user is being asked, 30 seconds at most")
    sub.add_parser("stop", help="halt all input at once")
    sub.add_parser("takeover", help="the user said yes: input is theirs until resume")
    sub.add_parser("resume", help="accept input again; only when the user says so")
    cs = sub.add_parser("controls", help="read the target's controls and text, without an image")
    cs.add_argument("--lines", action="store_true",
                    help="short lines with each control's centre instead of JSON")
    cs.add_argument("--match", help="with --lines: only controls that contain this text")
    cs.add_argument("--all", action="store_true",
                    help="with --lines: also a browser's own controls, not only its page")
    sub.add_parser("release", help="end the reservation named by --task")
    sub.add_parser("free", help="end anybody's reservation; only when the user says so")

    res = sub.add_parser("reserve", help="reserve the mouse and keyboard for one whole task")
    res.add_argument("owner", help="who holds it and what for, shown to others")
    res.add_argument("--pid", type=int, help="the agent's process (default: found above this one)")
    res.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID"),
                     help="the agent's session id (default: CLAUDE_CODE_SESSION_ID)")

    loc = sub.add_parser("locate", help="locate an element by description")
    loc.add_argument("instruction")

    prof = sub.add_parser("profiles", help="read a profile's visual and operating vocabulary")
    prof.add_argument("path")

    s = sub.add_parser("shot", help="downscaled overview of the target's monitor")
    s.add_argument("name")
    s.add_argument("--scale", default="0.5")
    s.add_argument("--raise", dest="raise_", action="store_true", help="bring the window forward first")

    c = sub.add_parser("crop", help="enlarged crop, in frame pixels")
    c.add_argument("name")
    c.add_argument("box", nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"))
    c.add_argument("--scale", default="2")
    c.add_argument("--raise", dest="raise_", action="store_true")

    se = sub.add_parser("series", help="start taking pictures of one area; returns at once")
    se.add_argument("--rect", nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"),
                    help="the area, in frame pixels")
    se.add_argument("--control", metavar="ID", help="the area of the control with this automation id")
    se.add_argument("--role", help="the area of the control with this role and --name")
    se.add_argument("--name")
    se.add_argument("--seconds", type=float, required=True)
    se.add_argument("--per-second", type=float, help="pictures per second (default 5)")
    se.add_argument("--size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"),
                    help="largest size of a picture on the sheet (default 384 216)")

    ss = sub.add_parser("series-sheet", help="save a series' sheet and the time of each picture")
    ss.add_argument("id")
    ss.add_argument("name")
    ss.add_argument("--wait", action="store_true", help="wait until the series has finished")

    sg = sub.add_parser("series-gif", help="save a series as a GIF that plays at the real speed")
    sg.add_argument("id")
    sg.add_argument("name")
    sg.add_argument("--width", type=int, help="largest width in pixels (default 640)")
    sg.add_argument("--wait", action="store_true", help="wait until the series has finished")

    sp = sub.add_parser("series-picture", help="save one picture of a series at full size")
    sp.add_argument("id")
    sp.add_argument("number", type=int, help="counted from 1, in the sheet's reading order")
    sp.add_argument("name")

    sd = sub.add_parser("series-delete", help="end a series and remove its pictures")
    sd.add_argument("id")

    a = sub.add_parser("act", help="send one action or a batch as the server's JSON")
    a.add_argument("--json", required=True, help="action object or object containing an actions array")
    a.add_argument("--from", dest="from_shot", help="send this saved shot's mapping to the server")

    # The target and the reservation may also stand behind the command.
    for command in sub.choices.values():
        for option in ("--window", "--title", "--task"):
            command.add_argument(option, default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    args = p.parse_args(argv)
    if only is not None and args.cmd not in only:
        print(f"FAIL: {args.cmd} is not for the screen worker", file=sys.stderr)
        return 1
    if only_out is not None:
        # In `series`, --name is a control's name, not a file's.
        names = [getattr(args, "from_shot", None),
                 None if args.cmd == "series" else getattr(args, "name", None)]
        if args.out or any(n is not None and not re.fullmatch(r"[\w-]+", n) for n in names):
            print("FAIL: pictures stay in one folder: use a plain name and no --out",
                  file=sys.stderr)
            return 1
    client = BridgeClient(out=only_out or args.out)
    try:
        if args.cmd == "windows":
            for w in client.windows():
                mark = "*" if w.get("foreground") else " "
                print(f"{mark} {w['id']:>10}  {w['title'][:70]}  image_rect={w['image_rect']}")
            return 0
        if args.cmd == "profiles":
            print(json.dumps(client.profiles(args.path), ensure_ascii=False))
            return 0
        if args.cmd in ("control", "stop", "takeover", "resume"):
            answer = client.send("GET" if args.cmd == "control" else "POST", "/" + args.cmd)
            # The Bridge settles the question itself after 30 quiet seconds.
            while args.cmd == "control" and args.wait and answer["state"] == "checking_with_user":
                time.sleep(1)
                answer = client.send("GET", "/control")
            print(json.dumps(answer))
            return 0
        if args.cmd == "reserve":
            print(json.dumps(client.reserve(args.owner, args.pid or agent_process(),
                                            args.session)))
            return 0
        if args.cmd == "free":
            print(json.dumps(client.send("DELETE", "/task")))
            return 0
        if args.cmd == "release":
            if not args.task:
                raise BridgeError("no reservation: pass --task or set BRIDGE_TASK")
            print(json.dumps(client.release(args.task)))
            return 0
        if args.cmd in ("series-sheet", "series-gif"):
            if args.cmd == "series-sheet":
                saved, info = client.save_series(args.id, f"{args.name}.png", args.wait)
                saved.with_suffix(".json").write_text(json.dumps(info), encoding="utf-8")
                shown = f"columns={info['columns']}"
            else:
                saved, info = client.save_series(
                    args.id, f"{args.name}.gif", args.wait,
                    "/gif" if args.width is None else f"/gif?width={args.width}")
                shown = f"megabytes={saved.stat().st_size / 1e6:.1f}"
            print(f"{saved}  pictures={len(info['pictures'])} {shown} "
                  f"per_second={info.get('reached_per_second')} (asked {info['per_second']:g})")
            if "ended_early" in info:
                print(f"WARN: ended early: {info['ended_early']}")
            return 0
        if args.cmd == "series-picture":
            path = f"/series/{urllib.parse.quote(args.id, safe='')}/pictures/{args.number}"
            png, m = client.save_image(path, args.name)
            print(f"{png}  scale={m['scale']} origin={m['origin']} frame={m['frame']}")
            return 0
        if args.cmd == "series-delete":
            print(json.dumps(client.send(
                "DELETE", "/series/" + urllib.parse.quote(args.id, safe=""))))
            return 0
        selector = {"window": args.window} if args.window else {"title": args.title} if args.title else None
        if not selector:
            raise BridgeError("no target: pass --window, --title, or set BRIDGE_WINDOW")
        raising = {"raise": True, **({"task_id": args.task} if args.task else {})}
        if args.cmd == "controls":
            answer = client.controls(selector, page=args.lines and not args.all)
            print("\n".join(control_lines(answer, args.match)) if args.lines else json.dumps(answer))
        elif args.cmd == "locate":
            print(json.dumps(client.locate(selector, args.instruction), ensure_ascii=False))
        elif args.cmd == "shot":
            params = {**selector, "scale": args.scale}
            path = "/downscaleshot"
            png, m = client.save_image(path if args.raise_ else path + "?" + urllib.parse.urlencode(params),
                                       args.name, {**params, **raising} if args.raise_ else None)
            print(f"{png}  scale={m['scale']} origin={m['origin']} frame={m['frame']}")
        elif args.cmd == "crop":
            x1, y1, x2, y2 = args.box
            params = {**selector, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "scale": args.scale}
            path = "/upscaleshot"
            png, m = client.save_image(path if args.raise_ else path + "?" + urllib.parse.urlencode(params),
                                       args.name, {**params, **raising} if args.raise_ else None)
            print(f"{png}  scale={m['scale']} origin={m['origin']} frame={m['frame']}")
        elif args.cmd == "series":
            asked = {"rect": args.rect, "seconds": args.seconds, "per_second": args.per_second,
                     "size": args.size}
            body = {**selector, **{k: v for k, v in asked.items() if v is not None}}
            control = {k: v for k, v in (("automation_id", args.control), ("role", args.role),
                                         ("name", args.name)) if v is not None}
            if control:
                body["control"] = control
            print(json.dumps(client.send("POST", "/series", body)))
        elif args.cmd == "act":
            mapping = client.load_mapping(args.from_shot) if args.from_shot else None
            payload = build_payload(selector, json.loads(args.json), mapping, args.task)
            if check:
                check(client, selector, payload)
            print(json.dumps(client.act(payload)))
        return 0
    except (BridgeError, ValueError) as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):          # a title or name can hold what cp1252 cannot
        stream.reconfigure(errors="replace")
    sys.exit(main())
