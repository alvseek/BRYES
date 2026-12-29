# ADR-010: Sharing one desktop between a person and an agent

**Date**: 2026-12-26

**Status**: Accepted

---

## Problem

The Bridge lets an agent use the real mouse and keyboard, and so does the person at the desk. Until
now nothing let that person stop a running batch, take the mouse back, or keep a second agent away
in the middle of a task. The Bridge's lock covered one request, so two agents could take turns
inside each other's work.

---

## Decision

**We decided to**: make the Bridge accept input in one state only, let the person's own hand change
that state, and reserve the hands for one whole task at a time.

- **Four states.** `running` accepts input. `stopped`, `user_took_over` and `checking_with_user`
  refuse it. Looking works in all of them.
- **The person's hand counts.** A click, a wheel turn or a key press takes over at once. A mouse
  movement of about 40 pixels only raises a question: any more input, or a yes, takes over; a no, or
  30 seconds without an answer or more input, means it was an accident (one minute until 2026-12-28).
- **Handing back is the person's decision.** After a stop or a takeover the agent waits to be told.
- **Interrupted work is dropped.** Whatever was pressed is released, the rest is not sent, and the
  next action is refused until a new capture was taken, because the screen may have changed.
- **BRYES tags what it sends**, and everything without the tag counts as the person. So input goes
  through `SendInput`, which can carry a tag; `pyautogui` stays for key names and pointer position.
- **The reservation has no timer.** It ends when it is released, when the agent's process ends, or
  when the agent's activity claim ends.

**Why we chose this:**
- Grabbing the mouse is what a person does anyway when something goes wrong, and it needs no model,
  no window and no command.
- A timer would end a one-hour build and still keep a crashed agent's lock for a while. A process
  that is held open cannot be mistaken for another one with the same number.
- Keyboard remappers send program input too, so "sent by a program" cannot mean "sent by BRYES".

---

## Consequences

- **The listener never reads which key was pressed** and keeps no text or position. It runs only
  while a task is reserved, an action runs, or the person is being asked.
- **Windows can drop a listener silently.** The Bridge therefore expects to see its own clicks and
  keys. When it does not, it pauses with the same question and installs the listener again.
- **The Bridge cannot tell who calls `/resume`.** "Only when the user says so" is a rule for agents,
  not a barrier.
- **Other programs that send input** (remote control, macros, a remapper that answers BRYES's own
  key) count as the person. That is the safe direction.
- **An agent that is alive but stuck keeps its reservation** until someone ends it.
- **The Task API ([ADR-008](2026-07-19-task-invocation-api.md)) obeys none of this** and is obsolete.
- **UI Automation, set aside in [ADR-009](2026-10-21-host-body-and-gates.md), is now used for reading
  only** (`/controls`). It runs in a separate short-lived process, because an application that hangs
  also hangs whoever asks it, and because importing the library changes shared Windows call settings.

---

## Alternatives Rejected

- **A timer on the reservation**: see above; there is no right length.
- **Treating input marked as program-sent as the agent's**: remapped keys carry the same mark.
- **Resuming when the hands are idle after a takeover**: they are also idle while the person reads.
- **Finishing the interrupted action after resuming**: it was decided on a screen that is gone.

---

## Amendment 1 (2026-12-28): the talk key

A user can hold a key to speak to the agent. That is a key press by hand, so every sentence would have
paused the agent. **We decided to** name that one key in `BRYES_TALK_KEY` and not to count it **while
another program catches it**. The listener therefore now reads which key was pressed, only to compare it
with that one; it still keeps, logs and reports nothing about any key.

- **Why only while caught:** a caught key reaches no application. One that nobody caught is a held Ctrl
  for the application, and it would change what BRYES types, so it still takes over.
- **How it is known:** Windows asks the newest hook first. A newer speech program ends the key there. An
  older one answers the Bridge's hook that it caught the key.
- **Rejected: checking the keyboard before each event sent.** It costs a check for every character and
  can still miss a key that goes down in between.
- **Rejected: ignoring any key that a program catches.** Keys used as shortcuts elsewhere are a hand too.

---

## Amendment 2 (2026-12-28): a second route for the hand

In a live test the user pressed buttons in the target window, and the Bridge stayed `running`: its hooks had
reported nothing. **We decided to** listen by two independent routes, and to act only when both are known to work.

- **Raw input is the second route.** It reports the devices themselves: mouse, keyboard, touchscreen, pen and
  touchpad. The hooks promise nothing for touch, and Microsoft recommends raw input over them. What a program sends
  has no device there, so the Bridge's own input cannot be mistaken for a hand.
- **The hooks stay**, because only they see and tell apart what other programs send.
- **Before each action** both hooks are installed anew, and the raw input that waits is read. Windows removes a slow
  hook silently, but a new one is alive, and it is asked first. That needs no test input and no pointer movement.
- **Any doubt pauses input**, with the same question that a movement raises.
- **Rejected: asking Windows when the last input was** (`GetLastInputInfo`). It counts the Bridge's own input too.
- **Rejected: sending a movement of zero pixels to see whether the hook lives.** It is input, nothing documents that
  the hook sees it, and it says nothing about touch.

So a hook now also stands before the speech program's. The talk key therefore relies on the older hook's answer that
it caught the key, in every case.

---

**Where it lives**: [control.py](../../api/control.py) (states and reservation),
[input_watch.py](../../devices/input_watch.py) (listener), [raw_input.py](../../devices/raw_input.py) (the devices),
[agent_alive.py](../../devices/agent_alive.py) (the agent's end),
[controls.py](../../devices/controls.py) (reading). How to use it:
[Bridge reference](../../api/README-Bridge.md#sharing-the-desktop) and the
[desktop procedure](../procedures/drive-the-desktop.md).
