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
    python api/bridge_client.py controls
    python api/bridge_client.py reserve "Joro: fill in the form"
    python api/bridge_client.py --task <task_id> act --json '{"type":"key","key":"enter"}'
    python api/bridge_client.py --task <task_id> release
    python api/bridge_client.py control | stop | takeover | resume | free

Target window: --window <id>, or BRIDGE_WINDOW, or --title <substring> (must match exactly one
window). Reservation: --task <task_id>, or BRIDGE_TASK. Server: BRIDGE_URL
(default http://127.0.0.1:8110). Images go to --out (default artifacts/bridge-shots), each as <name>.png beside <name>.json holding its mapping.
"""
import argparse
import json
import os
import sys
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

    def controls(self, selector):
        return self.get_json("/controls?" + urllib.parse.urlencode(selector))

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

    def load_mapping(self, name):
        sidecar = self.out / f"{name}.json"
        if not sidecar.exists():
            raise BridgeError(f"no mapping for '{name}' in {self.out}; take that shot first")
        mapping = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(mapping, dict):
            raise BridgeError(f"mapping file '{name}' must contain a JSON object")
        return mapping


# ---- CLI ----------------------------------------------------------------------------------------

def main(argv=None):
    p = argparse.ArgumentParser(description="Windows Bridge client")
    p.add_argument("--window", default=os.environ.get("BRIDGE_WINDOW"))
    p.add_argument("--title", help="pick the window by title substring (exactly one match)")
    p.add_argument("--task", default=os.environ.get("BRIDGE_TASK"),
                   help="the reservation to act under, from `reserve`")
    p.add_argument("--out", help=f"image folder (default {DEFAULT_OUT})")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("windows", help="list targetable windows")

    sub.add_parser("control", help="who may use the input now, and why not")
    sub.add_parser("stop", help="halt all input at once")
    sub.add_parser("takeover", help="the user said yes: input is theirs until resume")
    sub.add_parser("resume", help="accept input again; only when the user says so")
    sub.add_parser("controls", help="read the target's controls and text, without an image")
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

    a = sub.add_parser("act", help="send one action or a batch as the server's JSON")
    a.add_argument("--json", required=True, help="action object or object containing an actions array")
    a.add_argument("--from", dest="from_shot", help="send this saved shot's mapping to the server")

    args = p.parse_args(argv)
    client = BridgeClient(out=args.out)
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
            print(json.dumps(client.send("GET" if args.cmd == "control" else "POST",
                                         "/" + args.cmd)))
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
        selector = {"window": args.window} if args.window else {"title": args.title} if args.title else None
        if not selector:
            raise BridgeError("no target: pass --window, --title, or set BRIDGE_WINDOW")
        raising = {"raise": True, **({"task_id": args.task} if args.task else {})}
        if args.cmd == "controls":
            print(json.dumps(client.controls(selector)))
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
        elif args.cmd == "act":
            mapping = client.load_mapping(args.from_shot) if args.from_shot else None
            payload = build_payload(selector, json.loads(args.json), mapping, args.task)
            print(json.dumps(client.act(payload)))
        return 0
    except (BridgeError, ValueError) as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
