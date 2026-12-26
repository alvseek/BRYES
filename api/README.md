# api/ — BRYES Task-Invocation API (ADR-008) — obsolete

> **Obsolete since 2026-12-26.** This was a prototype and gets no new work. It does **not** obey the
> stop, the takeover or the reservation of the [Windows Bridge](README-Bridge.md), so do not run it with
> `device: "windows"` on a desktop somebody is using. To drive Windows, use the Bridge
> ([ADR-010](../docs/adr/2026-12-26-shared-desktop-control.md)).

Give BRYES a task over HTTP instead of editing and running a Python script. A thin
**host-side** wrapper over the native `run()` loop ([agent/loop.py](../agent/loop.py)) —
the coarse "hand off a whole goal" path where BRYES's own brain drives. Step 0 toward
the MCP / loop-as-a-service direction ([docs/architecture/modularity-target.mmd](../docs/architecture/modularity-target.mmd));
an MCP adapter wraps this API later.

Distinct from [screen/server/](../screen/server/) — that's the *container's body API*
(screenshot / action / exec); this is the *host-side task API*.

## Run

```
python api/server.py        # -> http://127.0.0.1:8100  (localhost only, no auth)
```

## Endpoints

- `POST /tasks {goal, device?, profile?, max_steps?}` -> `202 {task_id, status:"pending"}`
  - `device`: a body name (`android` / `linux`), or omit -> ADR-006 embodiment auto-select
  - `profile`: a profile path or list (e.g. `android/whatsapp`)
  - `409 {error:"busy", active_task_id}` if a task is already running (single-flight)
  - `400` if `goal` is missing / empty
- `GET /tasks/<task_id>` -> `200 {task_id, status, steps, result, error}` (or `404`)
  - `status`: `pending` -> `running` -> `done` | `failed`
  - `result` includes the run's CONFIRMED FINDINGS ledger (the task's banked conclusions)
- `GET /health` -> `200 {ok:true}`

## Design (ADR-008)

- **Async** — each task runs `run()` in a background daemon thread, so `POST` returns
  immediately and the caller polls `GET`. A whole task is minutes.
- **Single-flight** — one task at a time (BRYES drives one device per run); the
  `JobManager` enforces it with a lock (a 2nd submit -> `409`).
- **In-memory** job store — a running task's live device session dies with the process anyway.
- The `JobManager`'s `runner` is **injectable** (defaults to `run`), so the tests verify the
  lifecycle + routes **model-free** with a stub.

## Files

- `jobs.py` — `JobManager`, `Job`, `BusyError`
- `server.py` — Flask app factory (`create_app`) + the 3 routes
- `test_jobs.py` — model-free JobManager lifecycle test
- `test_server.py` — model-free Flask route test (`test_client` + stub runner)

## Visual Bridge

For individual screenshot, locate, and input operations controlled by an outside caller,
see [README-Bridge.md](README-Bridge.md).
