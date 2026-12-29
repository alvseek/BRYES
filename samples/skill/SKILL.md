# The sample skill: a sword strike

What it should do, in milliseconds after its start:

| From | To | What is seen |
|---|---|---|
| 0 | 400 | The blue hero raises the sword |
| 400 | 600 | The sword swings down at the red target |
| 600 | 750 | A bright star-shaped flash on the target, and the target is pushed back |
| 700 | 1400 | The damage, 120, rises above the target |
| 900 | 1400 | The hero returns to the first pose; the target from 1000 |
| 1600 | | The skill ends |

The code is in `skill.html`. `python game.py play` plays it once in the open page, and `skill.log` says what
the game believes it did.
