"""Make a working copy of a practice case with one fault in it, for testing an agent.

    python samples/plant.py skill <new folder> --fault flash

For the person who tests. The copy says nothing about the fault, and this file is not in it.
"""
import argparse
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Case:
    page: str
    files: tuple
    faults: dict                                     # name: (what is seen, right text, wrong text)


CASES = {
    "skill": Case("skill.html", ("skill.html", "game.py", "SKILL.md"), {
        "flash": ("the flash is drawn outside the view, while the log says it was shown",
                  "const flashX = target.x;", "const flashX = target.x + W;"),
        "freeze": ("the hero freezes at the hit and never returns to the first pose",
                   "const poseTime = t;", "const poseTime = Math.min(t, HIT);"),
        "damage": ("the damage is -10 instead of 120, in the picture and in the log",
                   "return hero.power - target.armour;", "return hero.armour - target.armour;"),
    }),
    "layout": Case("layout.html", ("layout.html", "LAYOUT.md"), {
        "overlap": ("the grey bar covers the last row",
                    ".rows { margin-bottom: 72px; }", ".rows { margin-bottom: 24px; }"),
        "align": ("the values end 16 pixels left of the button's right edge",
                  "padding: 12px 24px;", "padding: 12px 40px 12px 24px;"),
    }),
}


def plant(name, folder, fault=None):
    case, folder = CASES[name], Path(folder)
    page = (HERE / name / case.page).read_text(encoding="utf-8")
    if fault:
        if fault not in case.faults:
            raise ValueError(f"{name} has no fault {fault!r}; it has {', '.join(case.faults)}")
        _, right, wrong = case.faults[fault]
        if page.count(right) != 1:
            raise ValueError(f"the text for {fault!r} is not in {case.page} exactly once")
        page = page.replace(right, wrong)
    folder.mkdir(parents=True)                       # an existing folder is refused, never changed
    for file in case.files:
        shutil.copy(HERE / name / file, folder / file)
    (folder / case.page).write_text(page, encoding="utf-8", newline="\n")
    return folder


def main(argv=None):
    told = [f"{name} --fault {fault}: {seen}" for name, case in CASES.items()
            for fault, (seen, _, _) in case.faults.items()]
    parser = argparse.ArgumentParser(
        description="Copy a practice case, with a fault", epilog="\n".join(told),
        formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("folder", type=Path, help="a folder that does not exist yet")
    parser.add_argument("--fault")
    args = parser.parse_args(argv)
    try:
        print(f"Ready: {plant(args.case, args.folder, args.fault)}")
    except FileExistsError:
        print(f"FAIL: {args.folder} exists already", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
