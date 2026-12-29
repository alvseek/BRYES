"""BRYES - installer tests (model-free). Every install points at a temp dir, never at ~/.claude.

Covers what a broken installer gets wrong silently: the installed file must point at a procedure
that exists and carry no procedure text of its own, the frontmatter must parse, a re-run must not
pile up files, a dropped entry must be cleaned, and the .bat wrappers must be CRLF and ASCII.

Run:  python setup-scripts/test_setup.py
"""

import io
import re
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import install_skills as inst  # noqa: E402

ROOT = inst.ROOT
failures: list[str] = []


def check(ok: bool, label: str) -> None:
    print(("PASS: " if ok else "FAIL: ") + label)
    if not ok:
        failures.append(label)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def frontmatter(text: str) -> dict[str, str]:
    block = re.match(r"---\n(.*?)\n---\n", text, re.S)
    out: dict[str, str] = {}
    for line in (block.group(1) if block else "").splitlines():
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip()
    return out


with tempfile.TemporaryDirectory() as tmp:
    tmp_path = Path(tmp)

    # --- command form (Claude Code) ---
    cmds = tmp_path / "commands"
    names, removed = inst.install(cmds, "command", ".bryes-manifest")
    check(set(names) == set(inst.PROCEDURES), "every procedure reported installed")
    check(set(inst.PROCEDURES) == {"drive-desktop", "make-lesson", "test-visual-change"},
          "the three served procedures are the expected ones")
    check(removed == 0, "first install removes nothing")
    for name, source_name in inst.PROCEDURES.items():
        installed = read(cmds / f"{name}.md")
        source_path = ROOT / "docs" / "procedures" / source_name
        source = read(source_path)
        fm = frontmatter(installed)
        check(set(fm) == {"description"}, f"{name}: command frontmatter is description only")
        check(fm["description"].startswith('"') and fm["description"].endswith('"'),
              f"{name}: description is a quoted scalar")
        check(f"]({source_path.as_posix()})" in installed,
              f"{name}: points at its canonical procedure")
        check(ROOT.as_posix() in installed, f"{name}: names the BRYES clone")
        check(source_path.is_file(), f"{name}: the pointed-to procedure exists")
        check(source.splitlines()[0] not in installed and source.splitlines()[-1] not in installed,
              f"{name}: carries no procedure text of its own")
    check(read(cmds / ".bryes-manifest").split() ==
          ["drive-desktop.md", "make-lesson.md", "test-visual-change.md"],
          "manifest lists exactly the installed commands")

    # no copy of the procedure is generated, so nothing in transit can drift
    for name in inst.PROCEDURES:
        check(not re.search(r"\]\((?!https?://|#|/|[A-Za-z]:)", read(cmds / f"{name}.md")),
              f"{name}: no relative markdown link left")
    check("](../adr/2026-07-15-effector-hierarchy.md)" in
          read(ROOT / "docs" / "procedures" / "drive-the-desktop.md"),
          "drive-the-desktop: the canonical procedure keeps the ADR link")
    for name in inst.PROCEDURES:
        links = re.findall(r"\]\(([A-Za-z]:/[^)#\s]+)", read(cmds / f"{name}.md"))
        dead = [link for link in links if not Path(link).exists()]
        check(not dead, f"{name}: every absolute link target exists ({len(links)} checked)")

    # --- idempotence and cleanup ---
    again, removed = inst.install(cmds, "command", ".bryes-manifest")
    check(removed == 3, "re-run replaces the three previous entries, no more")
    check(sorted(p.name for p in cmds.iterdir()) ==
          [".bryes-manifest", "drive-desktop.md", "make-lesson.md", "test-visual-change.md"],
          "re-run leaves exactly the same files (no .tmp, no duplicates)")
    (cmds / ".bryes-manifest").write_text("gone.md\n../escape.md\n", encoding="utf-8")
    (cmds / "gone.md").write_text("stale", encoding="utf-8")
    (tmp_path / "escape.md").write_text("outside", encoding="utf-8")
    inst.install(cmds, "command", ".bryes-manifest")
    check(not (cmds / "gone.md").exists(), "a manifest-claimed stale file is removed")
    check((tmp_path / "escape.md").exists(), "a manifest entry cannot delete outside the target")

    # --- skill form (OpenCode) ---
    skills = tmp_path / "skills"
    inst.install(skills, "skill", ".bryes-opencode-manifest")
    for name in inst.PROCEDURES:
        fm = frontmatter(read(skills / name / "SKILL.md"))
        check(fm.get("name") == name == (skills / name).name,
              f"{name}: skill name equals its folder name")
        check("description" in fm, f"{name}: skill has a description")
    check(read(skills / ".bryes-opencode-manifest").split() ==
          ["drive-desktop", "make-lesson", "test-visual-change"],
          "skill manifest lists the folders")

    # --- a missing source must fail before the previous install is touched ---
    before = read(cmds / "make-lesson.md")
    try:
        inst.install(cmds, "command", ".bryes-manifest", root=tmp_path / "no-such-root")
        check(False, "a missing source raises")
    except OSError:
        check(read(cmds / "make-lesson.md") == before, "a missing source leaves the install intact")

    # a pointer skill with no procedure behind it would install a link to nothing, so it fails too
    pointer_only = tmp_path / "pointer-only"
    shutil.copytree(ROOT / ".opencode" / "skills", pointer_only / ".opencode" / "skills")
    try:
        inst.install(cmds, "command", ".bryes-manifest", root=pointer_only)
        check(False, "a root with no procedures raises")
    except OSError:
        check(read(cmds / "make-lesson.md") == before,
              "a root with no procedures leaves the install intact")

    # --- what the person who installs is told ---
    with patch("sys.stdout", new_callable=io.StringIO) as out:
        inst.run("Claude Code", tmp_path / "told", "command", ".bryes-manifest")
    check(all(f"/{name}" in out.getvalue() for name in inst.PROCEDURES),
          "the installer names every command it installed")

# --- the procedures themselves: links and the commands they name ---
for source_name in inst.PROCEDURES.values():
    source_path = ROOT / "docs" / "procedures" / source_name
    text = read(source_path)
    links = [link for link in re.findall(r"\]\(([^)#\s]+)", text) if "://" not in link]
    dead = [link for link in links if not (source_path.parent / link).exists()]
    check(not dead, f"{source_name}: every relative link resolves {dead}")
    scripts = set(re.findall(r"python ((?:api|samples|workers)/[\w./-]+\.py)", text))
    check(all((ROOT / script).is_file() for script in scripts),
          f"{source_name}: every script it runs exists ({len(scripts)} checked)")

# --- the .bat wrappers ---
for bat in sorted(HERE.glob("*.bat")):
    raw = bat.read_bytes()
    check(raw.count(b"\r\n") == raw.count(b"\n") and raw.count(b"\r") == raw.count(b"\r\n"),
          f"{bat.name}: every line ends CRLF")
    check(all(b < 128 for b in raw), f"{bat.name}: ASCII only")
    target = bat.with_suffix(".py")
    check(target.is_file() and target.name in raw.decode("ascii"),
          f"{bat.name}: names a .py that exists")

print()
if failures:
    print(f"FAIL: {len(failures)} check(s) failed")
    sys.exit(1)
print("PASS: all installer checks")
