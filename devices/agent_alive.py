"""BRYES — AgentAlive: has the agent that reserved the input ended, or finished its work? (SP-3)

Two signs, and no timer:

- **Its process ended.** The process itself is held open, so Windows cannot give its number to
  another program and a new one can never be mistaken for it.
- **Its activity claim ended.** An activity tracker (Joro Awake is one) keeps a folder with one
  JSON file per piece of running work: `pid`, `birth` (the process start time) and `work`. The
  `work` that belongs to a session is `<session>`, `session:<session>` or `handoff:<session>`.
  `shell:<id>` names a background command but not its session, so any such command of the same
  process counts as this agent still working.

An absent claim means "finished" only after the session's claim has been seen: a tracker that is
not installed, or not running, must not end anything. What cannot be read counts as still working.
"""
import ctypes
import json
import os
import sys
from ctypes import wintypes
from pathlib import Path

_ACCESS = 0x1000 | 0x100000                 # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
_ENDED, _RUNNING = 0, 0x102                 # WAIT_OBJECT_0, WAIT_TIMEOUT
_NO_SUCH_PROCESS = 87                       # ERROR_INVALID_PARAMETER
AGENT_PROGRAMS = ("claude.exe", "opencode.exe")


class _ProcessEntry(ctypes.Structure):
    """PROCESSENTRY32W."""

    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD),
                ("threads", wintypes.DWORD), ("parent", wintypes.DWORD),
                ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                ("exe", wintypes.WCHAR * 260)]


if sys.platform == "win32":
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)      # private: own prototypes
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for _step in (_k32.Process32FirstW, _k32.Process32NextW):
        _step.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]


def _open(pid):
    """A handle to a running process, or None when there is none with that number."""
    handle = _k32.OpenProcess(_ACCESS, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == _NO_SUCH_PROCESS:
            return None
        raise ctypes.WinError(error)
    if _ended(handle):
        _k32.CloseHandle(handle)
        return None
    return handle


def _ended(handle):
    waited = _k32.WaitForSingleObject(handle, 0)
    if waited not in (_ENDED, _RUNNING):
        raise ctypes.WinError(ctypes.get_last_error())
    return waited == _ENDED


def process_birth(pid):
    """When this running process started (Windows' own count), or None when it does not run."""
    handle = _open(pid)
    if handle is None:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not _k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            raise ctypes.WinError(ctypes.get_last_error())
        return times[0].dwLowDateTime | times[0].dwHighDateTime << 32
    finally:
        _k32.CloseHandle(handle)


def _processes():
    """{pid: (parent pid, program name)} for everything running now."""
    snapshot = _k32.CreateToolhelp32Snapshot(2, 0)            # TH32CS_SNAPPROCESS
    if snapshot in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    found = {}
    try:
        entry = _ProcessEntry(size=ctypes.sizeof(_ProcessEntry))
        more = _k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            found[entry.pid] = (entry.parent, entry.exe.casefold())
            more = _k32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snapshot)
    return found


def find_agent(programs=AGENT_PROGRAMS, processes=_processes, birth=process_birth):
    """The nearest agent program above this process, or None.

    A parent is recorded by number only, and that number may belong to a younger, unrelated
    program by now. A real parent is never younger than its child, so the walk stops there.
    """
    running = processes()
    pid = os.getpid()
    started = birth(pid)
    while pid in running:
        pid = running[pid][0]
        try:
            parent_started = birth(pid) if pid in running else None
        except OSError:
            return None                         # a protected process: nothing of ours is above it
        if parent_started is None or parent_started > started:
            return None
        if running[pid][1] in programs:
            return pid
        started = parent_started
    return None


class AgentAlive:
    """Watches one agent. `claims` is the tracker's folder; without it only the process counts."""

    def __init__(self, pid, session=None, claims=None):
        try:
            self._handle = _open(pid)
        except OSError as exc:
            raise ValueError(f"process {pid} cannot be watched: {exc}") from exc
        if self._handle is None:
            raise ValueError(f"no process {pid} is running")
        self._pid = pid
        self._works = {session, f"session:{session}", f"handoff:{session}"}
        self._claims = Path(claims) if claims and session else None
        self._claim_seen = False

    def finished(self):
        """Why the agent no longer needs the input, or None while it may."""
        if _ended(self._handle):
            return "its process ended"
        if self._claims:
            claimed = self._claimed()
            if claimed == "session":
                self._claim_seen = True
            elif claimed is None and self._claim_seen:
                return "its activity claim ended"
        return None

    def close(self):
        if self._handle:
            _k32.CloseHandle(self._handle)
            self._handle = None

    def _claimed(self):
        """"session" for a claim of this session, "maybe" for a sign of other work, or None."""
        found = None
        try:
            paths = [path for path in self._claims.iterdir() if path.suffix == ".json"]
        except OSError:
            return "maybe"
        for path in paths:
            try:
                claim = json.loads(path.read_text(encoding="utf-8"))
                pid, birth, work = claim["pid"], claim["birth"], claim["work"]
                ours = work in self._works
                if not ours and not (pid == self._pid and work.startswith("shell:")):
                    continue
                if process_birth(pid) != birth:
                    continue                    # left behind by a process that ended
            except (OSError, ValueError, KeyError, TypeError, AttributeError,
                    ctypes.ArgumentError):
                found = "maybe"                 # being replaced, or not a claim we understand
                continue
            if ours:
                return "session"
            found = "maybe"
        return found
