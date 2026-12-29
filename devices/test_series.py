"""Model-free tests for picture series (devices/series.py). No screen: every picture is made here.

    python devices/test_series.py
"""
import io
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from devices import series as s  # noqa: E402

RECT, FRAME = (100, 50, 260, 140), (1920, 1080)          # 160 x 90
COLORS = [(250, 0, 0), (0, 250, 0), (0, 0, 250), (250, 250, 0), (0, 250, 250)]


def wait_until(ready, seconds=10):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.005)


def painter(before=lambda: None):
    """A grab whose pictures have one colour each, in the order of COLORS."""
    taken = []

    def grab(rect):
        before()
        taken.append(rect)
        return Image.new("RGB", (rect[2] - rect[0], rect[3] - rect[1]),
                         COLORS[(len(taken) - 1) % len(COLORS)])

    return grab, taken


def refused(call, error):
    try:
        call()
    except error as exc:
        return str(exc)
    raise AssertionError(f"no {error.__name__}")


def test_plan():
    p = s.plan((0, 0, 1920, 1080), FRAME, 5)
    assert (p.per_second, p.size, p.count, p.columns) == (5, (384, 216), 25, 5)
    assert s.plan((0, 0, 100, 1000), FRAME, 1).size == (22, 216)         # proportions are kept
    assert s.plan(RECT, FRAME, 1).size == (160, 90)                      # and nothing is enlarged
    assert s.plan(RECT, FRAME, 0.01).count == 1
    for bad in ({"seconds": 0}, {"seconds": 61}, {"seconds": 1, "per_second": 0},
                {"seconds": 1, "per_second": 21}, {"seconds": 1, "size": (8, 200)},
                {"seconds": 1, "size": (200, 2000)}):
        refused(lambda bad=bad: s.plan(RECT, FRAME, **bad), ValueError)
    assert "too large" in refused(lambda: s.plan((0, 0, 1920, 1080), FRAME, 60), ValueError)
    print("PASS: a plan keeps proportions and refuses what is too long, too fast or too large")


def test_sheet_and_pictures(store):
    grab, taken = painter()
    one = store.start(s.plan(RECT, FRAME, 0.5, 10, (32, 32)), grab, lambda: True)
    wait_until(lambda: not one.running)
    info = one.info()
    assert info["state"] == "done" and "ended_early" not in info, info
    assert taken == [RECT] * 5 and info["size"] == [32, 18] and info["columns"] == 3
    assert [p["number"] for p in info["pictures"]] == [1, 2, 3, 4, 5]
    seconds = [p["seconds"] for p in info["pictures"]]
    # A wait on Windows can end up to one timer tick, 16 ms, early.
    assert all(at >= n / 10 - 0.016 for n, at in enumerate(seconds)), seconds
    assert info["reached_per_second"] == round(4 / (one.times[-1] - one.times[0]), 2)
    sheet = Image.open(io.BytesIO(one.sheet()))
    assert sheet.size == (96, 36)
    for n, color in enumerate(COLORS):
        assert sheet.getpixel((n % 3 * 32 + 16, n // 3 * 18 + 9)) == color, n
        full = Image.open(io.BytesIO(one.picture(n + 1)))
        assert full.size == (160, 90) and full.getpixel((5, 5)) == color
    assert one.picture(0) is None and one.picture(6) is None
    print("PASS: the sheet holds the pictures in reading order, and each is kept at full size")


def test_a_slow_computer_skips(store):
    clock = [0.0]

    def tick():
        clock[0] += 0.35

    grab, taken = painter(tick)
    with patch.object(s.Series, "__init__", lambda self, *a, _init=s.Series.__init__:
                      _init(self, *a, clock=lambda: clock[0])):
        one = store.start(s.plan(RECT, FRAME, 1, 10), grab, lambda: True)
        wait_until(lambda: not one.running)
    assert len(taken) == 3 and one.info()["reached_per_second"] == 2.86, one.info()
    print("PASS: a slow computer takes fewer pictures, not a longer series, and the rate says so")


def test_ends_early(store):
    grab, _ = painter()
    looks = iter([True, True, False])
    moved = store.start(s.plan(RECT, FRAME, 1, 20), grab, lambda: next(looks))
    wait_until(lambda: not moved.running)
    assert "moved" in moved.info()["ended_early"] and len(moved.times) == 2
    assert Image.open(io.BytesIO(moved.sheet())).size == (320, 90)

    def broken(_rect):
        raise OSError("private detail")

    with patch.object(s.log, "exception"):
        failed = store.start(s.plan(RECT, FRAME, 1), broken, lambda: True)
        wait_until(lambda: not failed.running)
    assert "could not" in failed.ended_early and "private" not in failed.ended_early
    assert failed.sheet() is None

    with patch.object(s, "MAX_DISK", s.MAX_DISK - store._room() + 1):
        full = store.start(s.plan(RECT, FRAME, 1, 20), grab, lambda: True)
        wait_until(lambda: not full.running)
        # Pictures still being stored are not counted yet, so a few more may follow the last one.
        assert "disk" in full.ended_early and 1 <= len(full.times) <= s.MAX_WAITING
        assert "delete one" in refused(
            lambda: store.start(s.plan(RECT, FRAME, 1), grab, lambda: True), s.SeriesRefused)
        assert store.delete(moved.id)
        again = store.start(s.plan(RECT, FRAME, 0.1), grab, lambda: True)
        wait_until(lambda: not again.running)
    print("PASS: a moved window, a failed grab and a full disk budget end a series and say why")


def test_order_when_storing_is_slow(store):
    """The first picture takes longest to store; the third cannot be stored at all."""
    grab, taken = painter()
    save, first_done = s.Series._save, threading.Event()

    def uneven(self, number, picture):
        if number == 1:
            assert first_done.wait(5)
        if number == 3:
            raise OSError("private detail")
        return save(self, number, picture)

    with patch.object(s.Series, "_save", uneven), patch.object(s.log, "exception"):
        one = store.start(s.plan(RECT, FRAME, 1, 20), grab, lambda: True)
        wait_until(lambda: len(taken) == s.MAX_WAITING)
        time.sleep(0.2)
        assert len(taken) == s.MAX_WAITING and one.times == []       # it waits, memory is bounded
        first_done.set()
        wait_until(lambda: not one.running)
    assert len(one.times) == 2 and "stored" in one.ended_early, one.info()
    sheet = Image.open(io.BytesIO(one.sheet()))
    assert [sheet.getpixel((x, 40)) for x in (80, 240)] == COLORS[:2]
    assert one.picture(2) and one.picture(4) is None
    print("PASS: pictures stay in order while they are stored, and end before one that failed")


def gif_frames(data):
    """[(milliseconds, colour of the middle)] of a GIF, and whether it loops for ever."""
    frames = []
    with Image.open(io.BytesIO(data)) as gif:
        loops = gif.info.get("loop") == 0
        for index in range(getattr(gif, "n_frames", 1)):
            gif.seek(index)
            pixel = gif.convert("RGB").getpixel((gif.width // 2, gif.height // 2))
            frames.append((gif.info["duration"], pixel))
        return frames, loops, gif.size


def close_to(pixel, color):
    return all(abs(a - b) <= 20 for a, b in zip(pixel, color, strict=True))


def test_gif(store):
    grab, _ = painter()
    one = store.start(s.plan(RECT, FRAME, 0.5, 10), grab, lambda: True)
    assert one.gif() is None                              # still running
    wait_until(lambda: not one.running)
    # The third picture came late and the fourth right after it. The GIF keeps those moments.
    one.times[:] = [0.004, 0.1, 0.354, 0.36, 0.4]
    frames, loops, size = gif_frames(one.gif(80))
    assert loops and size == (80, 45)
    assert [ms for ms, _ in frames] == [100, 250, 20, 30, 100], frames      # together 0.5 seconds
    assert all(close_to(pixel, color) for (_, pixel), color in zip(frames, COLORS, strict=True)), \
        frames
    assert gif_frames(one.gif())[2] == (160, 90)          # the default does not enlarge
    for width in (63, 1921):
        assert "width" in refused(lambda width=width: one.gif(width), ValueError)
    with patch.object(s, "MAX_GIF_PIXELS", 5 * 160 * 90 - 1):
        assert "smaller width" in refused(one.gif, ValueError)
        assert one.gif(100)
    with patch.object(s, "MAX_GIF_BYTES", 500):
        assert "larger than" in refused(one.gif, ValueError)

    still = store.start(s.plan(RECT, FRAME, 0.4, 10), lambda _: Image.new("RGB", (160, 90), (9, 9, 9)),
                        lambda: True)
    wait_until(lambda: not still.running)
    still.times[:] = [0, 0.1, 0.2, 0.3][:len(still.times)]
    assert sum(ms for ms, _ in gif_frames(still.gif())[0]) == 100 * len(still.times)

    looks = iter([True, True, False])
    cut = store.start(s.plan(RECT, FRAME, 1, 20), grab, lambda: next(looks))
    wait_until(lambda: not cut.running)
    assert cut.ended_early and len(gif_frames(cut.gif())[0]) == 2
    looks = iter([True, False])
    single = store.start(s.plan(RECT, FRAME, 1, 20), grab, lambda: next(looks))
    wait_until(lambda: not single.running)
    assert len(gif_frames(single.gif())[0]) == 1
    print("PASS: a GIF keeps order, colours and real times, loops, and refuses to become huge")


def test_deleting_during_a_gif(store):
    grab, _ = painter()
    one = store.start(s.plan(RECT, FRAME, 0.5, 10), grab, lambda: True)
    wait_until(lambda: not one.running)
    entered, release, answer = threading.Event(), threading.Event(), []
    opened = Image.open

    def slow(file):
        entered.set()
        assert release.wait(5)
        return opened(file)

    with patch.object(s.Image, "open", slow):
        maker = threading.Thread(target=lambda: answer.append(refused(one.gif, s.SeriesDeleted)))
        maker.start()
        assert entered.wait(5)
        assert store.get(one.id) is one and one.info()["state"] == "done"      # nothing waits
        remover = threading.Thread(target=lambda: answer.append(store.delete(one.id)))
        remover.start()
        wait_until(one._cancel.is_set)
        assert one.folder.exists()
        release.set()
        maker.join(5)
        remover.join(5)
    assert True in answer and "the series was deleted" in answer and not one.folder.exists()
    print("PASS: deleting a series ends the GIF being made from it, then removes the pictures")


def test_one_at_a_time_and_delete(store):
    entered, release = threading.Event(), threading.Event()

    def held():
        entered.set()
        assert release.wait(5)

    grab, _ = painter(held)
    one = store.start(s.plan(RECT, FRAME, 60, 1), grab, lambda: True)
    assert entered.wait(5) and one.info()["state"] == "running" and one.sheet() is None
    assert "still running" in refused(
        lambda: store.start(s.plan(RECT, FRAME, 1), grab, lambda: True), s.SeriesRefused)
    release.set()
    wait_until(lambda: one.times)
    begun = time.monotonic()
    assert one.running and store.delete(one.id) and time.monotonic() - begun < 5
    assert not one.folder.exists() and store.get(one.id) is None and not store.delete(one.id)
    print("PASS: one series runs at a time, and deleting it ends it and removes its pictures")


def test_nothing_is_left_behind():
    with tempfile.TemporaryDirectory() as parent:
        grab, _ = painter()
        dead = Path(parent) / "run-dead"
        dead.mkdir()
        (dead / "lock").touch()
        (dead / "1.png").write_bytes(b"old")
        alive, other = s.SeriesStore(parent), s.SeriesStore(parent)
        first = alive.start(s.plan(RECT, FRAME, 0.1), grab, lambda: True)
        assert not dead.exists()
        second = other.start(s.plan(RECT, FRAME, 60), grab, lambda: True)
        assert first.folder.exists(), "a living process lost its pictures"
        alive.close()
        other.close()                                    # also while its series runs
        assert not second.running and list(Path(parent).iterdir()) == []
    print("PASS: a closed store leaves nothing, and a killed one is cleaned up by the next")


if __name__ == "__main__":
    test_plan()
    with tempfile.TemporaryDirectory() as folder:
        kept = s.SeriesStore(folder)
        try:
            test_sheet_and_pictures(kept)
            test_a_slow_computer_skips(kept)
            test_ends_early(kept)
            test_order_when_storing_is_slow(kept)
            test_gif(kept)
            test_deleting_during_a_gif(kept)
            test_one_at_a_time_and_delete(kept)
        finally:
            kept.close()
    test_nothing_is_left_behind()
    print("PASS: all series tests green")
