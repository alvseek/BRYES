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

**Suggestion lists.** While one types, an application can open a list over what lies below, as Chrome does
under a form field. A click meant for the next field would land on that list, and the next text would end up in
the old field. So before a press that follows typing, the Bridge looks whether a window of the target covers
the point that the caller has not seen. It waits up to 0.4 s for it to close, then sends Escape, which closes
such a list and keeps the text. If it is still there, the answer is 409 and nothing is pressed. A menu that a
click opened, and a list that was there at the caller's last look, are pressed as asked. Callers need no pauses.
A list that a web page draws itself is not a window, and is not noticed.

## Sharing the desktop

The person at the desk and the agent use the same mouse and keyboard
([ADR-010](../docs/adr/2026-12-26-shared-desktop-control.md)). `GET /control` says who may use them:

| `state` | Input | How it starts | How it ends |
|---|---|---|---|
| `running` | accepted | | |
| `checking_with_user` | refused | The mouse was moved by hand, about 40 pixels or more, a finger stroked the touchpad, or it was not certain that a hand would be noticed | `/takeover` or any more input by hand: `user_took_over`. `/resume`, or 30 quiet seconds (until `quiet_until`): `running` |
| `user_took_over` | refused | A click, wheel turn, key press, tap on the touchscreen or use of a pen by hand, or `/takeover` | `/resume` |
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
refused. While it lasts, `/control` names the `owner`, and `input_begun` tells whether that task has begun
to use the mouse or keyboard: false until its first action, also one that only brings a window forward,
and then true until the reservation ends. Looking and a `delay` are no input. A reservation has no timer
and ends when:

- it is released with `DELETE /task/<task_id>`;
- the process in `pid` ends (noticed within about a second); or
- the activity claim of `session` ends. This applies only when `BRYES_ACTIVITY_CLAIMS`, in the
  server's environment, names the folder where an activity tracker such as Joro Awake keeps its
  claims, and only after the session's claim was seen there. A background command of the same
  process still counts as work.

Without a `pid` only a release ends it. `DELETE /task` ends anybody's reservation, for a holder that is
alive but stuck; it is the user's to ask for.

While a task is reserved, an action runs or the user is being asked, the Bridge listens for input by
hand, by two routes: Windows' input hooks, and the devices themselves (raw input), which include the
touchscreen, a pen and the touchpad. Before every action it makes sure that both work, which takes under a
millisecond and sends nothing. When that is not certain, it pauses instead of acting. It keeps no text or
position, and never reads which key was pressed, except to compare it with the talk key when one is set. Everything the Bridge sends carries a tag; anything else counts as the user,
including remote-control and macro programs.

**What can still go unnoticed:** a movement of less than 40 pixels or a brush of the touchpad shorter than a fifth
of a second; volume, brightness and similar keys that are no keyboard keys; a game controller; and whatever Windows
keeps from every ordinary program, such as input to the lock screen. `python devices/hand_probe.py` shows for 30
seconds which input arrives on a computer, and by which route.

### The talk key

A user who holds a key to speak to the agent is not taking over. Name that key in `BRYES_TALK_KEY`, in
the server's environment (for example `ctrlright`), before starting the Bridge:

- **It counts as nothing while a speech program catches it**, also when it repeats because it is held,
  and also when a remapper such as PowerToys sent it. It does not matter which program started first.
- **It takes over when nobody catches it**, as any key does. It then reaches the application, and a held
  Ctrl would turn the agent's typing into shortcuts. So without the speech program it is a normal key.
- **Everything else still takes over** while it is held: other keys, clicks and movement. That includes
  the keys a remapped shortcut is made of. A Copilot key, for example, first sends left Win and left
  Shift, and those count.

The agent's typing is not changed by a caught key, because Windows does not regard it as held. Any other
value stops the start with a message, and so does a plain `ctrl`, because it does not say which one.

## Picture series

`POST /series` watches one area while something plays. It runs beside `/act`: start it, then press the
button. It sends no input, takes no lock, needs no reservation, and works while input is stopped. It is
not the new capture that a pause asks for.

| Field | Meaning |
|---|---|
| `window` or `title` | The target, as everywhere |
| `rect` | The area as `[x1,y1,x2,y2]` in frame pixels |
| `control` | Instead of `rect`: the one control with this `{"automation_id":"..."}` or `{"role":"...","name":"..."}`, both exactly as `/controls` gives them. It is looked up once, at the start |
| `seconds` | Required, at most 60 |
| `per_second` | Pictures per second, default 5, at most 20 |
| `size` | `[width,height]` that a picture on the sheet must fit in, default `[384,216]`, 16 to 1920 each. Proportions are kept and nothing is enlarged |

The pictures come back on **one sheet**, in reading order, `columns` to a row. A sheet holds at most 16
million pixels, which is about 180 pictures of the default size. Each picture is also kept at full size
until its series is deleted or the Bridge ends.

`GET /series/<id>/gif` makes a **GIF** of a finished series from the full-size pictures, for a person to
look at. It plays at the real times of the pictures and loops. `width` is the largest width, default 640,
64 to 1920; proportions are kept and nothing is enlarged. It refuses with 400, and asks for a smaller
width, when all pictures together have more than 150 million pixels or the file would pass 50 MB. For a
short effect, take the series at 20 a second. The GIF is made anew for each request, and other requests
are answered meanwhile.

- **Read the rate that was reached.** A computer that cannot keep up skips pictures; the series does
  not get longer. `reached_per_second` and the time of each picture say what really happened. Asked for 20, a
  960x540 area reached 16 and a 1280x720 area 13 (measured 2026-12-27 on a 2560x1600 desktop, with a
  moving picture); larger areas are slower.
- **What happens between two pictures is not seen.** At 5 a second that is up to 200 ms. At 20 a second
  an effect of 150 ms was in every GIF measured, but single gaps reached 160 ms, so a busy computer can
  still miss one.
- **It can end early**, and `ended_early` then says why: the window moved, closed or was minimised, a
  picture could not be taken or stored, or the disk space was used up. The pictures until then are kept,
  and the sheet and the GIF hold them.
- **It shows whatever is on the screen there**, also another window in front of the target.
- One series runs at a time, and all kept series share 1 GB under `artifacts/series/`. That folder is
  emptied when the Bridge ends; after a Bridge was killed, by the first series of the next one.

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
| GET | `/controls?window=<id>&part=page` | Read the window's visible controls and text through Windows UI Automation: no image, no model, no focus change. Needs the `uiautomation` package. `part=page` lists only the page of a browser, or of an app built on Chromium, without tabs and bookmarks; any other window is read whole. Chromium publishes its page only once something has asked, so the first answer can take up to 3 s. While other windows cover a browser completely it publishes nothing: that is a 503 which says to bring it forward. `quiet=1` is for a program that checks something: it does not count as the caller's look. | JSON: `supported` and `controls`, in reading order. Each has `role`, `name` and `rect` (`x1,y1,x2,y2` in frame pixels, as in a full-size `/screenshot`), plus `value` and `automation_id` when there is one. A password field never has a `value`, and nothing inside it is read. An application that publishes nothing gives `supported:false` and an empty list. `checked` tells whether a box or option is on. When a control is cut off, `visible` is the part one can click; `out_of_view: true` means that it cannot be clicked. With `part=page` the answer has `part: "page"` when there was one, the page itself comes first, and up to 60 fields and buttons that are scrolled away are listed too. `limit_reached` is `count` (500 controls) or `time` (5 seconds) when there may be more. HTTP `503`: the package is missing, or the window did not answer. |
| POST | `/series` | Start a [picture series](#picture-series): `{"window":"<id>","rect":[100,200,1380,920],"seconds":5}`. Answers at once. | JSON: `id`, `state` (`running` or `done`), `started_at` (UTC), `rect`, `seconds`, `per_second`, `size` (of a picture on the sheet), `columns`, `pictures` (each with its `number` from 1 and its `seconds` after `started_at`), and when they apply `reached_per_second` and `ended_early`. HTTP `400`: a field or limit; `404`: no such control; `409`: several matching controls (in `matches`), another series is running, or no disk space is left; `503`: the controls cannot be read. |
| GET | `/series/<id>` | Get the sheet. | PNG once the series is done. HTTP `202` with the JSON above while it runs; `409`: it ended without a picture. |
| GET | `/series/<id>/pictures` | Read the state and the time of each picture, also while it runs. | The JSON above. |
| GET | `/series/<id>/pictures/<number>` | Get one picture at full size. | PNG with the `X-Bryes-*` mapping headers, so its points can be used in `/act`. |
| GET | `/series/<id>/gif?width=640` | Make a GIF that plays at the real speed and loops. | GIF (`image/gif`), with the header `X-Bryes-Ended-Early` and the reason when the series ended early. HTTP `202` with the JSON above while the series runs; `400`: an invalid width, or the GIF would be too large; `409`: it ended without a picture. |
| DELETE | `/series/<id>` | End the series if it runs, and remove its pictures. | JSON: `deleted`. |
| GET | `/control` | Read who may use the input; see [Sharing the desktop](#sharing-the-desktop). | JSON: `state`, `look_needed`, and when they apply `quiet_until`, `owner` and, with an owner, `input_begun`. |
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
- Every dependency (device factory, locator, window lister, frame, shared hands, controls reader, series store) is injectable, so the whole
  surface is tested model-free in [test_bridge.py](test_bridge.py).

Measured 2026-10-28 through this surface, with the caller outside BRYES: a `Print String` node
created by right-click and typed name, three execution wires landed in `BP_CombatBody_Enemy`,
and a clean compile, without saving.
