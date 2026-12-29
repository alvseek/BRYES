"""Tests for the screen worker's command, definition and result. No model, no server, no desktop.

    python workers/test_screen_worker.py
"""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "api")]

import approval  # noqa: E402
import bridge_client as bc  # noqa: E402
import screen_worker as sw  # noqa: E402

import screen  # noqa: E402


class FakeClient(bc.BridgeClient):
    """Answers like the Bridge, and records what was asked."""

    states, log = ["running"], []
    controls_answer = {"supported": True, "controls": []}

    def __init__(self, out=None):
        super().__init__("http://example.test", out)
        self.asked = FakeClient.log

    def _open(self, req):
        url, method = (req, "GET") if isinstance(req, str) else (req.full_url, req.get_method())
        path = url.removeprefix("http://example.test")
        self.asked.append((method, path))
        if path == "/control":
            state = self.states[min(self.asked.count(("GET", "/control")), len(self.states)) - 1]
            return io.BytesIO(json.dumps({"state": state}).encode())
        answer = io.BytesIO(json.dumps({"windows": [], **self.controls_answer}).encode())
        answer.headers = {}
        return answer


def run(*argv, main=screen.main):
    """(exit code, printed, complaint, requests)"""
    FakeClient.log = []
    with patch.object(bc, "BridgeClient", FakeClient), patch("time.sleep"), \
            patch("sys.stdout", new_callable=io.StringIO) as out, \
            patch("sys.stderr", new_callable=io.StringIO) as err:
        try:
            code = main(list(argv))
        except SystemExit as exc:
            code = exc.code
    asked = FakeClient.log
    if main is screen.main:
        assert asked[-1] == ("GET", "/control"), "every command ends by asking who has the PC"
        asked = asked[:-1]
    return code, out.getvalue(), err.getvalue(), asked


def test_commands():
    window = ["--window", "0x1"]
    with tempfile.TemporaryDirectory() as folder, patch.object(screen, "PICTURES", Path(folder)):
        for argv in (["windows"], ["control"], [*window, "controls", "--lines"],
                     [*window, "shot", "one"], [*window, "crop", "two", "0", "0", "5", "5"],
                     [*window, "act", "--json", '{"type":"key","key":"a"}'],
                     ["reserve", "me", "--pid", "5"], ["--task", "t", "release"],
                     ["profiles", "windows"], ["series-delete", "x"]):
            code, _, err, asked = run(*argv)
            assert asked and code == 0, (argv, code, err)
        for refused in (["resume"], ["takeover"], ["stop"], ["free"],
                        [*window, "locate", "a button"]):
            code, _, err, asked = run(*refused)
            assert code == 1 and "not for the screen worker" in err and not asked, (refused, err)
            assert run(*refused, main=bc.main)[3], "the plain client still has it"
        assert sorted(p.name for p in Path(folder).iterdir()) == [
            "one.json", "one.png", "two.json", "two.png"]
    print("PASS: the worker has the commands for looking and acting, and none that is the user's")


def form(submit="Submit", role="Button", **page):
    """A page with a field, a button and, scrolled away, another button."""
    return {"supported": True, "part": "page", "controls": [
        {"role": "Document", "name": "Form", "rect": [0, 100, 800, 600], "value": "https://x.test/"},
        {"role": "Edit", "name": "City", "rect": [10, 200, 200, 230]},
        {"role": role, "name": submit, "rect": [10, 300, 110, 340]},
        {"role": "Text", "name": submit, "rect": [40, 310, 80, 330]}], **page}


def act(*actions, approved=None, answer=None, more=()):
    """Run `act` as the worker would, with what the user approved. Returns (refusal, requests to act)."""
    env = {} if approved is None else {approval.VARIABLE: json.dumps(approved)}
    kept = {k: v for k, v in os.environ.items() if k != approval.VARIABLE}
    FakeClient.controls_answer = answer or form()
    try:
        with patch.dict(os.environ, {**kept, **env}, clear=True):
            code, _, err, asked = run("--window", "0x1", "act", *more, "--json",
                                      json.dumps({"actions": actions}))
        return (err if code else None), [path for _, path in asked if path == "/act"]
    finally:
        FakeClient.controls_answer = {"supported": True, "controls": []}


CLICK, ENTER = {"type": "click", "x": 50, "y": 320}, {"type": "key", "key": "enter"}
FIELD, TEXT = {"type": "click", "x": 50, "y": 210}, {"type": "type", "text": "Oslo"}


def test_no_irreversible_step_without_approval():
    for approved in (None, [], ["send the mail to Ana"][:0], ["delete the draft"]):
        err, sent = act(FIELD, TEXT, CLICK, approved=approved)
        assert "Submit" in err and "needs_approval" in err and not sent, (approved, err)
    assert act(FIELD, TEXT) == (None, ["/act"]), "filling in needs no approval"
    for approved in (["submit the form"], ["Submitting it"], ["send it"]):
        assert act(FIELD, TEXT, CLICK, approved=approved) == (None, ["/act"]), approved
    for name in ("Send", "Post", "Publish now", "Delete all", "Yes, delete", "Remove", "Kirim", "Hapus"):
        assert act(CLICK, answer=form(name))[0], name
    for name in ("Save", "Sent", "Next", "Reset zoom level to the default of this one page", "Sending options"):
        assert act(CLICK, answer=form(name))[0] is None, name
    assert act(CLICK, answer=form("Delete", role="Edit"))[0] is None, "a field is not a button"
    for name in ("Pay now", "Place your order", "Buy now", "Bayar"):
        err, sent = act(CLICK, answer=form(name), approved=[name, "submit", "delete"])
        assert "never pays" in err and not sent, name
    print("PASS: a button that hands over or destroys needs its own approval, and paying gets none")


def test_other_ways_to_press_it():
    for actions in ([FIELD, TEXT, ENTER], [{"type": "key", "key": "ctrl+Return"}],
                    [{"type": "type", "text": "Oslo\n"}]):
        err, sent = act(*actions)
        assert "Enter could press" in err and not sent, actions
        assert act(*actions, approved=["submit"])[0] is None
        assert act(*actions, answer=form("Next"))[0] is None
    err, sent = act({"type": "scroll", "x": 50, "y": 300}, CLICK, answer=form("Next"))
    assert "after a scroll" in err and not sent
    with tempfile.TemporaryDirectory() as folder, patch.object(screen, "PICTURES", Path(folder)):
        Path(folder, "half.json").write_text('{"scale": 0.5, "origin": [0, 0]}', encoding="utf-8")
        half = {"type": "click", "x": 25, "y": 160}
        assert "Submit" in act(half, more=("--from", "half"))[0], "a point measured on a picture"
        assert act({"type": "click", "x": 25, "y": 105}, more=("--from", "half"))[0] is None
    for bad in ({"type": "click"}, {"type": "click", "x": "1", "y": 2}):
        assert act(bad) == (None, ["/act"]), "the Bridge says what is wrong with a malformed action"
    print("PASS: Enter, a stale point and a point on a picture do not get around it")


def test_every_answer_says_when_the_user_has_the_pc():
    try:
        for state, words in (("user_took_over", "return \"stopped\""), ("stopped", "release"),
                             ("checking_with_user", "control --wait")):
            FakeClient.states = [state]
            for argv in (["windows"], ["--window", "0x1", "controls", "--lines"], ["shot"], ["resume"]):
                out = run(*argv)[1]
                assert out.splitlines()[-1].startswith(f"NOT RUNNING ({state})") and words in out, argv
        FakeClient.states = ["running"]
        assert "NOT RUNNING" not in run("windows")[1]
    finally:
        FakeClient.states = ["running"]
    print("PASS: every answer says at once when input is not accepted, a failed one too")


def test_options_behind_the_command():
    for argv in (["--task", "t", "--window", "0x1", "act"], ["act", "--window", "0x1", "--task", "t"],
                 ["--window", "0x1", "act", "--task", "t"]):
        seen = []
        with patch.object(FakeClient, "act", lambda _self, payload, to=seen: to.append(payload) or {}):
            assert run(*argv, "--json", '{"type":"key","key":"a"}')[0] == 0, argv
        assert seen == [{"type": "key", "key": "a", "window": "0x1", "task_id": "t"}], (argv, seen)
    print("PASS: the window and the reservation can stand before or behind the command")


def test_the_starter():
    text, warning = sw.request("Fill in the form and then submit it", "chrome")
    assert json.loads(text) == {"task": "Fill in the form and then submit it", "app": "chrome",
                                "approved_irreversible": []}
    assert "'submit'" in warning and "ask" in warning
    assert sw.request("Fill in the form and submit it", "chrome", None, ["submit the form"])[1] is None
    assert sw.request("Add two numbers", "calculator")[1] is None
    calls = []

    def runner(command, **options):
        calls.append((command, options))
        reply = json.dumps({"status": "done", "summary": "ok"})
        return subprocess.CompletedProcess(command, 0, f"ref-1\nref: ref-1\n{'-' * 60}\n{reply}\n", "")

    assert sw.start("P", ["submit it"], runner=runner) == ("ref-1", {"status": "done", "summary": "ok"})
    command, options = calls[0]
    assert command[:2] == ["einherjar", "spawn"] and command[-2:] == ["--prompt", "P"]
    assert options["cwd"] == sw.PICTURES and options["env"][approval.VARIABLE] == '["submit it"]'
    sw.start("P", ref="ref-1", runner=runner)
    assert calls[1][0][:3] == ["einherjar", "ask", "ref-1"]
    assert calls[1][1]["env"][approval.VARIABLE] == "[]", "an old approval is not kept"
    print("PASS: the starter passes on the approvals, and warns when the task asks for more")


def test_pictures_stay_in_one_folder():
    with tempfile.TemporaryDirectory() as folder, patch.object(screen, "PICTURES", Path(folder, "in")):
        window = ["--window", "0x1"]
        for argv in (["--out", folder, *window, "shot", "x"], ["--ou", folder, *window, "shot", "x"],
                     [*window, "shot", "../x"], [*window, "shot", "..\\x"],
                     [*window, "shot", folder + "/x"], [*window, "crop", "a/b", "0", "0", "5", "5"],
                     ["series-sheet", "id", "../x"], ["series-gif", "id", "../x"],
                     ["series-picture", "id", "1", "../x"],
                     [*window, "act", "--from", "../x", "--json", "{}"]):
            code, _, err, asked = run(*argv)
            assert code == 1 and not asked, (argv, code, err)
        assert not list(Path(folder).iterdir())
    print("PASS: the worker cannot save or read a picture outside its folder")


def test_short_control_lines():
    FakeClient.controls_answer = {"supported": True, "limit_reached": "count", "controls": [
        {"role": "Button", "name": "Save", "rect": [10, 20, 31, 40], "automation_id": "s"},
        {"role": "Edit", "name": "Name", "rect": [0, 0, 100, 50], "value": "two\nlines " + "x" * 300},
        {"role": "Text", "name": "", "rect": [0, 0, 10, 10]}]}
    try:
        code, out, _, _ = run("--window", "0x1", "controls", "--lines")
        lines = out.splitlines()
        assert code == 0 and lines[0] == 'Button "Save" at 20,30', lines
        assert lines[1].startswith('Edit "Name" at 50,25 = "two lines xxx') and len(lines[1]) < 250
        assert lines[2] == "There may be more: limit_reached=count" and len(lines) == 3, lines
        _, out, _, _ = run("--window", "0x1", "controls", "--lines", "--match", "SAVE")
        assert out.splitlines()[0] == 'Button "Save" at 20,30' and "Edit" not in out
        _, out, _, _ = run("--window", "0x1", "controls", "--lines", "--match", "none")
        assert "No control matches" in out, out
        FakeClient.controls_answer = form(limit_reached="time")
        FakeClient.controls_answer["controls"][1:1] = [
            {"role": "Text", "name": "City", "rect": [10, 180, 60, 198]},
            {"role": "Button", "name": "\ue700", "rect": [0, 0, 9, 9]},
            {"role": "CheckBox", "name": "Lunch", "rect": [10, 400, 30, 420], "checked": True},
            {"role": "RadioButton", "name": "Large", "rect": [10, 430, 30, 450], "checked": False},
            {"role": "Edit", "name": "Notes", "rect": [0, 560, 100, 700], "visible": [0, 560, 100, 600]},
            {"role": "Button", "name": "More", "rect": [0, 700, 100, 730], "out_of_view": True},
            {"role": "Button", "name": "Top", "rect": [0, 10, 100, 40], "out_of_view": True}]
        lines = run("--window", "0x1", "controls", "--lines")[1].splitlines()
        assert lines == ['Document "Form" at 400,350 = "https://x.test/"', 'Text "City" at 35,189',
                         'CheckBox "Lunch" at 20,410, checked', 'RadioButton "Large" at 20,440, not checked',
                         'Edit "Notes" at 50,580', 'Button "More" is out of view: scroll down',
                         'Button "Top" is out of view: scroll up', 'Edit "City" at 105,215',
                         'Button "Submit" at 60,320', "There may be more: limit_reached=time",
                         "Only the page is listed; --all adds the browser's own controls"], lines
        FakeClient.controls_answer = {"supported": False, "controls": []}
        assert "publishes no controls" in run("--window", "0x1", "controls", "--lines")[1]
    finally:
        FakeClient.controls_answer = {"supported": True, "controls": []}
    print("PASS: controls come as short lines with the point to click")


def test_any_character_can_be_shown():
    """The real command in its own process, with output to a pipe, as the worker gets it."""
    answer = json.dumps({"supported": True, "controls": [
        {"role": "Text", "name": "Next \u2192 \u4fdd\u5b58 \U0001f600", "rect": [0, 0, 2, 2]}]}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    env["BRIDGE_URL"] = f"http://127.0.0.1:{server.server_port}"
    try:
        for script, shown in ((HERE / "screen.py", "\u2192 \u4fdd\u5b58 \U0001f600"),
                              (HERE.parent / "api" / "bridge_client.py", "Next ")):
            done = subprocess.run([sys.executable, str(script), "--window", "0x1", "controls",
                                   "--lines"], env=env, capture_output=True)
            assert done.returncode == 0, done.stderr
            assert shown in done.stdout.decode("utf-8", "replace"), (script, done.stdout)
    finally:
        server.shutdown()
        server.server_close()
    print("PASS: a name with any character is shown and does not end the command")


def test_waiting_for_the_users_answer():
    try:
        FakeClient.states = ["checking_with_user", "checking_with_user", "running"]
        code, out, _, asked = run("control", "--wait")
        assert code == 0 and json.loads(out) == {"state": "running"} and len(asked) == 3, out
        FakeClient.states = ["user_took_over"]
        assert json.loads(run("control", "--wait")[1].splitlines()[0])["state"] == "user_took_over"
    finally:
        FakeClient.states = ["running"]
    print("PASS: control --wait ends when the question to the user is settled")


def test_definition():
    made = sw.definition("https://memory.example.test/mcp", python="C:/Py/python.exe",
                         root="C:/BRYES", pictures="C:/BRYES/artifacts/screen-worker")
    screen_rule, read_rule, *munnin = made["allowedTools"]
    assert screen_rule == "Bash(C:/Py/python.exe C:/BRYES/workers/screen.py *)", screen_rule
    assert read_rule == "Read(//c/BRYES/artifacts/screen-worker/**)", read_rule
    assert munnin == ["mcp__munnin__search_app_profiles", "mcp__munnin__read_app_profiles",
                      "mcp__munnin__add_app_lesson"]
    denied = made["disallowedTools"]
    assert "mcp__munnin__delete_app_lesson" in denied and not set(denied) & set(made["allowedTools"])
    assert all(rule.startswith("mcp__munnin__") for rule in denied)
    assert made["tools"] == ["Bash", "Read"]
    assert made["mcpServers"] == {"munnin": {"type": "http", "url": "https://memory.example.test/mcp"}}
    assert "C:/Py/python.exe C:/BRYES/workers/screen.py" in made["systemPrompt"]
    assert not re.search(r"\{[a-z]+\}", json.dumps(made)), "a placeholder was left"

    spaced = sw.definition(None, python="C:/My Py/python.exe", root="C:/B S", pictures="C:/B S/p")
    assert spaced["allowedTools"] == ['Bash("C:/My Py/python.exe" "C:/B S/workers/screen.py" *)',
                                      "Read(//c/B S/p/**)"], spaced["allowedTools"]
    assert not {"mcpServers", "disallowedTools"} & set(spaced)
    with tempfile.TemporaryDirectory() as folder, \
            patch("sys.stdout", new_callable=io.StringIO) as out:
        file = Path(folder, "sub", "w.json")
        assert sw.main(["define", "--output", str(file), "--munnin", "https://m.test/mcp"]) == 0
        assert json.loads(file.read_text(encoding="utf-8"))["mcpServers"]["munnin"]["url"]
        assert str(file) in out.getvalue()
    print("PASS: the definition fits this PC and allows exactly its command, pictures and tools")


def test_nothing_private_is_published():
    for file in (HERE / "screen-worker.json", *HERE.glob("*.md"), *HERE.glob("*.py"),
                 HERE.parent / "docs" / "procedures" / "operate-an-app.md"):
        text = file.read_text(encoding="utf-8")
        assert not re.search(r"(?i)C:[/\\]+(users|work)|lok\.quest", text.replace("(users|work)", "")
                             .replace("lok\\.quest", "")), file
    print("PASS: no path or address of one PC is in the published files")


def test_result():
    good = {"status": "done", "summary": "The sum is 5.", "evidence": "The display reads 5."}
    for text in (json.dumps(good), f"```json\n{json.dumps(good)}\n```", f"\n {json.dumps(good)}\n",
                 f"The PC is released.\n\n{json.dumps(good, indent=1)}"):
        assert sw.read_result(text) == good
    assert sw.read_result(json.dumps({**good, "question": "", "lesson": " "})) == good
    ask = {"status": "needs_approval", "summary": "x", "question": "Delete it?"}
    assert sw.read_result(json.dumps(ask)) == ask
    for bad in ("", "Done.", "[]", '{"status":"ok","summary":"x"}', '{"status":"done"}',
                '{"status":"needs_approval","summary":"x"}',
                '{"status":"needs_approval","summary":"x","question":""}', '{"status":"done","summary":"x","more":1}',
                '{"status":"done","summary":" "}'):
        try:
            sw.read_result(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")
    printed = f"ref: 1\nstatus: completed\n{'-' * 60}\n{json.dumps(good)}\n"
    with patch("sys.stdin", io.StringIO(printed)), patch("sys.stdout", new_callable=io.StringIO) as out:
        assert sw.main(["check"]) == 0
    assert json.loads(out.getvalue()) == good
    print("PASS: a result is checked by us, not trusted")


def test_the_procedure_is_short():
    text = (HERE.parent / "docs" / "procedures" / "operate-an-app.md").read_text(encoding="utf-8")
    assert len(text.split()) < 1000, len(text.split())
    print("PASS: the procedure that every step pays for stays short")


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"PASS: all {len(tests)} screen worker tests green")
