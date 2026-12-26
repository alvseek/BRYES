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
  one minute without an answer or more input, means it was an accident.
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

**Where it lives**: [control.py](../../api/control.py) (states and reservation),
[input_watch.py](../../devices/input_watch.py) (listener),
[agent_alive.py](../../devices/agent_alive.py) (the agent's end),
[controls.py](../../devices/controls.py) (reading). How to use it:
[Bridge reference](../../api/README-Bridge.md#sharing-the-desktop) and the
[desktop procedure](../procedures/drive-the-desktop.md).
