"""BRYES -- a series of pictures of one area, taken while something plays (SP-4).

A series runs on its own thread and only looks: it sends no input and knows nothing of the action
lock or of who holds the hands, so an agent can press a button and watch what follows.

The small pictures go onto one sheet, in reading order. Every picture is also kept at full size, on
disk, until its series is deleted or the process ends, and a finished series can be made into a GIF
from those. Nothing here calls Windows: `grab` and `still_there` come from outside.
"""
import atexit
import io
import logging
import math
import shutil
import tempfile
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from paths import ARTIFACTS

PER_SECOND = 5.0
SIZE = (384, 216)

MAX_PER_SECOND = 20.0        # about what a screen grab reaches
MAX_SECONDS = 60.0
MIN_SIDE, MAX_SIDE = 16, 1920
MAX_SHEET_PIXELS = 16_000_000
MAX_DISK = 1024 ** 3         # for the full-size pictures of all kept series together
SAVERS = 3                   # threads that store pictures
MAX_WAITING = 6              # pictures in memory that are not stored yet

GIF_WIDTH = 640
MIN_GIF_WIDTH, MAX_GIF_WIDTH = 64, 1920
MAX_GIF_PIXELS = 150_000_000     # all pictures together: about 20 seconds of work
MAX_GIF_BYTES = 50_000_000

log = logging.getLogger(__name__)


class SeriesRefused(RuntimeError):
    """A series cannot start now, though the request itself is fine."""


class SeriesDeleted(RuntimeError):
    """The series was deleted while its GIF was being made."""


class _Limited(io.BytesIO):
    """The file a GIF is written to, which refuses to grow past the limit."""

    def write(self, data):
        if self.tell() + len(data) > MAX_GIF_BYTES:
            raise ValueError(f"the GIF would be larger than {MAX_GIF_BYTES // 1_000_000} MB; "
                             "ask for a smaller width")
        return super().write(data)


@dataclass(frozen=True)
class Plan:
    """What was asked for. `size` is what one picture on the sheet really measures."""

    rect: tuple
    frame: tuple
    per_second: float
    seconds: float
    size: tuple
    count: int
    columns: int


def plan(rect, frame, seconds, per_second=PER_SECOND, size=SIZE):
    """The checked plan for a series; ValueError says which limit it breaks.

    `rect` is measured in a frame of `frame` pixels. A picture is shrunk to fit inside `size` with
    its proportions kept, and never enlarged.
    """
    if not 0 < per_second <= MAX_PER_SECOND:
        raise ValueError(f"per_second must be above 0 and at most {MAX_PER_SECOND:g}")
    if not 0 < seconds <= MAX_SECONDS:
        raise ValueError(f"seconds must be above 0 and at most {MAX_SECONDS:g}")
    if not all(MIN_SIDE <= side <= MAX_SIDE for side in size):
        raise ValueError(f"size must be between {MIN_SIDE} and {MAX_SIDE} on each side")
    width, height = rect[2] - rect[0], rect[3] - rect[1]
    scale = min(size[0] / width, size[1] / height, 1)
    small = (max(1, round(width * scale)), max(1, round(height * scale)))
    count = max(1, round(per_second * seconds))
    columns = math.ceil(math.sqrt(count))
    if columns * small[0] * math.ceil(count / columns) * small[1] > MAX_SHEET_PIXELS:
        raise ValueError(f"{count} pictures of {small[0]}x{small[1]} make too large a sheet; "
                         "ask for fewer or smaller ones")
    return Plan(tuple(rect), tuple(frame), per_second, seconds, small, count, columns)


class Series:
    """One series. It starts at once and is safe to read from any thread while it runs."""

    def __init__(self, folder, plan, grab, still_there, room, clock=time.monotonic):
        """`grab(rect)` gives a PIL image, and `room()` the bytes this process may still store."""
        self.id = folder.name
        self.folder = folder
        self.plan = plan
        self.bytes = 0
        self.running = True
        self.ended_early = None
        self.times = []                       # seconds after `started_at`, one per picture
        self._grab, self._still_there, self._room = grab, still_there, room
        self._clock = clock
        self._cancel = threading.Event()
        self._making = threading.Lock()       # held while a GIF reads the pictures
        self._waiting = deque()               # (time, its saving) of pictures not counted yet
        self._free = threading.Semaphore(MAX_WAITING)
        self._order = threading.Lock()
        self._broken = False                  # one could not be stored: count none after it
        self.started_at = datetime.now(UTC)
        self._start = clock()
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"series-{self.id}")
        self._thread.start()

    def _run(self):
        try:
            sheet = self._take()
            if self.times and not self._cancel.is_set():
                rows = math.ceil(len(self.times) / self.plan.columns)
                width = min(len(self.times), self.plan.columns) * self.plan.size[0]
                sheet.crop((0, 0, width, rows * self.plan.size[1])).save(self.folder / "sheet.png")
        except Exception:                     # nobody is there to catch it, so it must be told
            log.exception("a picture series failed")
            self.ended_early = "a picture could not be taken or stored"
        finally:
            self.running = False

    def _take(self):
        """Take the pictures here and store them on helper threads: storing one takes about as long
        as taking it, and one after the other would halve the rate."""
        plan = self.plan
        sheet = Image.new("RGB", (plan.columns * plan.size[0],
                                  math.ceil(plan.count / plan.columns) * plan.size[1]))
        slot = number = 0
        with ThreadPoolExecutor(SAVERS, thread_name_prefix=f"save-{self.id}") as savers:
            while slot < plan.count:
                due = self._start + slot / plan.per_second - self._clock()
                if self._cancel.wait(max(0, due)) or self.ended_early:
                    break
                if not self._still_there():
                    self.ended_early = "the window moved, closed or was minimised"
                    break
                if self._room() <= 0:
                    self.ended_early = "the disk space for series is used up"
                    break
                self._free.acquire()          # so waiting pictures cannot fill the memory
                at = self._clock() - self._start
                try:
                    picture = self._grab(plan.rect)
                except Exception:
                    self._failed()
                    break
                number += 1
                saving = savers.submit(self._save, number, picture)
                self._waiting.append((at, saving))
                saving.add_done_callback(lambda _: self._publish(sheet))
                # A computer that cannot keep up skips pictures; the series never lasts longer.
                slot = max(slot + 1, math.floor((self._clock() - self._start) * plan.per_second))
        return sheet

    def _failed(self):
        log.exception("a picture of a series failed")
        self.ended_early = "a picture could not be taken or stored"

    def _save(self, number, picture):
        """Store one picture; gives its bytes on disk and its small version for the sheet."""
        picture = picture.convert("RGB")
        file = self._file(number)
        picture.save(file, compress_level=1)  # twice as fast, half as large again
        return file.stat().st_size, picture.resize(self.plan.size, Image.LANCZOS, reducing_gap=2)

    def _publish(self, sheet):
        """Count the stored pictures, in the order they were taken and none after a failed one."""
        width, height = self.plan.size
        with self._order:
            while self._waiting and self._waiting[0][1].done():
                at, saving = self._waiting.popleft()
                self._free.release()
                if self._broken:
                    continue
                try:
                    size, small = saving.result()
                except Exception:
                    self._broken = True
                    self._failed()
                    continue
                row, column = divmod(len(self.times), self.plan.columns)
                sheet.paste(small, (column * width, row * height))
                self.bytes += size
                self.times.append(at)

    def _file(self, number):
        return self.folder / f"{number}.png"

    def info(self):
        """Everything but the pictures. `reached_per_second` is the rate the computer managed."""
        running, times = self.running, list(self.times)       # in this order: done means complete
        out = {"id": self.id, "state": "running" if running else "done",
               "started_at": self.started_at.isoformat(), "rect": list(self.plan.rect),
               "seconds": self.plan.seconds, "per_second": self.plan.per_second,
               "size": list(self.plan.size), "columns": self.plan.columns,
               "pictures": [{"number": number, "seconds": round(at, 3)}
                            for number, at in enumerate(times, 1)]}
        if len(times) > 1:
            out["reached_per_second"] = round((len(times) - 1) / (times[-1] - times[0]), 2)
        if self.ended_early:
            out["ended_early"] = self.ended_early
        return out

    def sheet(self):
        """The sheet as PNG bytes, or None while it runs or when it holds no picture."""
        return self._read(self.folder / "sheet.png") if not self.running else None

    def picture(self, number):
        """One picture at full size as PNG bytes, or None when there is none."""
        return self._read(self._file(number)) if 1 <= number <= len(self.times) else None

    def gif(self, width=GIF_WIDTH):
        """The finished series as GIF bytes, or None while it runs or when it holds no picture.

        It loops, and each picture stays until the time the next one was really taken. `width` is
        the largest width: nothing is enlarged. ValueError says which limit was broken, and
        SeriesDeleted that the pictures went away meanwhile.
        """
        if not MIN_GIF_WIDTH <= width <= MAX_GIF_WIDTH:
            raise ValueError(f"width must be between {MIN_GIF_WIDTH} and {MAX_GIF_WIDTH}")
        if self.running or not self.times:
            return None
        x1, y1, x2, y2 = self.plan.rect
        width = min(width, x2 - x1)
        size = (width, max(1, round((y2 - y1) * width / (x2 - x1))))
        if len(self.times) * size[0] * size[1] > MAX_GIF_PIXELS:
            raise ValueError(f"{len(self.times)} pictures of {size[0]}x{size[1]} are too much for "
                             "one GIF; ask for a smaller width")
        with self._making:
            pictures = self._gif_pictures(size)
            out = _Limited()
            next(pictures).save(out, "GIF", save_all=True, append_images=pictures, loop=0,
                                duration=self._gif_durations())
            return out.getvalue()

    def _gif_pictures(self, size):
        for number in range(1, len(self.times) + 1):
            if self._cancel.is_set():
                raise SeriesDeleted("the series was deleted")
            with Image.open(self._file(number)) as picture:
                small = picture.resize(size, Image.LANCZOS, reducing_gap=2)
            # Every picture gets its own colours, so a short flash keeps them. The finer methods
            # take five times as long, and their files are larger.
            yield small.quantize(256, Image.Quantize.FASTOCTREE)

    def _gif_durations(self):
        """Milliseconds for each picture. A GIF counts in hundredths of a second, and viewers slow
        down anything under two of them; rounding the moments keeps the whole length right."""
        ends = [*self.times[1:], self.times[-1] + 1 / self.plan.per_second]
        durations, shown = [], round(self.times[0] * 100)
        for end in ends:
            stay = max(2, round(end * 100) - shown)
            shown += stay
            durations.append(stay * 10)
        return durations

    @staticmethod
    def _read(file):
        try:
            return file.read_bytes()
        except FileNotFoundError:
            return None

    def stop(self):
        """End it now, and wait until nothing uses its files any more."""
        self._cancel.set()
        self._thread.join()
        with self._making:
            pass


class SeriesStore:
    """The kept series of one process, one of them running at most. Nothing outlives the process.

    The folder of a process that was killed is removed by the next one: `lock` is held open while
    its process lives, and Windows refuses to delete an open file.
    """

    def __init__(self, parent=ARTIFACTS / "series"):
        self._parent = Path(parent)
        self._folder = self._held = None
        self._series = {}
        self._lock = threading.Lock()

    def start(self, plan, grab, still_there):
        with self._lock:
            if any(series.running for series in self._series.values()):
                raise SeriesRefused("another series is still running")
            if self._room() <= 0:
                raise SeriesRefused("the kept series use all the disk space there is for them; "
                                    "delete one first")
            if self._folder is None:
                self._open()
            folder = self._folder / uuid.uuid4().hex[:12]
            folder.mkdir()
            series = Series(folder, plan, grab, still_there, self._room)
            self._series[series.id] = series
            return series

    def get(self, series_id):
        return self._series.get(series_id)

    def delete(self, series_id):
        """Remove a series and its pictures, also while it runs. False when there is none."""
        with self._lock:
            series = self._series.get(series_id)
            if series is None:
                return False
            series.stop()
            shutil.rmtree(series.folder)
            del self._series[series_id]
            return True

    def close(self):
        """Remove everything this process kept."""
        with self._lock:
            for series in self._series.values():
                series.stop()
            self._series.clear()
            if self._folder is not None:
                self._held.close()
                shutil.rmtree(self._folder, ignore_errors=True)
                self._folder = self._held = None
        atexit.unregister(self.close)

    def _room(self):
        return MAX_DISK - sum(series.bytes for series in list(self._series.values()))

    def _open(self):
        self._parent.mkdir(parents=True, exist_ok=True)
        for old in self._parent.glob("run-*"):
            try:
                (old / "lock").unlink(missing_ok=True)
            except PermissionError:
                continue                      # its process is alive
            shutil.rmtree(old, ignore_errors=True)
        self._folder = Path(tempfile.mkdtemp(prefix="run-", dir=self._parent))
        self._held = open(self._folder / "lock", "w")  # noqa: SIM115 -- held until close()
        atexit.register(self.close)
