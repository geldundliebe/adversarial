#!/bin/sh
# Installer for the adversarial critique skill.
#
# Run it after you have cloned this repo:  ./install.sh
#
# POSIX sh, no dependencies beyond the Python 3 the tool already needs. It is safe to re-run:
# it replaces a previous install rather than stacking on it, and it never adds a second export
# line to your shell profile.
#
# It will not touch your DeepSeek account, your GitHub setup, or anything in Claude Code beyond
# copying one folder into ~/.claude/skills/.
set -eu

FORCE=0
case $#:${1:-} in
    0:) ;;
    1:--force) FORCE=1 ;;
    *) printf 'usage: %s [--force]\n' "$0" >&2; exit 2 ;;
esac

REPO=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SRC=$REPO/skills/adversarial
DEST=$HOME/.claude/skills/adversarial
VAR=DEEPSEEK_API_KEY
KEYCHAIN_SERVICE=deepseek-api-key   # must match critique.py

say()  { printf '%s\n' "$*"; }
step() { printf '\n\033[1m%s\033[0m\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }
die()  { printf '\ninstall: %s\n' "$*" >&2; exit 1; }

ask() {                      # ask "question" -> 0 for yes, 1 for no. Defaults to yes on Enter.
    printf '%s [Y/n] ' "$1"
    read -r reply </dev/tty || reply=n
    case $reply in [Nn]*) return 1 ;; *) return 0 ;; esac
}

say "adversarial - install"
say "The skill into ~/.claude/skills/, and your API key where your shell can find it."

# ---------------------------------------------------------------- 1. Python
step "1. Checking Python"
PY=""
for c in python3 python; do
    command -v "$c" >/dev/null 2>&1 || continue
    # 3.7 is the real floor: subprocess.run's capture_output and text arguments landed there.
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 7) else 1)' 2>/dev/null; then
        PY=$c; break
    fi
done
[ -n "$PY" ] || die "no Python 3.7 or newer on PATH.
  macOS:  it ships with the system, or 'brew install python3'
  Linux:  'sudo apt install python3' or your distribution's equivalent"
say "  $($PY -V) at $(command -v "$PY")"

# ---------------------------------------------------------------- 2. The skill
step "2. Installing the skill"
[ -d "$SRC" ] || die "cannot find $SRC. Run this script from inside the cloned repo."
for f in SKILL.md critique.py critique-prompt.md critique-prompt-research.md \
         condense.py qcheck.py ds-reader-prompt.md ds-cold-prompt.md; do
    [ -f "$SRC/$f" ] || die "$SRC is missing $f, so the clone is incomplete."
done
# Replace rather than merge. A previous install can hold files this version renamed or dropped,
# and a half-old folder is harder to diagnose than a missing one. But first refuse if the install
# holds a file this repo has never seen - an edit made in place would die with the rm below.
if [ -d "$DEST" ] && [ "$FORCE" = 0 ]; then
    if git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1 &&
       [ "$(git -C "$REPO" rev-parse --is-shallow-repository)" = false ]; then
        # Symlinks too - their target's content is hashed. IFS= keeps a trailing space in a name,
        # or "SKILL.md " would be checked as SKILL.md and then deleted unchecked.
        alien=$(cd "$DEST" && find . ! -type d ! -path '*/__pycache__/*' ! -name .DS_Store |
                sort | while IFS= read -r f; do
            git -C "$REPO" cat-file -e "$(git -C "$REPO" hash-object "$DEST/$f")" 2>/dev/null || say "  $f"
        done)
        how="not from this repo's history"
    else
        # ponytail: refuses an untouched older install too, since an older file and an edited one
        # look alike without history; such upgrades need --force. A version stamp would fix it.
        alien=$(diff -rq -x __pycache__ -x .DS_Store "$SRC" "$DEST" 2>&1 || true)
        how="different from this clone (no full git history here to check against)"
    fi
    [ -z "$alien" ] || die "the install at $DEST holds files $how:
$alien
Replacing it would lose them. Rerun with --force to overwrite."
fi
[ -d "$DEST" ] && say "  replacing the existing install at $DEST"
mkdir -p "$HOME/.claude/skills"
rm -rf "$DEST"
cp -R "$SRC" "$DEST"
say "  $DEST"
# The old name, from before the skill became /adversarial. Leaving it behind means two skills
# compete for the same job and the stale one may win.
if [ -d "$HOME/.claude/skills/adversarial-critique" ]; then
    say ""
    say "  An older copy is installed under the previous name, adversarial-critique."
    say "  Leaving it there means two versions of this skill compete."
    if ask "  Remove $HOME/.claude/skills/adversarial-critique?"; then
        rm -rf "$HOME/.claude/skills/adversarial-critique"
        say "  removed"
    fi
fi

# ---------------------------------------------------------------- 3. The key
step "3. Your DeepSeek API key"
say "From platform.deepseek.com -> API keys. DeepSeek is prepaid, so the account needs credit."
say "Nothing is echoed as you type, and the key is never passed on a command line."
say ""

if [ -n "${DEEPSEEK_API_KEY-}" ]; then
    say "This shell already has $VAR set, ending ...$(printf '%s' "$DEEPSEEK_API_KEY" | tail -c 4)."
    if ask "Keep it and skip to verification?"; then
        KEY=$DEEPSEEK_API_KEY
    fi
fi

if [ -z "${KEY-}" ]; then
    # Echo goes off BEFORE the prompt is printed. Printing first leaves a window in which a
    # paste can arrive while echo is still on, and the key lands on screen and in scrollback -
    # which is exactly what happened the first time this was tested.
    #
    # read -s is a bashism. stty works in any POSIX shell, but it acts on its own stdin, which
    # is not necessarily the terminal, so without the redirect it fails silently. The trap
    # restores echo even if the user interrupts at the prompt.
    stty -echo </dev/tty 2>/dev/null || warn "cannot disable echo; your key will be visible."
    trap 'stty echo </dev/tty 2>/dev/null || true' EXIT INT TERM
    printf 'Paste your key (input hidden), then press Enter: '
    read -r KEY </dev/tty || KEY=""
    stty echo </dev/tty 2>/dev/null || true
    trap - EXIT INT TERM
    printf '\n'
fi
[ -n "${KEY:-}" ] || die "no key entered."

# ---------------------------------------------------------------- 4. Verify it
step "4. Verifying the key"
say "One call to DeepSeek. This proves three things at once: the key is valid, the account has"
say "credit, and this machine can reach the API."
# The key goes over the environment, never argv: anything in a command line is visible to every
# process on the machine through ps.
DEEPSEEK_API_KEY=$KEY "$PY" - <<'PYEOF' || die "the key was not accepted. Nothing has been written to your shell profile."
import json, os, sys, urllib.error, urllib.request
req = urllib.request.Request("https://api.deepseek.com/user/balance",
                             headers={"Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"]})
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
except urllib.error.HTTPError as e:
    body = " ".join(e.read().decode("utf-8", "replace")[:200].split())
    if e.code in (401, 403):
        print(f"  the API rejected this key (HTTP {e.code}). {body}", file=sys.stderr)
    else:
        print(f"  HTTP {e.code} from DeepSeek. {body}", file=sys.stderr)
    sys.exit(1)
except Exception as e:                     # DNS, TLS, proxy, offline
    print(f"  could not reach api.deepseek.com: {type(e).__name__}: {e}", file=sys.stderr)
    sys.exit(1)
bal = (d.get("balance_infos") or [{}])[0]
print(f"  key accepted. Balance: {bal.get('total_balance', '?')} {bal.get('currency', '')}")
if not d.get("is_available"):
    print("  ! the account has no usable credit, so critiques will fail with HTTP 402.",
          file=sys.stderr)
PYEOF

# ---------------------------------------------------------------- 5. Where the key lives
step "5. Making the key available to every terminal"
STORED=""
if [ "$(uname -s)" = Darwin ] && command -v security >/dev/null 2>&1; then
    say "On macOS the key goes in your login Keychain, under the service $KEYCHAIN_SERVICE, where"
    say "critique.py looks for it. No startup file then holds it as readable text."
    say ""
    if ask "Store it in the Keychain?"; then
        # Fed to security's stdin, never its argv: a command line is visible to every process through ps.
        ACCOUNT=${USER:-$(id -un)}
        # || true: a locked or refused Keychain must reach the fallback below, not end the script under set -e.
        printf 'add-generic-password -U -s %s -a %s -w "%s"\n' "$KEYCHAIN_SERVICE" "$ACCOUNT" "$KEY" \
            | security -i >/dev/null 2>&1 || true
        if [ "$(security find-generic-password -s "$KEYCHAIN_SERVICE" -a "$ACCOUNT" -w 2>/dev/null || true)" = "$KEY" ]; then
            say "  stored in the Keychain and read back"
            STORED=keychain
            SKIP_PROFILE=0
        else
            warn "the Keychain did not take the key, so it goes to your shell profile instead."
        fi
    fi
fi

if [ "$STORED" = keychain ]; then
    # critique.py reads the environment before the Keychain, so a stale export would win.
    for P in "$HOME/.zshrc" "$HOME/.zshenv" "$HOME/.zprofile" "$HOME/.bashrc" "$HOME/.bash_profile"; do
        grep -q "^[[:space:]]*export[[:space:]]\{1,\}$VAR=" "$P" 2>/dev/null || continue
        warn "$P still exports $VAR, and that line wins over the Keychain."
        if ask "  Remove it? A backup is kept."; then
            cp "$P" "$P.adversarial-backup"
            # grep -v exits 1 when no line survives; under set -e that would end the script mid-edit.
            grep -v -e "^[[:space:]]*export[[:space:]]\{1,\}$VAR=" -e "^# Added by the adversarial skill installer" \
                "$P.adversarial-backup" > "$P" || true
            say "  removed. Previous file kept at $P.adversarial-backup"
        fi
    done
else
    case ${SHELL##*/} in
        zsh)  PROFILE=$HOME/.zshrc  ;;
        bash) PROFILE=$HOME/.bashrc ;;
        *)    PROFILE=""            ;;
    esac

    if [ -z "$PROFILE" ]; then
        warn "unrecognised shell (${SHELL:-unset}), so this step cannot pick a file for you."
        say  "  Add this line to whatever your shell reads on startup:"
        say  ""
        say  "    export $VAR=\"<your key>\""
        say  ""
        SKIP_PROFILE=1
    else
        say "Right now your key exists only in this one terminal window. Close it and it is gone,"
        say "and the shell Claude Code starts from would never see it."
        say ""
        say "$PROFILE is the startup file your shell reads every time it opens a new session. A line"
        say "added there runs automatically in every future terminal, which is what makes the key"
        say "persist. It is your file; this installer changes nothing else in it."
        say ""
        say "The cost, stated plainly: the key is stored as readable text. Anyone who can read your"
        say "home directory, or any program running as you, can read it."
        say ""
        say "  export $VAR=\"...$(printf '%s' "$KEY" | tail -c 4)\"      -> $PROFILE"
        say ""
        if ask "Add that line?"; then SKIP_PROFILE=0; else SKIP_PROFILE=1; fi
    fi

    if [ "${SKIP_PROFILE:-1}" = "0" ]; then
        [ -f "$PROFILE" ] || : > "$PROFILE"
        if grep -q "^[[:space:]]*export[[:space:]]\{1,\}$VAR=" "$PROFILE" 2>/dev/null; then
            # Appending a second export is the quiet failure when someone rotates a key: both lines
            # are read, the last wins, and the file disagrees with itself.
            say ""
            say "  $PROFILE already exports $VAR."
            if ask "  Replace that line with this key?"; then
                cp "$PROFILE" "$PROFILE.adversarial-backup"
                # No shell-metacharacter risk: the key is written by the here-doc, not by sed.
                grep -v "^[[:space:]]*export[[:space:]]\{1,\}$VAR=" "$PROFILE.adversarial-backup" \
                    > "$PROFILE" || true
                printf 'export %s="%s"\n' "$VAR" "$KEY" >> "$PROFILE"
                say "  replaced. Previous file kept at $PROFILE.adversarial-backup"
            else
                say "  left alone. The existing line still decides which key is used."
            fi
        else
            printf '\n# Added by the adversarial skill installer\nexport %s="%s"\n' "$VAR" "$KEY" \
                >> "$PROFILE"
            say "  added to $PROFILE"
        fi

        # Detecting the right profile is a guess; confirming it is not. A key written to a file the
        # shell never reads produces the one symptom nobody can diagnose: set, but reported missing.
        if [ -n "$PROFILE" ] && "$SHELL" -ic "[ -n \"\${$VAR-}\" ]" >/dev/null 2>&1; then
            say "  confirmed: a new ${SHELL##*/} session can see \$$VAR"
        else
            warn "wrote the line, but a fresh shell still does not see \$$VAR."
            warn "Check that $PROFILE is the file your shell actually reads on startup."
        fi
    fi
fi

# ---------------------------------------------------------------- 6. Smoke test
step "6. Smoke test"
say "Running the installed copy, so a pass means it works after this clone is deleted."
BRIEF=$(mktemp)
trap 'rm -f "$BRIEF" "$BRIEF.out" "$BRIEF.out.findings" "$BRIEF.out.incomplete" "$BRIEF.err"' EXIT
printf '# Brief\n\nAnswer in under 20 words: what is an adversarial critique for?\n' > "$BRIEF"
if DEEPSEEK_API_KEY=$KEY "$PY" "$DEST/critique.py" "$BRIEF" --out "$BRIEF.out" >/dev/null 2>"$BRIEF.err"
then
    say "  passed"
else
    die "the smoke test failed. The skill is installed at $DEST. What critique.py said:
$(tail -n 5 "$BRIEF.err")"
fi

# ---------------------------------------------------------------- Done
step "Done"
say "Restart Claude Code, then type /adversarial - or just say \"adversarial\" in a sentence."
say ""
say "  A run takes one to two minutes and costs about a cent."
say "  Anything you pass with --source is sent to DeepSeek."
[ "${SKIP_PROFILE:-1}" = "0" ] || say "  Remember: your key is not persisted, so set $VAR yourself."
