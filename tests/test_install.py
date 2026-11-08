#!/usr/bin/env python3
"""install.sh must not delete an installed file this repo has never seen.

It runs the real script with HOME in a temp dir, no controlling terminal and no API key, so it
stops at "no key entered" after the install step. That means it asserts on output, not on the
exit code, which is always the key prompt's failure.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "skills" / "adversarial"
failures = []


def check(name, condition, detail=""):
    print(f"  {'PASS' if condition else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not condition else ""))
    if not condition:
        failures.append(name)


def install(home, *args):
    env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    env["HOME"] = str(home)
    r = subprocess.run(["sh", str(ROOT / "install.sh"), *args], env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, start_new_session=True, timeout=60)
    return r.stdout + r.stderr


def seeded(d, edit=None, extra=None):
    home = Path(d)
    dest = home / ".claude" / "skills" / "adversarial"
    shutil.copytree(SRC, dest, ignore=shutil.ignore_patterns("__pycache__"))
    if edit:
        (dest / edit).write_text((dest / edit).read_text() + "# edited in place\n")
    if extra:
        (dest / extra).write_text("not from the repo\n")
    return home, dest


print("\nInstall guard - an in-place edit must survive a reinstall")
with tempfile.TemporaryDirectory() as d:
    home, dest = seeded(d, edit="critique.py")
    out = install(home)
    check("an edited file is refused", "not from this repo" in out, out[-200:])
    check("...the refusal names it", "./critique.py" in out, out[-200:])
    check("...and the file is untouched", (dest / "critique.py").read_text().endswith("# edited in place\n"))

with tempfile.TemporaryDirectory() as d:
    home, dest = seeded(d, extra="notes.md")
    out = install(home)
    check("an extra file is refused", "./notes.md" in out, out[-200:])
    check("...and kept", (dest / "notes.md").is_file())

with tempfile.TemporaryDirectory() as d:
    home, dest = seeded(d, extra="SKILL.md ")
    out = install(home)
    check("a name that differs only by a trailing space is refused", "./SKILL.md " in out, out[-200:])

with tempfile.TemporaryDirectory() as d:
    home, dest = seeded(Path(d) / "home")
    mine = Path(d) / "mine.md"; mine.write_text("my own notes\n")
    (dest / "notes.md").symlink_to(mine)
    out = install(home)
    check("a symlink to a file outside the repo is refused", "./notes.md" in out, out[-200:])

with tempfile.TemporaryDirectory() as d:
    home, dest = seeded(d)
    (dest / ".DS_Store").write_bytes(b"\0finder")
    out = install(home)
    check("a clean copy is replaced, Finder's .DS_Store notwithstanding",
          "replacing the existing install" in out, out[-200:])

with tempfile.TemporaryDirectory() as d:
    home, dest = seeded(d, edit="critique.py")
    out = install(home, "--force")
    check("--force overwrites an edited file", "replacing the existing install" in out, out[-200:])
    check("...with the repo's copy", (dest / "critique.py").read_bytes() == (SRC / "critique.py").read_bytes())

print("\nNo git history - the guard falls back to refusing any difference from the clone")
with tempfile.TemporaryDirectory() as d:
    clone = Path(d) / "clone"
    (clone / "skills").mkdir(parents=True)
    shutil.copy(ROOT / "install.sh", clone)
    shutil.copytree(SRC, clone / "skills" / "adversarial", ignore=shutil.ignore_patterns("__pycache__"))
    home, dest = seeded(Path(d) / "home", edit="critique.py")
    env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    r = subprocess.run(["sh", str(clone / "install.sh")], env={**env, "HOME": str(home)},
                       stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       start_new_session=True, timeout=60)
    out = r.stdout + r.stderr
    check("an edited file is refused without git", "no full git history" in out, out[-200:])
    check("...and the file is untouched", (dest / "critique.py").read_text().endswith("# edited in place\n"))

print()
if failures:
    print(f"FAILED: {len(failures)} - " + ", ".join(failures))
    sys.exit(1)
print("all tests passed")
