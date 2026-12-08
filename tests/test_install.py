#!/usr/bin/env python3
"""install.sh must not delete an installed file this repo has never seen.

It runs the real script with HOME in a temp dir, no controlling terminal and no API key, so it
stops at "no key entered" after the install step. That means it asserts on output, not on the
exit code, which is always the key prompt's failure.
"""
import os
import re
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


def run_tty(env, key, timeout=90):
    """install.sh on a real pseudo-terminal, answering each prompt as it appears: the key at the hidden
    prompt, yes to every [Y/n]. Typed-ahead input is not enough, because stty -echo discards it."""
    import pty, select, time
    pid, fd = pty.fork()
    if pid == 0:
        os.execve("/bin/sh", ["sh", str(ROOT / "install.sh")], env)
    out, seen, end = b"", 0, time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 1)
        if not r:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        tail = out[seen:]
        if b"press Enter: " in tail:
            os.write(fd, key.encode() + b"\n"); seen = len(out)
        elif b"[Y/n] " in tail:
            os.write(fd, b"y\n"); seen = len(out)
    os.waitpid(pid, 0)
    return out.decode(errors="replace")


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

print("\nThe installer and the skill name the same Keychain service")
svc = re.search(r'^KEYCHAIN_SERVICE=(\S+)', (ROOT / "install.sh").read_text(), re.M)
check("install.sh's KEYCHAIN_SERVICE matches critique.py's",
      bool(svc) and f'KEYCHAIN_SERVICE = "{svc.group(1)}"' in (SRC / "critique.py").read_text())

print("\nmacOS - the key goes to the Keychain through security's stdin, and a profile export is removed")
if sys.platform == "darwin":
    with tempfile.TemporaryDirectory() as d:
        home = Path(d) / "home"; home.mkdir(); fake = Path(d) / "bin"; fake.mkdir()
        log, store = Path(d) / "security.log", Path(d) / "security.store"
        # A fake security: never the real Keychain. It records argv and the -i script it is fed.
        (fake / "security").write_text(
            '#!/bin/sh\necho "argv: $*" >> "$FAKE_SEC_LOG"\n'
            '[ -n "$FAKE_SEC_FAIL" ] && exit 1\n'
            'case "$1" in\n -i) tee -a "$FAKE_SEC_LOG" | sed -n \'s/.* -w "\\(.*\\)"$/\\1/p\' | tr -d "\\n" > "$FAKE_SEC_STORE";;\n'
            ' find-generic-password) cat "$FAKE_SEC_STORE";;\nesac\n')
        # A fake python3 for the two network calls only (the key check reads stdin, the smoke test runs critique.py).
        (fake / "python3").write_text(
            f'#!/bin/sh\nif [ "$1" = "-" ]; then cat >/dev/null; echo "  key accepted. Balance: 1 USD"; exit 0; fi\n'
            f'case "$1" in *critique.py) exit 0;; esac\nexec {sys.executable} "$@"\n')
        for f in fake.iterdir(): f.chmod(0o755)
        key = "sk-0123456789abcdef"
        (home / ".zshrc").write_text(f'alias ll="ls -l"\nexport DEEPSEEK_API_KEY="sk-old"\n')
        env = {**os.environ, "HOME": str(home), "SHELL": "/bin/zsh", "PATH": f"{fake}:{os.environ['PATH']}",
               "FAKE_SEC_LOG": str(log), "FAKE_SEC_STORE": str(store)}
        env.pop("DEEPSEEK_API_KEY", None)  # the key arrives at the hidden prompt, as a user pastes it
        out = run_tty(env, key)
        sec = log.read_text() if log.exists() else ""
        check("the key is stored in the Keychain and read back", "stored in the Keychain" in out, out[-300:])
        check("...under critique.py's service", "-s deepseek-api-key" in sec, sec[-200:])
        check("...and it is the pasted key, exactly", store.exists() and store.read_text() == key,
              store.read_text() if store.exists() else "no store")
        check("...never on security's argv", all(key not in l for l in sec.splitlines() if l.startswith("argv:")), sec)
        check("the profile export that would win over it is removed",
              "DEEPSEEK_API_KEY" not in (home / ".zshrc").read_text() and "alias ll" in (home / ".zshrc").read_text())
        check("...with a backup kept", (home / ".zshrc.adversarial-backup").is_file())
        check("no 'not persisted' reminder", "not persisted" not in out, out[-300:])
        # The reviewer's two set -e aborts (close review 2026-12-08): a refused store and a profile left empty.
        def rerun(zshrc, **extra):
            (home / ".zshrc").write_text(zshrc)
            for f in (log, store): f.unlink(missing_ok=True)
            return run_tty({**env, **extra}, key)
        out = rerun('export DEEPSEEK_API_KEY="sk-old"\n')
        check("a profile holding only the export is emptied and the install finishes",
              (home / ".zshrc").read_text() == "" and "Restart Claude Code" in out, out[-300:])
        out = rerun("", FAKE_SEC_FAIL="1")
        check("a refused Keychain store falls back to the profile",
              "goes to your shell profile instead" in out and key in (home / ".zshrc").read_text(), out[-300:])
else:
    print("  SKIP  not macOS")

print()
if failures:
    print(f"FAILED: {len(failures)} - " + ", ".join(failures))
    sys.exit(1)
print("all tests passed")
