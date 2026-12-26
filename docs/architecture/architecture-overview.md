---
project: BRYES
title: Architecture Overview
updated: 2026-07-16
tags: [computer-use-agent, vision, shell, effector-tiers, openrouter, docker, ui-tars, deepseek, architecture]
---

# BRYES — Architecture Overview

**BRYES = Brain-Eyes.** A **computer-use agent**: it screenshots a desktop and acts —
clicking/typing through vision, or running a command **directly via a shell channel** when
the task suits the command line. The perception→action loop, built
phase-by-phase from a `roadmap.md` Alvi hands over one phase at a time.
GitHub: **github.com/alvseek/BRYES** (remote `origin`, commit identity
`alvseek`), checked out as the `BRYES/` submodule of agent-memory-environment. Windows + Docker Desktop (WSL2).

## The four pieces (all talk over HTTP; none runs inside another)

| Piece | What | Where |
|---|---|---|
| **Screen** | disposable Ubuntu desktop (Xvfb + fluxbox): screenshots + input, plus a sandboxed **shell** (`/exec`) | local Docker container, `screen/` |
| **Hands** | `xdotool` click/double-click/right-click/hover/scroll/drag/type/key/key-hold inside that container | same container |
| **Eyes** | **deepseek-v4.1-flash** *describes* (two-mode foveal, [ADR-004](../adr/2026-07-16-foveal-describe-trim.md) + Amend 1; swapped from qwen3-vl-30b-a3b 2026-10-21), **Qwen2.5-VL-72B** *boxes* a focus region + does careful re-reads, **UI-TARS-1.5-7B** *locates* elements (grounding → coordinates) | rented, OpenRouter, `eyes/` |
| **Brain** | `deepseek-v4.1-flash` (default, swappable; backup `gemini-2.5-flash-lite`) — state → next action (reasoning) | rented, OpenRouter, `brain/` |

**Two rules from the roadmap:** rent everything until it hurts (local GPU 3060 Ti 8GB
is a last resort, Phase 6); prove ONE real task end-to-end before generalizing.

## Bodies — the Device abstraction ([ADR-002](../adr/2026-07-15-device-interface.md))

Screen + Hands + shell are **not** hard-wired to the container — they sit behind a swappable
**`Device`** interface (a *vision-controllable body*: `screenshot()` + `act()` + optional
`shell()`, plus a `Capabilities` manifest). The loop, Eyes, and Brain are **device-agnostic**;
each body keeps its transport private:

| Body | Transport | Notes |
|---|---|---|
| **`ContainerDevice`** (default) | HTTP → `:8000` | the Dockerized desktop, 1280×800, `bash` shell, all 8 pointer verbs |
| **`PhoneDevice`** | `adb` (USB) | a real Android phone — `screencap` / `input` / `adb shell`; 1080×2400 portrait, no right_click/hover, Back/Home keys, `scroll`→swipe |
| **`WindowsDevice`** | in-process (`PIL.ImageGrab` + tagged `SendInput`, with `pyautogui` for key names and pointer position) | **the real desktop.** Whole virtual desktop or one named window; all 8 pointer verbs, PowerShell shell. Gated: `BRYES_ALLOW_HOST=1` to act, `BRYES_ALLOW_HOST_SHELL=1` for shell ([ADR-009](../adr/2026-10-21-host-body-and-gates.md)). Image coordinates are translated to screen ones by the live virtual origin, so a monitor placed above the primary does not shift every click. Never listed in the profile catalog, so the auto-picker cannot choose it |

The Brain assembles its **action vocabulary from the active body's `Capabilities`** — it is only
offered verbs the current body can do (a phone never sees `right_click`). Pure API/MCP channels
(no screen) are deliberately NOT `Device`s — that's a separate effector abstraction
([ADR-001](../adr/2026-07-15-effector-hierarchy.md)'s Tier-1). One mind, swappable bodies.

## Repo layout

- `screen/` — Dockerfile + Flask control API (`/health`, `/screenshot`, `/pointer`,
  `/action`, `/exec`), `docker-compose.yml`, `test_phase1.py`, `test_hands.py` (deterministic
  Hands regression test), `test_shell.py` (deterministic shell-channel test). `/action` verbs:
  `click`, `double_click`, `right_click`, `hover`,
  `scroll`, `drag`, `type`, `key`, `key_hold`. `/pointer` returns the mouse `(x,y)` for model-free
  action assertions. Live view: noVNC at `http://localhost:6080/vnc.html`; control API on `:8000`.
- `devices/` — the **Device abstraction** ([ADR-002](../adr/2026-07-15-device-interface.md)): `base.py` (`Device` Protocol + `Capabilities`), `container.py` (`ContainerDevice`), `phone.py` (`PhoneDevice`, adb), `windows.py` + `host_input.py` (`WindowsDevice` and its input sender), and what the Windows Bridge needs to share the desktop ([ADR-010](../adr/2026-12-26-shared-desktop-control.md)): `input_watch.py` (notices input by hand), `agent_alive.py` (notices that the reserving agent ended) and `controls.py` (reads controls through UI Automation). `test_phone.py` (deterministic smoke). The loop's `run(goal, device=None)` defaults to `ContainerDevice`.
- `eyes/client.py` — `describe(img, focus?, expect?, careful?)` (two-mode foveal, [ADR-004](../adr/2026-07-16-foveal-describe-trim.md): overview gist / boxed-crop trim; q3-8b, 72B for box+careful) + `box(img, target)` (region → bbox, 72B) + `locate(img, instr)` (element → pixel x,y, UI-TARS). Regression: `eyes/test_describe.py`.
- `brain/client.py` — `decide(...)` composes priority-ordered prompt blocks (GOAL / CURRENT CONDITION / CONFIRMED FINDINGS / HISTORY / PROFILES MANUAL / TODO — [ADR-007](../adr/2026-07-18-brain-prompt-restructure.md)) → structured JSON action; the loop banks the Brain's `findings` into a durable, trusted ledger.
- `agent/loop.py` — `run(goal)` chains screenshot → describe → decide → locate → act.
- `api/` — two host-side HTTP surfaces. `server.py` is the **Task-Invocation API**, obsolete since 2026-12-26 ([ADR-008](../adr/2026-07-19-task-invocation-api.md)): `jobs.py` (`JobManager` — single-flight, a daemon thread per task, in-memory store) + Flask `POST /tasks` / `GET /tasks/<id>` / `/health` on localhost `:8100`, wrapping `run()` so a caller hands over a whole goal and BRYES's Brain drives. `bridge-windows.py` is the **Windows Bridge** on localhost `:8110` ([reference](../../api/README-Bridge.md)): primitives only — window list, pointer, screenshots at three scales, `/controls`, `/act`, `/locate`, `/profiles`, and `/control`, `/stop`, `/takeover`, `/resume`, `/task` for sharing the desktop (rules in `control.py`) — for an outside agent that makes its own decisions; no Brain, no goal, no loop. Both are distinct from `screen/server/` (the Docker container's body API on `:8000`), and neither reaches the container or the phone. Model-free tests: `api/test_jobs.py`, `api/test_server.py`, `api/test_control.py`, `api/test_bridge.py`, `api/test_bridge_client.py`.
- `.env` (gitignored) holds `OPENROUTER_API_KEY` (one key covers Eyes + Brain). Template: `.env.example`.

## Models (OpenRouter slugs — verified live)

- **Eyes / describe:** `deepseek/deepseek-v4.1-flash` — the fast default describer (two-mode
  foveal, [ADR-004](../adr/2026-07-16-foveal-describe-trim.md)): a downscaled OVERVIEW gist when
  unfocused, a 72B-boxed + cropped TRIM read when focused. Faithful on trimmed crops, ~0.3–1.4s.
  Called EVERY step but **no longer the bottleneck** (describe dropped from 5–16s to ~2s).
- **Eyes / box + careful re-read:** `qwen/qwen2.5-vl-72b-instruct` — the authoritative Eyes:
  `box(target)` returns a bounding box for the TRIM crop (the ONLY reliable boxer — bake-off
  4/4 incl. small targets), and does the `recheck` careful re-read. ~$0.25/M in, $0.75/M out.
- **Eyes / locate (grounding):** `bytedance/ui-tars-1.5-7b` — the ONLY UI-TARS on
  OpenRouter. $0.10/M in, $0.20/M out, images free. UI-TARS is Qwen2.5-VL-7B tuned for
  grounding: great at pointing, but the fine-tune degraded description — which is why
  describe moved to a general VLM (above).
- **Brain / reasoning:** `deepseek/deepseek-v4.1-flash` (default, text-only) — returns clean
  schema-valid JSON under our `response_format: json_schema` standard with thinking on (18
  providers, cheap). `brain_model` is swappable per `run()`; backup `google/gemini-2.5-flash-lite`
  (different weights, no reasoning-stream bug — the LAST decide attempt escapes to it). Text-only
  → the Brain can't see; it reasons over the VLM `describe` text. (qwen3.6-flash — the old
  bake-off winner — was dropped: it degenerates under a json_schema/tool_choice constraint in
  thinking mode, a documented Qwen bug; see [ADR-005](../adr/2026-07-16-structured-output-standard.md).)
  `deepseek-v4-pro` and `minimax/minimax-m3` LOST the bake-off (pricier, no better — M3 also
  failed to recognize completion on a generic goal). Avoid legacy `deepseek-chat`/
  `deepseek-reasoner` (retire 2026-07-24).

## Load-bearing technical facts (costly to re-discover)

- **UI-TARS-1.5 coordinate convention:** Qwen2.5-VL based → outputs coords in the
  `smart_resize`d image space (sides rounded to multiples of 28, area clamped by
  MIN/MAX_PIXELS). Convert back: `actual = model_coord * original_dim / resized_dim`.
  For 1280×800 the resized size is 1288×812 (~1:1). Implemented in `eyes/client.py:smart_resize`.
- **Grounding needs word + position:** UI-TARS mislocates a bare `=` (the WORD "equals"
  grounds correctly), AND when a symbol also appears in the display (e.g. the "=" in the
  shown equation) it may grab that instead of the keypad button. Brain is coached to name
  symbol buttons in words AND with position/context ("the equals (=) button on the keypad").
- **Describe vs locate use DIFFERENT models:** UI-TARS is a grounding fine-tune — asked to
  *describe*, it confabulates results and flattens a history/log into the current state
  (caused clear-loops + false "done"). So `describe` runs on a general VLM; `locate` stays on UI-TARS.
- **Describe latency ∝ output length; trim makes cheap models faithful** ([ADR-004](../adr/2026-07-16-foveal-describe-trim.md)):
  the 72B *boxes* in ~1.5s but *describes* in 5–16s on the SAME frame — *generation*, not the
  model/image, is the cost. So describe is two-mode foveal: OVERVIEW downscales (×0.5) for a
  cheap gist; TRIM boxes (72B) → crops (+15%) → describes the crop on the fast **deepseek-v4.1-flash**.
  Small VLMs confabulate on full frames but are faithful on a trimmed crop (nothing to
  hallucinate) — q3-8b is safe there, and only there. 72B emits **absolute** box coords at any
  resolution (validated to 4M px — no conversion). Ladder: q3-8b → `recheck` (72B re-read on an
  `expect`-mismatch) → `request_diff`. Live: describe fell to ~2s, now *under* the Brain.
- **Hands primitives are atomic:** `type` just sends text to the FOCUSED field — it does
  NOT click first (a click deselects a Ctrl+A selection → text appends instead of replaces,
  which broke browser URL-bar entry). The Brain focuses via an explicit `click`, then
  optionally `key` ctrl+a, then `type`. Composition (macros) belongs ABOVE the primitives:
  **`type_into`** is that layer — one Brain action doing the whole *[click? → clear? → type →
  Enter?]* text-entry gesture. It's a **device capability** (`device.type_into`, composed from the
  atomics via `default_type_into` in [devices/base.py](../../devices/base.py)); the loop only grounds
  its `click_target`, and each body owns its gesture (desktop = ctrl+a `clear_field` + Return; the
  phone's clear is deferred). Prefer it for text entry; the atomics remain for finer control.
  The full natural pointer set is `click` / `double_click` / `right_click` / `hover` /
  `scroll` (`direction` up|down) / `drag` (`target`→`destination`) — each is ONE atomic
  xdotool call with no hidden action. Movement is regression-tested (`test_hands.py` +
  `/pointer`); `scroll` also validated live on Tokopedia (2026-07-14).
  **`key_hold`** (`key` + `seconds`, 0.1–5 s) is the one keyboard action that is not a tap: the
  body presses the key down, waits, then releases, so a surface that samples key *state* — a game
  character walking while a key is held — sees continuous input. It is bounded at the verb, held
  in a `try/finally` on the host body so an exception cannot leave a key down, and offered by
  both desktops only (a phone has no held key state through `input keyevent`).
- **Effector tiers — vision is the fallback, not the only tool** ([ADR-001](../adr/2026-07-15-effector-hierarchy.md)):
  the Brain routes each intent to the most direct channel available.
  **Tier 2 — shell:** the `shell` action runs a NON-interactive command inside the container
  via `POST /exec` (`shell=True`, sandboxed; returns `{ok, exit_code, stdout, stderr}`) — used
  for OS/file/CLI/network tasks. Its result threads into HISTORY (invisible on screen, unlike a
  GUI action whose feedback is the next screenshot). Liveness: a 30s timeout (Brain-extendable
  via a `timeout` field, clamped to 300s) is `/exec`'s only recovery valve — a blocking call
  would freeze the loop, so every call is bounded; output truncated ~4 KB. Interactive terminals
  (REPL/ssh) are NOT for `shell` — the Brain drives `xterm` with vision.
  **Tier 3 — vision (Eyes + Hands):** GUI-only surfaces. **Tier 1 — API/MCP:** future; the
  pattern is named so later channels (http/mcp/email/phone) inherit it. Beyond the Hands, the
  Brain also has loop-level `wait` (pause N Brain-chosen seconds, clamped 0.5–30s) and
  `screenshot` (save a `capture-NN.png` deliverable). Full Brain action set: click /
  double_click / right_click / hover / scroll / drag / type / **type_into** / key / **key_hold** /
  wait / screenshot / **shell** / done / fail.
- **Real browser = Google Chrome from the .deb:** apt `chromium`/`chromium-browser` on
  Ubuntu 24.04 is a *snap transitional* that won't run in a container. Chrome is installed
  from the official `.deb` (in the Dockerfile), launched `--no-sandbox` (Chrome won't run its
  sandbox as root; the disposable container is the isolation boundary and holds no secrets —
  the API key lives on the host). **The entrypoint auto-boots Chrome** at `CHROME_START_URL`
  (default google.com, override per task); gnome-calculator + xterm stay installed for
  on-demand launch, not auto-started.
- **DeepSeek V4 is a reasoning model:** hidden reasoning tokens count against `max_tokens`
  and truncate the JSON (`content: null`) if the cap is too low. Current config enables
  **Think High** (`reasoning:{effort:"high"}`) + `max_tokens: 8192` (headroom for trace +
  JSON) — proven needed for reliable decisions; `decide()` also retries on malformed JSON.
  V4 has 3 modes (Non-think / Think High / Think Max); NO auto-bypass — mode is per-request.
- **OpenRouter reasoning gotcha:** don't send both `reasoning_effort` and `reasoning.effort`
  (→ HTTP 400). Use the single nested `reasoning` form.
- **Target app matters:** swapped `xcalc` → `gnome-calculator` (needs `dbus-x11` + a
  `dbus-launch` session). Bigger buttons + big orange `=` + clear display → far more
  reliable grounding AND cleaner `describe`. The Windows/Docker cold-connection flake
  (`RemoteDisconnected`/`WinError 10053`) after a container restart is handled by HTTP retries.

## Phase status (roadmap)

0 key ✅ · 1 Screen ✅ · 2 Eyes ✅ · 3 Brain ✅ · 4 Closed loop ✅ · 5 Verify-and-recover ✅
([ADR-003](../adr/2026-07-16-change-feedback-verify-and-recover.md) — `expect`/`VERIFICATION`,
Brain-judged) · describe-speed then solved via the two-mode foveal describe
([ADR-004](../adr/2026-07-16-foveal-describe-trim.md), describe 5–16s → ~2s) ·
6 Hosting ⬜ (only if forced). **Brain default: `deepseek-v4.1-flash`** (clean under json_schema+thinking; backup `gemini-2.5-flash-lite`, [ADR-005](../adr/2026-07-16-structured-output-standard.md)).
