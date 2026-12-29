# Workers

A worker is a lean agent with one job and only the tools for it. It is started from a definition file by the
Einherjar client (`einherjar spawn --worker <file>`), so its limits are enforced and not only asked for.

## The screen worker

It operates one Windows app through the [Bridge](../api/README-Bridge.md) and returns a checked result. What it
is told is [operate-an-app.md](../docs/procedures/operate-an-app.md); what it may do is
[screen-worker.json](screen-worker.json).

| It may | How it is limited |
|---|---|
| Look and act through [screen.py](screen.py) | The Bridge client without `resume`, `takeover`, `stop` and `free`, which are the user's, and without the paid `locate`. It refuses unapproved irreversible buttons, and says in every answer when the user has the PC |
| Open its own pictures | Only the folder `artifacts/screen-worker` |
| Search, read and add app lessons in Munnin | No other Munnin tool |

Every other command is refused. Claude Code itself still allows commands that only read, such as `ls` or
`git status`, inside the folder the worker was started in. So start it in its picture folder.

### Set up on a PC

```powershell
python workers/screen_worker.py define --munnin <the /mcp address of your Munnin>
```

This writes `artifacts/screen-worker.json` with the paths of this PC and names the folder to start in. Run it
again after an update of BRYES or when this clone moves. Instead of `--munnin` you can set `BRYES_MUNNIN_URL`;
without either, the worker works without lessons.

### Give it a task

The Bridge must be running with its input gate on.

```powershell
python workers/screen_worker.py run --app calculator --task "Calculate 128 + 47 and report the result"
```

It prints the checked result and the worker's `ref`. `status` is `done`, `failed`, `stopped` or `needs_approval`;
`summary` always comes along, `evidence`, `question` and `lesson` when they apply. Show a `lesson` to the user: it
was saved for every later worker, or says that it could not be.

**Irreversible steps need `--approve`.** Submitting, sending, publishing, booking and deleting are approved only by
naming them, once for each; the words of the task do not count. Without it the worker does everything before that
step and returns a question. `run` warns when the task asks for such a step and nothing approves it. Payments are
never made.

```powershell
python workers/screen_worker.py run --app chrome --task "Fill in the form and submit it: ..." --approve "submit the form"
python workers/screen_worker.py run --ref <ref> --task "Yes, submit it" --approve "submit the form"    # its question
```

Two things hold this rule: the worker's instructions, and its command, which refuses to press such a button (or
Enter, where there is one) without the approval. The command knows buttons **by their words only**
([approval.py](approval.py)): English, and a few Indonesian ones. It does not notice an icon without a name, a
shortcut, Space on a button, or a button called "OK". So it is a second net and no guarantee. The approvals reach it
through the environment, which the worker cannot change; that is why a worker should be started with `run`.

### Tests

`python workers/test_screen_worker.py` needs nothing. `python workers/smoke_screen_worker.py` starts real workers
against a made-up desktop: it costs model calls, and touches no window, pointer or key.
`python workers/live_form_check.py` fills a practice form with real input, for a person at the PC.
