"""Make the screen worker's definition for this PC, start it, and check the result it returns.

    python workers/screen_worker.py define --munnin <address of the Munnin server's /mcp>
    python workers/screen_worker.py run --app chrome --task "Fill in the form and submit it" \\
        --approve "submit the form"
    python workers/screen_worker.py run --ref <ref> --task "Yes, submit it" --approve "submit the form"

`screen-worker.json` is the published definition with placeholders; paths and addresses are filled in
here, into `artifacts/`, which is never committed. Its `disallowedTools` are the rest of Munnin's
tools. They are forbidden without that list too, but a listed tool is not described to the worker at
all, and those descriptions were most of what it cost to start. How to use it: README.md beside this file.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import approval  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROCEDURE = ROOT / "docs" / "procedures" / "operate-an-app.md"
OUTPUT = ROOT / "artifacts" / "screen-worker.json"
PICTURES = ROOT / "artifacts" / "screen-worker"       # as in screen.py


class Result(BaseModel):
    """What the worker returns. The caller relies on this shape, so it is checked, not trusted."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["done", "failed", "stopped", "needs_approval"]
    summary: str = Field(min_length=1)
    evidence: str | None = None
    question: str | None = None
    lesson: str | None = None

    @field_validator("evidence", "question", "lesson")
    @classmethod
    def _nothing_is_absent(cls, value):
        return value or None                 # an empty lesson would be shown to the user as one

    @model_validator(mode="after")
    def _asks(self):
        if self.status == "needs_approval" and not self.question:
            raise ValueError("needs_approval without a question")
        return self


def read_result(reply):
    """The worker's result as a dict; ValueError when the reply is not one."""
    text = reply.strip()
    # A sentence before the object is a slip, and no reason to lose what the worker did.
    last = re.search(r"(?m)^\s*(\{.*\})\s*(?:```)?\s*\Z", text, re.DOTALL)
    try:
        return Result.model_validate_json(last[1] if last else text).model_dump(exclude_none=True)
    except ValidationError as exc:
        raise ValueError(f"this is not a screen worker's result: {exc}") from exc


def _word(path):
    path = Path(path).as_posix()
    return f'"{path}"' if " " in path else path


def _rule_path(path):
    """An absolute path as a Read rule wants it: C:/x is //c/x."""
    path = Path(path).as_posix()
    return f"//{path[0].lower()}{path[2:]}" if path[1:2] == ":" else f"/{path}"


def definition(munnin, python=sys.executable, root=ROOT, pictures=PICTURES):
    """The definition with this PC's paths. Without a Munnin address the worker has no lessons."""
    screen = f"{_word(python)} {_word(Path(root) / 'workers' / 'screen.py')}"
    values = {"screen": screen, "pictures": _rule_path(pictures), "munnin": munnin,
              "procedure": PROCEDURE.read_text(encoding="utf-8").replace("{screen}", screen)}

    def fill(value):
        if isinstance(value, dict):
            return {key: fill(item) for key, item in value.items()}
        if isinstance(value, list):
            return [fill(item) for item in value]
        whole = re.fullmatch(r"\{(\w+)\}", value)
        return values[whole[1]] if whole else re.sub(r"\{(\w+)\}", lambda m: values[m[1]], value)

    made = json.loads((HERE / "screen-worker.json").read_text(encoding="utf-8"))
    if not munnin:
        del made["mcpServers"], made["disallowedTools"]
        made["allowedTools"] = [r for r in made["allowedTools"] if not r.startswith("mcp__munnin__")]
    return fill(made)


def request(task, app=None, window=None, approve=()):
    """The request as JSON, and a warning when the task asks for a step that nobody approved."""
    given = list(approve)
    words = approval.unapproved_words(task, given)
    warning = (f"the task says {', '.join(map(repr, words))}, and --approve does not name it: the "
               "worker will stop before that step and ask") if words else None
    fields = {"task": task, "app": app, "window": window, "approved_irreversible": given}
    return json.dumps({k: v for k, v in fields.items() if v is not None}, ensure_ascii=False), warning


def start(prompt, approve=(), ref=None, file=OUTPUT, folder=PICTURES, runner=subprocess.run):
    """Start a worker, or continue the one named by `ref`. Returns its session and its result."""
    to = ["ask", ref] if ref else ["spawn", "--theme", "BRYES screen worker"]
    done = runner(["einherjar", *to, "--worker", str(file), "--prompt", prompt], cwd=folder,
                  capture_output=True, encoding="utf-8", errors="replace",
                  # The approvals travel outside the worker's reach; see approval.py. Einherjar 0.4.0
                  # needs UTF-8 for a reply with a character such as an arrow.
                  env={**os.environ, "PYTHONUTF8": "1",
                       approval.VARIABLE: json.dumps(list(approve))})
    if done.returncode:
        raise RuntimeError(done.stderr.strip()[-800:] or "einherjar failed")
    return done.stdout.split()[0], read_result(re.split(r"(?m)^-{60}$", done.stdout, maxsplit=1)[-1])


def main(argv=None):
    parser = argparse.ArgumentParser(description="The screen worker's definition and result")
    sub = parser.add_subparsers(dest="command", required=True)
    define = sub.add_parser("define", help="write the definition for this PC")
    define.add_argument("--munnin", default=os.environ.get("BRYES_MUNNIN_URL"),
                        help="the /mcp address of Munnin (default: BRYES_MUNNIN_URL)")
    define.add_argument("--output", type=Path, default=OUTPUT)
    play = sub.add_parser("run", help="give a worker one task and print its checked result")
    play.add_argument("--task", required=True, help="what to achieve; with --ref, your answer")
    play.add_argument("--app", help="the app or site, for example calculator or tokopedia")
    play.add_argument("--window", help="its title or id, when known")
    play.add_argument("--approve", action="append", default=[], metavar="STEP",
                      help="an irreversible step the user approved; repeat for more")
    play.add_argument("--ref", help="continue this worker, to answer its question")
    sub.add_parser("check", help="check what Einherjar printed, read from standard input")
    args = parser.parse_args(argv)
    if args.command == "run":
        if not OUTPUT.is_file():
            print("FAIL: no definition yet: run `define` first", file=sys.stderr)
            return 1
        prompt, warning = request(args.task, args.app, args.window, args.approve)
        if warning:
            print(f"WARN: {warning}", file=sys.stderr)
        try:
            ref, result = start(prompt, args.approve, args.ref)
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({"ref": ref, **result}, indent=2))
        return 0
    if args.command == "check":
        try:
            # Einherjar prints its own lines about the session above the reply, then a ruler.
            print(json.dumps(read_result(re.split(r"(?m)^-{60}$", sys.stdin.read(), maxsplit=1)[-1])))
        except ValueError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        return 0
    if not args.munnin:
        print("WARN: no Munnin address, so this worker will know no lessons and save none")
    PICTURES.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(definition(args.munnin), indent=2) + "\n", encoding="utf-8",
                           newline="\n")
    print(f"Definition: {args.output}")
    print(f"Start the worker in this folder: {PICTURES}")
    return 0


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
