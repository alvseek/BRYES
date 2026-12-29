"""The sample's "game": it shows the skill in a browser, plays it on command and writes a log.

    python game.py serve      # then open http://127.0.0.1:8321 and leave it visible
    python game.py play       # plays the skill once, in the open page

The log is `skill.log` in this folder, with times in UTC. The open page reloads by itself when
`skill.html` is saved.
"""
import argparse
import json
import sys
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 8321


def server(folder=HERE, port=PORT):
    page, log = folder / "skill.html", folder / "skill.log"
    state = {"run": 0}

    class Handler(BaseHTTPRequestHandler):
        def answer(self, body, kind="application/json", status=200):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split("?")[0] == "/":
                self.answer(page.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/state":
                now = {**state, "version": page.stat().st_mtime_ns}
                self.answer(json.dumps(now).encode())
            else:
                self.answer(b"{}", status=404)

        def do_POST(self):
            text = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
            if self.path == "/log":
                with log.open("a", encoding="utf-8", newline="\n") as file:
                    file.write(f"{datetime.now(UTC).isoformat(timespec='milliseconds')} {text}\n")
                self.answer(b"{}")
            elif self.path == "/play":
                state["run"] += 1
                self.answer(json.dumps(state).encode())
            else:
                self.answer(b"{}", status=404)

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="The sample skill's game")
    parser.add_argument("command", choices=("serve", "play"))
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    address = f"http://127.0.0.1:{args.port}"
    if args.command == "serve":
        print(f"Open {address} and leave it visible. Log: {HERE / 'skill.log'}")
        try:
            server(port=args.port).serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    try:
        with urllib.request.urlopen(urllib.request.Request(address + "/play", b""), timeout=5) as r:
            print(f"Playing run {json.loads(r.read())['run']}; it lasts 1.6 seconds")
    except OSError as exc:
        print(f"FAIL: the game does not answer at {address}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
