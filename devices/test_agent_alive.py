"""BRYES — AgentAlive tests, with real child processes and a temporary claims folder.

Run:  python devices/test_agent_alive.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from devices.agent_alive import AgentAlive, find_agent, process_birth  # noqa: E402


class Child:
    """A real process that lives until told to end."""

    def __enter__(self):
        self.process = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.pid = self.process.pid
        return self

    def end(self):
        if self.process.poll() is None:
            self.process.communicate(b"\n", timeout=20)

    def __exit__(self, *_):
        self.end()


def write(folder, name, pid, work, birth=None):
    path = Path(folder) / f"{name}.json"
    path.write_text(json.dumps({"client": "claude", "pid": pid, "producer": "mod", "work": work,
                                "birth": process_birth(pid) if birth is None else birth}),
                    encoding="utf-8")
    return path


def test_a_process_that_ends():
    with Child() as child:
        agent = AgentAlive(child.pid)
        assert agent.finished() is None and process_birth(child.pid)
        child.end()
        assert agent.finished() == "its process ended"
        # Held open, the ended process keeps its number, so no other program can get it.
        assert process_birth(child.pid) is None
        try:
            AgentAlive(child.pid)
        except ValueError as exc:
            assert "no process" in str(exc)
        else:
            raise AssertionError("an ended process was accepted")
        agent.close()
        agent.close()
    print("PASS: an agent counts as finished once its real process ended")


def test_a_claim_that_disappears():
    for work in ("s1", "session:s1", "handoff:s1"):
        with Child() as child, tempfile.TemporaryDirectory() as folder:
            agent = AgentAlive(child.pid, "s1", folder)
            write(folder, "other", child.pid, "another-session")
            assert agent.finished() is None, "never seen, so its absence says nothing"
            claim = write(folder, "mine", child.pid, work)
            assert agent.finished() is None
            claim.unlink()
            assert agent.finished() == "its activity claim ended", work
            agent.close()
    print("PASS: a claim counts as ended only after it was seen, and only the session's own")


def test_a_background_command_keeps_the_agent_working():
    with Child() as child, tempfile.TemporaryDirectory() as folder:
        agent = AgentAlive(child.pid, "s1", folder)
        session = write(folder, "session", child.pid, "session:s1")
        assert agent.finished() is None
        build = write(folder, "build", child.pid, "shell:42")
        session.unlink()
        assert agent.finished() is None, "an hour-long build is still work"
        build.unlink()
        write(folder, "elsewhere", os.getpid(), "shell:43")
        assert agent.finished() == "its activity claim ended"
        agent.close()
    print("PASS: a background command of the same process keeps the reservation")


def test_a_reused_process_number():
    with Child() as child, tempfile.TemporaryDirectory() as folder:
        agent = AgentAlive(child.pid, "s1", folder)
        # The same number with another start time: a claim left by an earlier process.
        stale = write(folder, "stale", child.pid, "s1", birth=process_birth(child.pid) - 1)
        assert agent.finished() is None
        stale.unlink()
        assert agent.finished() is None, "a stale claim must not count as seen"
        live = write(folder, "live", child.pid, "s1")
        assert agent.finished() is None
        live.unlink()
        write(folder, "stale", child.pid, "s1", birth=process_birth(child.pid) - 1)
        assert agent.finished() == "its activity claim ended", "nor keep the agent working"
        agent.close()
    print("PASS: a claim from an earlier process with the same number does not count")


def test_what_cannot_be_read_ends_nothing():
    with Child() as child, tempfile.TemporaryDirectory() as parent:
        folder = Path(parent) / "claims"
        agent = AgentAlive(child.pid, "s1", folder)
        assert agent.finished() is None, "no folder"
        folder.mkdir()
        claim = write(folder, "mine", child.pid, "s1")
        assert agent.finished() is None
        for text in ("", "{", "[]", "null", '{"pid": 1}',
                     '{"pid": "x", "birth": 1, "work": "s1"}',
                     f'{{"pid": {child.pid}, "birth": 1, "work": 5}}'):
            claim.write_text(text, encoding="utf-8")
            assert agent.finished() is None, text
        claim.unlink()
        folder.rmdir()
        assert agent.finished() is None, "the folder is gone, not the work"
        folder.mkdir()
        assert agent.finished() == "its activity claim ended"
        agent.close()

        without = AgentAlive(child.pid, "s1", None)
        assert without.finished() is None
        child.end()
        assert without.finished() == "its process ended"
        without.close()
    print("PASS: unreadable claims and a missing folder end nothing; the process still counts")


def test_finding_the_agent():
    me = os.getpid()
    tree = {me: (30, "python.exe"), 30: (20, "bash.exe"), 20: (10, "claude.exe"),
            10: (5, "claude.exe"), 5: (0, "explorer.exe")}
    births = {me: 90, 30: 80, 20: 70, 10: 60, 5: 50}
    assert find_agent(processes=lambda: tree, birth=births.get) == 20, "the nearest one"
    assert find_agent(("explorer.exe",), lambda: tree, births.get) == 5
    assert find_agent(("none.exe",), lambda: tree, births.get) is None
    births[20] = 85                              # the real parent ended; its number was reused
    assert find_agent(processes=lambda: tree, birth=births.get) is None
    births[20] = 80
    assert find_agent(processes=lambda: tree, birth=births.get) == 20, "started together"
    del births[30]
    assert find_agent(processes=lambda: tree, birth=births.get) is None, "ended meanwhile"

    # The real process list, seen from a real child of this process.
    child = subprocess.run(
        [sys.executable, "-c", "import sys; from devices.agent_alive import find_agent; "
         "print(find_agent((sys.argv[1],)))", Path(sys.executable).name.casefold()],
        cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True, timeout=60)
    assert child.stdout.strip().isdigit(), child
    print("PASS: the agent is found above the client, never through a reused number")


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"\nPASS: all {len(tests)} agent checks green")
