# AGENTS.md

Guidance for AI agents working in the **BRYES** repo (Brain-Eyes — a vision-based
computer-use agent: screenshot → decide → click).

## House rules
- **Never commit `.env`** — it holds `OPENROUTER_API_KEY`. Only `.env.example` is tracked.
- **No emoji in Python that prints to the console** — Windows `cp1252` can't encode them and
  the script crashes on the `print`. Use ASCII markers (`PASS:` / `FAIL:` / `WARN:`).
  See [docs/standards/python-conventions.md](docs/standards/python-conventions.md).
- **Prove each piece live before chaining** — this project is built empirically, phase by
  phase from `roadmap.md`.

## Procedures

These project procedures live in `docs/procedures/`. The first three are also served as skills:

- **[Make a lesson](docs/procedures/make-a-lesson.md)** (`/make-lesson`) — build a teaching page
  from real screenshots (`capture.py` + `lesson.py`, output under `lessons/`).
- **[Drive the desktop](docs/procedures/drive-the-desktop.md)** (`/drive-desktop`) — operate a real
  Windows application through the host body, which needs `BRYES_ALLOW_HOST=1` and targets a window
  handle it started.
- **[Test a visual change](docs/procedures/test-visual-change.md)** (`/test-visual-change`) — for the agent
  that changed anything one can see: capture, check the log and pictures, fix, repeat, report with a picture
  or GIF. A project's own values stay in that project's notes.
- **[Operate an app](docs/procedures/operate-an-app.md)** — the instructions of the screen worker, a lean
  agent with limited rights. Every word is paid for at each of its steps. How to start it:
  [workers/README.md](workers/README.md).

To use the first three from another project, install them globally: `setup-scripts\setup-all-claude-code.bat`
(Claude Code commands) or `setup-scripts\setup-all-opencode.bat` (OpenCode skills). The installed
file is a pointer to `docs/procedures/`, so an edit needs no reinstall; re-run the installer only
when a procedure is added or renamed, or when this clone moves.
