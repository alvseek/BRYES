# Test a visual change

For the agent that changed something one can see: an effect, a character's look, a menu, a layout. Test it, fix
what is clearly wrong, and test again. The user then judges only what you cannot: look, timing and feel.

This procedure is the same for every project. What belongs to one project is in that project's own notes.

## 1. Read the project's notes, or write them

Follow the link in the project's agent instructions (`AGENTS.md` or `CLAUDE.md`), or look for
`docs/visual-tests.md` in that project. If there are none, find these things out, write that file, and link it from
the instructions. Correct it whenever you find it wrong.

- **Start**: how to start the thing, and the command that shows or plays one item without a hand on the mouse
- **State**: the scene, test map, page or data to use, and how to get the same one again
- **View**: the window's title, the camera, zoom and size, and which part of the window matters
- **Log**: where it is, how to find the lines of one run, and what is written at each important moment
- **Update**: what must be reloaded, rebuilt or restarted before a change is visible

If there is no such command, or no log for something that happens over time, add it first. If you may not change
that code, propose it.

## 2. Write down what must be true

Do this before you look, or you will accept what you see. From the request, the notes and any reference image, list
single points that a picture or a log line can prove: what is there, where, in which colour or size, when, and what
must **not** have changed. Include the states that matter, such as long text or a small window. What only taste can
decide is a question for the user.

## 3. Choose the capture

| The change | Capture | Compare with |
|---|---|---|
| Moves, or appears for a moment | A series | Your list and the log |
| Stands still, and existed before | A picture before the change and one after | The first picture |
| Follows a reference image | A picture from the reference's angle | The reference |
| Stands still, and is new | A picture of each state on your list | Your list |

Take the "before" picture **before you change anything**. Pictures can be compared only from the same view: same
state, camera, window size and rectangle.

If the project can render the exact view by itself, use that. Otherwise use the [Bridge](../../api/README-Bridge.md),
from the BRYES clone. It must be running; capturing sends no input and takes no focus. The window must be visible,
because whatever is in front of it is captured instead.

```powershell
python api/bridge_client.py windows                       # then put --window <id> before every command below
python api/bridge_client.py shot overview                 # a point here, divided by its scale, is a frame pixel
python api/bridge_client.py crop before 100 200 1380 920 --scale 1                        # stands still
python api/bridge_client.py series --rect 100 200 1380 920 --seconds 4 --per-second 20    # moves; prints an id
python api/bridge_client.py series-sheet <id> run-1 --wait     # all its pictures, and their times as JSON
```

Start what moves directly after the series, and record a second or two longer than it lasts.

## 4. Check, the log first

1. **Log**: only the lines of this run, by its number or the time after the series' `started_at`. Is every expected
   line there, in order, with the right values? Any error?
2. **Pictures**: open them and go through your list. Then look at the whole for what you did not expect: missing,
   moved, cut off, overlapping, frozen. Enlarge what is doubtful: `crop <name> x1 y1 x2 y2 --scale 3`, or
   `series-picture <id> <number> <name>`.
3. **Both**: the log says what the code believes, the picture what was seen. "Effect started" without an effect in the
   picture is a fault, not a proof.
4. **Rate** of a series: what lies between two pictures was not seen. If something short is missing, look at
   `reached_per_second` and record again; missing twice, it counts as a fault.

## 5. Fix and repeat

Fix what is **clearly** wrong: it contradicts the request, your list, the log or the reference. Find the cause first
and change only that. Make sure the new version is running, and **capture again**: an old picture proves nothing about
a fix. Check the whole list again. If one fault is still there after three different fixes, stop and report what you
know.

## 6. Report

Show the finished state: a GIF at the real speed for what moves (`series-gif <id> <name>`), otherwise the picture with
the one before, or the reference, beside it. Remove series with `series-delete <id>`. Keep it short:

- **Changed**: each fault you found, its cause and the fix
- **Checked**: your list, each point with its proof
- **Not certain**: what you could not check, and for a series the rate it reached
- **See for yourself**: a link to the GIF or pictures
- **For you to judge**: look, timing and feel, with your questions

Never write that it looks good. That is what the user is asked.

To practise: [samples](../../samples/README.md) has one case that moves and one that stands still.
