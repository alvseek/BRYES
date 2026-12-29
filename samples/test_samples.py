"""Tests for the practice cases: planting a fault, and the skill's small game. No browser.

    python samples/test_samples.py
"""
import io
import json
import re
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "skill")]

import game  # noqa: E402
import plant  # noqa: E402


def test_plant():
    assert set(plant.CASES) == {"skill", "layout"}
    with tempfile.TemporaryDirectory() as folder:
        for name, case in plant.CASES.items():
            right = (HERE / name / case.page).read_text(encoding="utf-8")
            for fault in (None, *case.faults):
                made = plant.plant(name, Path(folder, f"{name}-{fault}"), fault)
                assert sorted(p.name for p in made.iterdir()) == sorted(case.files)
                text = (made / case.page).read_text(encoding="utf-8")
                changed = [(a, b) for a, b in zip(right.splitlines(), text.splitlines(), strict=True)
                           if a != b]
                assert len(changed) == (1 if fault else 0), (name, fault, changed)
                for file in made.iterdir():
                    assert not re.search("(?i)\\b(fault|plant|bug)",
                                         file.read_text(encoding="utf-8")), file
        for argv, words in ((["skill", str(Path(folder, "skill-None"))], "exists"),
                            (["layout", str(Path(folder, "new")), "--fault", "flash"], "overlap")):
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                assert plant.main(argv) == 1 and words in err.getvalue(), err.getvalue()
        assert not Path(folder, "new").exists()
    print("PASS: each fault changes one line, and the copy does not give it away")


def test_game():
    with tempfile.TemporaryDirectory() as folder:
        made = plant.plant("skill", Path(folder, "copy"))
        server = game.server(made, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"

        def ask(path, data=None):
            with urllib.request.urlopen(base + path, data) as r:
                return r.read()

        try:
            assert b"<canvas" in ask("/") and b"<canvas" in ask("/?at=650")
            before = json.loads(ask("/state"))
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                assert game.main(["play", "--port", str(server.server_port)]) == 0
            assert "run 1" in out.getvalue() and json.loads(ask("/state"))["run"] == before["run"] + 1
            ask("/log", b"run 1: skill started")
            assert re.fullmatch(r"\d{4}-\S+\+00:00 run 1: skill started\n",
                                (made / "skill.log").read_text(encoding="utf-8"))
        finally:
            server.shutdown()
            server.server_close()
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            assert game.main(["play", "--port", str(server.server_port)]) == 1
        assert "does not answer" in err.getvalue()
    print("PASS: the game shows the page, plays on command and writes the log")


if __name__ == "__main__":
    test_plant()
    test_game()
    print("PASS: all sample tests green")
