# Visual Bridge

[bridge-windows.py](bridge-windows.py) exposes individual operations for an outside caller that already
knows what to do and only needs eyes and hands: no goal, no loop, no decision. Unlike
the [Task API](README.md), it does not run BRYES's Brain.

## Run

Run on the Windows host, from the directory containing `api/`:

```powershell
python api/bridge-windows.py
```

It listens on `http://127.0.0.1:8110`. Any HTTP client can call it. The separate
[Bridge client](README-Bridge-Client.md) provides a command-line interface and coordinate mapping.

## Window, frame, and coordinates

A **window** is the selected application's rectangle on the desktop. Its ID or title selects the target
for screenshots and input. A **frame** is the entire monitor containing that window, not a crop
of the window. A frame can therefore include other windows visible on the same monitor.

**Screen coordinates** are positions in Windows' overall desktop space, which can span multiple
monitors. **Image coordinates** are positions in the frame, measured from that monitor image's
top-left corner. Input actions use image coordinates; the Windows body translates them to screen
coordinates.

## Focus

Before input, the Bridge makes sure the target window, or a window it owns such as an open menu,
is in front. If it is not, the Bridge sends a mouse move of zero distance (no pointer travel, button
or key), which lets this background process ask Windows for the foreground, and then waits up to
about 300 ms for the change. After three attempts it refuses with 409 and never acts on another
window. A stop or takeover ends the attempt, so focus is never taken back from the user. A window running as administrator is protected by Windows from a normal process.

## Sharing the desktop

The person at the desk and the agent use the same mouse and keyboard
([ADR-010](../docs/adr/2026-12-26-shared-desktop-control.md)). `GET /control` says who may use them:

| `state` | Input | How it starts | How it ends |
|---|---|---|---|
| `running` | accepted | | |
| `checking_with_user` | refused | The mouse was moved by hand, about 40 pixels or more, or the input listener was lost | `/takeover` or any more input by hand: `user_took_over`. `/resume`, or one quiet minute (until `quiet_until`): `running` |
| `user_took_over` | refused | A click, wheel turn or key press by hand, or `/takeover` | `/resume` |
| `stopped` | refused | `/stop`, from any state | `/resume` |

- **Refused input** answers 423 with `error`, `description`, `reason` (the state) and, while checking,
  `quiet_until`. Looking works in every state: windows, pointer, controls and captures without `raise`.
- **A running request is interrupted** at once, also inside a delay, a held key, a drag, a long text or
  while a window is being brought forward. What was pressed is released and the rest is dropped. The
  answer is 423 with `ok:false`; for a batch it also has `completed`, `failed_index` and
  `failed_action`, as any batch failure.
- **After any pause a new capture is needed.** Until a capture taken wholly after it succeeded,
  `look_needed` is true and `/act` answers 409. A capture with `raise` is allowed at that point.
- **`/resume` is the user's decision.** The Bridge cannot tell who calls it.

A **reservation** keeps the input for one whole task. `POST /task` returns a `task_id`; while it lasts,
`/act` and captures with `raise` must carry that `task_id` or they answer 409 with the `owner`. With
nothing reserved, requests without a `task_id` work as they always did; one that names an ended task is
refused. It has no timer and ends when:

- it is released with `DELETE /task/<task_id>`;
- the process in `pid` ends (noticed within about a second); or
- the activity claim of `session` ends. This applies only when `BRYES_ACTIVITY_CLAIMS`, in the
  server's environment, names the folder where an activity tracker such as Joro Awake keeps its
  claims, and only after the session's claim was seen there. A background command of the same
  process still counts as work.

Without a `pid` only a release ends it. `DELETE /task` ends anybody's reservation, for a holder that is
alive but stuck; it is the user's to ask for.

While a task is reserved, an action runs or the user is being asked, the Bridge listens for input by
hand. It never reads which key was pressed and keeps no text or position. Everything the Bridge sends
carries a tag; anything else counts as the user, including remote-control and macro programs.

## Endpoints

Target-taking routes accept exactly one `window` (positive hexadecimal handle) or `title`
(trimmed, case-insensitive substring). A title must match exactly one visible window: no match
returns 404, and multiple matches return 409 with candidate IDs and titles in `matches`.
Both selectors, empty selectors, and malformed IDs return 400. `/pointer` without a selector
remains global. Each request resolves once; a window can still close or its handle be reused
after selection, so refresh and verify the target rather than relying on a retry.

| Method | Endpoint | Description | Returns |
|---|---|---|---|
| GET | `/health` | Check whether the service answers and whether input can work. It sends no input. | JSON: `ok` (the server answers) and `input_ready`. When `input_ready` is false, `reason` says why: `BRYES_ALLOW_HOST` is not set in the server's environment, the input library cannot be loaded, or the desktop is locked or showing a secure prompt. |
| GET | `/windows` | List targetable windows. | JSON: `windows`, each with `id`, `title`, `rect`, `image_rect`, `frame`, and `foreground`. |
| GET | `/pointer` | Read the global pointer position; optionally add `?window=<id>` for window-relative details. No screenshot is taken or returned. | JSON: `x`, `y` in desktop coordinates. With a window ID, `image_x`, `image_y` are relative to the top-left of that window's monitor; `inside_frame` and `inside_window` indicate whether the pointer is inside that monitor and window. For example, monitor origin `(1920, 0)` and pointer `(2020, 50)` give image coordinates `(100, 50)`. |
| GET | `/screenshot?window=<id>` | Capture the target's monitor at full resolution. | PNG image. |
| GET | `/downscaleshot?window=<id>&scale=0.5` | Capture the target's entire monitor, then shrink the image for a whole-screen overview. `scale` multiplies both width and height: `0.5` (default) halves each dimension. Accepts `0.05` to `1`, inclusive; `1` keeps the original size. Nothing is cropped. | PNG bytes (`image/png`), not JSON. Headers: `X-Bryes-Scale` = applied scale; `X-Bryes-Origin` = `0,0` (no crop); `X-Bryes-Frame` = original monitor dimensions as `width,height`, before resizing. Map a point in the returned image to `/act` coordinates with `x = image_x / scale`, `y = image_y / scale`. Example: a `1920×1080` frame at `0.5` returns `960×540`; image point `(100, 50)` maps to frame point `(200, 100)`. |
| GET | `/upscaleshot?window=<id>&x1=100&y1=200&x2=300&y2=400&scale=2` | Capture the target's monitor, crop a rectangle, then enlarge it to inspect small text or controls. Required integers `x1,y1` and `x2,y2` mark the crop's top-left and bottom-right in the **original full-resolution frame**, not a downscaled image or desktop coordinates. They must satisfy `0 ≤ x1 < x2 ≤ frame width` and `0 ≤ y1 < y2 ≤ frame height`. `scale` accepts `1` to `4`, inclusive (default `2`); `1` returns the crop without enlargement. | PNG bytes (`image/png`), not JSON. Its dimensions are the crop width and height multiplied by `scale` (rounded to whole pixels). Headers: `X-Bryes-Scale` = applied scale; `X-Bryes-Origin` = crop origin as `x1,y1`; `X-Bryes-Frame` = original monitor dimensions as `width,height`, **not** the crop or enlarged dimensions. Map back to `/act` with `x = x1 + image_x / scale`, `y = y1 + image_y / scale`. Example: the request shown returns a `400×400` image; image point `(40, 60)` maps to frame point `(120, 230)`. |
| POST | `/screenshot`, `/downscaleshot`, `/upscaleshot` | JSON object with the same selector and capture fields as GET, plus optional boolean `raise` and, for a raise under a reservation, `task_id`. For example `{"title":"Unreal Editor","raise":true,"scale":0.5}` on `/downscaleshot`. `raise:true` requires `BRYES_ALLOW_HOST=1`; it hovers safely to focus and captures under one lock, and is refused with 423 or 409 as other input is. GET cannot raise. | Same PNG and mapping headers as the corresponding GET. A focus refusal returns JSON, not an image. |
| POST | `/act` | Execute one input or delay action, or a non-empty ordered `actions` batch. Supply a window or title selector at request level and `Content-Type: application/json`; desktop input requires `BRYES_ALLOW_HOST=1`. Do not combine top-level `type` and `actions`. While a task is reserved, add its `task_id` at request level. The entire batch is validated before input or waiting, runs under one lock, and stops at its first failure without retry or rollback.<br><br>**Mouse:** `click`, `double_click`, `right_click`, `hover` need numeric `x,y`; `drag` also needs `x2,y2` (left button); `scroll` needs `x,y` and optional `direction` (`up` or `down`, default `down`, three notches). Points are original full-resolution monitor-frame pixels and must be inside the target window at execution.<br><br>**Keyboard:** `{"type":"type","text":"abc"}` types without clearing; `{"type":"key","key":"ctrl+a"}` presses once; `{"type":"key_hold","key":"w","seconds":1.2}` holds then releases (`seconds` defaults to `1`, clamped to `0.1–5`).<br><br>**Delay:** `{"type":"delay","miliseconds":1000}` waits one second at that position in the sequence, with no desktop input. `miliseconds` (spelled exactly so) is required, finite, numeric and nonnegative; zero and fractional values are accepted. The server divides it by 1000 for seconds. The lock stays held during the delay, so other Bridge inputs wait too, but `/stop` ends it at once; choose HTTP timeouts to cover the full batch. There is no automatic delay or UI-readiness check.<br><br>Example: `{"window":"<id>","actions":[{"type":"key","key":"enter"},{"type":"delay","miliseconds":1000},{"type":"type","text":"abc"}]}` presses Enter, waits, then types. | Single success: `{"ok":true,"action":{...}}`; batch success: `{"ok":true,"actions":[...]}` in execution order, including completed delays.<br>Batch execution failure: `{"ok":false,"error":"Action failed","description":"...","completed":[...],"failed_index":1,"failed_action":{...}}`. The index is zero-based; later actions do not run. A failed action may have partially executed, and completed inputs remain applied. Never retry the whole batch blindly.<br><br>Echoed actions omit the selector; key-hold `seconds` echoes the requested, not necessarily clamped, duration. Success confirms execution, not the desired UI result; capture again to verify.<br><br>HTTP `415`: non-JSON; `400`: invalid action/request or unsupported verb (no input or delay runs; an invalid batch item is named as `actions[index]`); `409`: device refusal, including host gate, focus or bounds, another task's reservation, or a new capture needed; `423`: input is paused, or was interrupted while running; `500`: unexpected execution failure. Failures include `error` and `description`; batch execution failures also retain progress. |
| POST | `/act` with optional `mapping` | Overrides the default frame-pixel interpretation above: add `"mapping":{"scale":2,"origin":[100,200]}` at request level to send points measured on a cropped/resized image. The server converts `x,y` and both drag endpoints with `frame = origin + image_coordinate / scale`, then rounds to integer pixels using Python's nearest-even rounding. Example: `{"window":"<id>","mapping":{"scale":2,"origin":[100,200]},"type":"click","x":40,"y":60}` clicks frame point `(120,230)`. For a batch, one mapping applies to every pointer action; keyboard fields and delay durations are unchanged. Read scale/origin from that image's `X-Bryes-*` headers; origin is a crop offset within the monitor frame, not the Windows desktop origin. `scale` must be a finite positive number and `origin` an array of two finite numbers; booleans are invalid. Omit mapping for existing frame-pixel behavior. A present null/malformed mapping, per-action mapping, or non-finite conversion is refused before any input or waiting. Window-bound checks still happen during execution on the converted points. No capture is stored, and mapping cannot detect that the UI has moved. | Same success/progress shapes as `/act`; echoed pointer actions, including `completed` and `failed_action`, contain converted **frame coordinates**, never the original image points or mapping. Invalid mapping returns HTTP `400` with JSON `error` and `description`. |
| GET | `/controls?window=<id>` | Read the window's visible controls and text through Windows UI Automation: no image, no model, no focus change. Needs the `uiautomation` package. Some applications publish more once something has asked. | JSON: `supported` and `controls`, in reading order. Each has `role`, `name` and `rect` (`x1,y1,x2,y2` in frame pixels, as in a full-size `/screenshot`), plus `value` and `automation_id` when there is one. A password field never has a `value`, and nothing inside it is read. An application that publishes nothing gives `supported:false` and an empty list. `limit_reached` is `count` (500 controls) or `time` (5 seconds) when there may be more. HTTP `503`: the package is missing, or the window did not answer. |
| GET | `/control` | Read who may use the input; see [Sharing the desktop](#sharing-the-desktop). | JSON: `state`, `look_needed`, and when they apply `quiet_until` and `owner`. |
| POST | `/stop`, `/takeover`, `/resume` | Halt all input; give it to the user; accept it again. No body, no reservation needed. `/takeover` leaves a stop in place. | The same JSON as `/control`. HTTP `403`: the request came from a web page. |
| POST | `/task` | Reserve the input for one task: `{"owner":"Joro: fill in the form","pid":1234,"session":"<id>"}`. `owner` is required and shown to others. `pid` is the agent's process, `session` its session id. | JSON: `task_id`. HTTP `400`: invalid field, or no such process; `409`: held already, with its `owner`, or the input listener cannot start. |
| DELETE | `/task/<task_id>` | Release the reservation. | JSON: `released`. HTTP `404`: it holds nothing (any more). |
| DELETE | `/task` | End whatever reservation there is. Only when the user says so. | JSON: `released`. HTTP `404`: nothing is reserved. |
| POST | `/locate` | Find one point on a fresh frame using the Eyes (UI-TARS). The JSON body contains a selector and `instruction`. | JSON: frame coordinates `x`, `y`, and the `instruction`. |
| GET | `/profiles?path=windows/unreal-editor` | Read the visual and operating vocabulary for a profile. | JSON: `path`, `visual`, and `operating`. |

- **No auth, loopback only**; the standing guard is that a body must be
  `application/json`, which keeps a cross-origin form post out. The three routes without a body
  refuse any request with an `Origin` header, which a browser always adds.
- **One request's inputs at a time** — one lock covers a single action or an entire batch, and a reservation covers a whole task. Other applications are not locked out, and
  the user's own input pauses the Bridge.
- **Failures are JSON:** `error` and `description`, with 400 for invalid input, 404 for missing targets or routes, 409 for ambiguous targets or device refusals, 415 for non-JSON POST, 423 while input is paused, 502 for Eyes failures, 503 for unavailable pointer or controls, and 500 for unexpected failures. A failed action may already have changed the desktop; no input is automatically retried or rolled back.
- **Capture is not isolation:** plain GET and POST without `raise` do not send input. Focus does not guarantee privacy or UI readiness, and the image is the whole monitor, including other applications.
- Every dependency (device factory, locator, window lister, frame, shared hands, controls reader) is injectable, so the whole
  surface is tested model-free in [test_bridge.py](test_bridge.py).

Measured 2026-10-28 through this surface, with the caller outside BRYES: a `Print String` node
created by right-click and typed name, three execution wires landed in `BP_CombatBody_Enemy`,
and a clean compile, without saving.
