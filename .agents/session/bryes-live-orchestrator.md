# BRYES — The Live Orchestrator

Turning the Windows Bridge into a Skydive-like assistant that any agent can run: an always-listening
orchestrator, one screen worker, many script workers, and no model API key.

---

### 2026-12-25 22.52 - THE BRIDGE STAYS: SKYDIVE STUDIED, OPENSKYDIVE TRIED AND REMOVED (agent: software-architect)

- **Summary**: Set the direction for a live orchestrator on top of the Bridge, read two open-source Skydive alternatives, drove one of them on this PC against the Bridge, and chose the Bridge. No BRYES code changed.
- **Context**: Alvi asked whether BRYES could match or beat OpenAI Skydive (Mac launch 2026-12-14, Windows since), then described the design he wants.
- **Discussion**:
  - **Alvi's design**: the user talks to an orchestrator; it hands work to background subagents and keeps listening, so the user can stop or redirect at any time; it starts as early as it can; it runs several subagents when they do not compete (scripts). The agent must hear (natively or by transcription), see images natively (describing images in text adds hops), and compact automatically because the session is continuous.
  - **The hard rule**: any agent can operate it, with no model API key. "it needs model API key instead of any agent able to operate. BRYES drive desktop doesn't need API key".
  - **Refinements proposed, not yet approved as a plan**: one screen worker at a time, since there is one mouse and focus; a stop that reaches the Bridge without a model; correct a running worker before replacing it; a small task record outside the chat; early start limited to safe actions and built last.
  - **What the other projects taught** (docs and parts of the source read, 2026-12-25): openSkydive started tasks mid-sentence, then removed it (reason not found); it pauses when the user starts speaking, recognizes stop words locally, and gives a correction to the running agent after its current step. OpenDive blocks repeating an input whose result is uncertain. Neither runs parallel subagents.
  - **Voice**: openSkydive cannot pass speech to an outside agent. Its voice goes to its own agent, which needs a key.
- **The trial**: openSkydive v0.3.2 through its keyless MCP "Drive" tools, then the Bridge. One run each, thinking time excluded.

  | Task | openSkydive | Bridge |
  |---|---|---|
  | Calculator, 11 clicks | correct, 10.1 s | 1.15 s, not fully proven |
  | WinForms note | correct, 1.8 s | correct, 0.8 s |
  | Local web form, 4 fields | correct after several dropdown attempts | correct first time, about 2.1 s of input |
  | Read a window | exact names and values, 0.3 to 4.4 s | screenshot only, 0.6 to 1.3 s |
  | Work behind other windows | mostly | no |
  | Stop | 0.02 s on the same connection | none |

- **Issues Encountered**:
  - **Bridge focus**: raising a window often failed with 409 while Calculator or Edge was in front. It refused to act, as designed. Cause not found.
  - **Bridge setup**: `pyautogui` is missing from the installed Python 3.14, so every focused capture and action returned 500 while `/health` said `ok:true`. The trial used a temporary venv, since deleted.
  - **The Bridge sum is unproven**: it repeated a result already on screen, and focus failures blocked the retry with new numbers.
  - **openSkydive stop**: from a second connection it was unreliable; a step ran on to the app's own 15 s limit. I first reported that it worked, then corrected it.
  - **My mistake**: a fresh Edge profile was signed into the Windows Microsoft account automatically and began syncing. Deleted. Use `--inprivate --disable-sync` for test pages.
  - **Avoided**: Notepad was not opened, because it can restore the user's unsaved tabs. A throwaway WinForms window replaced it.
- **Outcomes**:
  - **Deliverables**: this record, the Bridge findings in [visual-bridge.md](../knowledge/visual-bridge.md), and backlog items. openSkydive, its log, settings and Claude Code connection were removed.
  - **Tech Debts**:
    - Window focus is unreliable; `/health` does not check that input works; `pyautogui` is not installed.
    - The Bridge has no stop and no task-level lock, and cannot read controls.
    - The live run covered batches, delay, title and handle targeting and mapped clicks; drag, scroll, key-hold and a multi-monitor layout were not tested.
    - Getting a spoken message into a running agent session without pressing Enter is unproven.
    - The served Hermod memory procedures have no local (`.agents`) version, so BRYES needs a pointer in Munnin to be found at awakening. Fix this in the agent-memory project, not here.
    - The 2026-11-05 Android phone session exists only in Munnin (`bryes-android-phone-body`, uuid `6962bbee6081474480aa027b66665d90`).
  - **Next Steps**: in a fresh session, plan with Hermod's `council-of-wizards`. Proposed sub-plans, in order:
    1. Reliable focus, and a `/health` that checks input.
    2. Stop (between actions and during delays, refusing input until resumed) and a task lock.
    3. Read controls through Windows UI Automation, with no model.
    4. The orchestrator procedure for any capable agent.
    5. Voice, starting with proof that speech can reach a running session. Transcription should be local, with stop words going straight to the Bridge.
- **Insights**:
  - **New Understanding**: the Bridge's input is already fast. What is missing is control: focus, stop, ownership and reading.
  - **Improvement Areas**: test a stop only from a known state, and check the result on screen before reporting it. A sum that repeats the number on screen proves nothing.
- **Promotions**:
  -> Updated [visual-bridge.md](../knowledge/visual-bridge.md) and the [backlog](../../docs/tech-debts/backlog.md).
  -> Pointer episode in Munnin for the next awakening.

---
