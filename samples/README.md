# Practice cases

Two small things to look at, for practising [Test a visual change](../docs/procedures/test-visual-change.md) or for
testing an agent that follows it.

| Case | What it is | Faults |
|---|---|---|
| [skill](skill/SKILL.md) | A sword strike that moves, with a play command and a log | `flash`, `freeze`, `damage` |
| [layout](layout/LAYOUT.md) | A settings card that stands still | `overlap`, `align` |

```powershell
python samples/plant.py skill <new folder> --fault flash
```

This makes a working copy with one fault. Give the agent only the new folder: nothing in it mentions the fault.
Without `--fault` the copy is right. `python samples/plant.py --help` says what each fault looks like.
