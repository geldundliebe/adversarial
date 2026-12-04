"""qcheck.py REPORT [RECORD...] | --selftest — check every quote in a review report.
A quote right after a `path:line[-line]` cite must sit in those FROZEN lines (±1); any other quote of 4+ words
must sit in one of the RECORD files. Whitespace and ** are normalised. Prints counts, then each failure."""
import re, sys, os
FROZEN = os.environ.get("QCHECK_FROZEN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")
norm = lambda s: re.sub(r"\s+", " ", s.replace("**", "").replace("\\|", "|")).strip().lower()
if sys.argv[1:] == ["--selftest"]:
    import subprocess, tempfile
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(d + "/skills")
        open(d + "/skills/a.md", "w").write("line one\nthe real quoted sentence here\nline three\n")
        run = lambda txt: subprocess.run([sys.executable, __file__, d + "/r.md"], env={**os.environ, "QCHECK_FROZEN": d + "/skills"}, capture_output=True, text=True).stdout
        open(d + "/r.md", "w").write('`a.md:2` "the real quoted sentence here"\n')
        good = run(0)
        open(d + "/r.md", "w").write('`a.md:2` "a fabricated quotation that is absent"\n')
        bad = run(0)
        open(d + "/r.md", "w").write('the header said "none" while the log said "the real quoted sentence here"\n')
        paired = subprocess.run([sys.executable, __file__, d + "/r.md", d + "/skills/a.md"], capture_output=True, text=True).stdout
        open(d + "/skills/a.md", "a").write('it said "planning:", but the folder kept its name\n')
        open(d + "/r.md", "w").write('"it said \\"planning:\\", but the folder" and "the real quoted ... sentence here"\n')
        escaped = subprocess.run([sys.executable, __file__, d + "/r.md", d + "/skills/a.md"], capture_output=True, text=True).stdout
        open(d + "/r.md", "w").write('"the real quoted ... sentence absent"\n')
        elided_bad = subprocess.run([sys.executable, __file__, d + "/r.md", d + "/skills/a.md"], capture_output=True, text=True).stdout
    assert "1 ok, 0 fail" in paired, paired
    assert "2 ok, 0 fail" in escaped, escaped
    assert "0 ok, 1 fail" in elided_bad, elided_bad
    assert "1 ok, 0 fail" in good, good
    assert "0 ok, 1 fail" in bad and "SKILL a.md:2" in bad, bad
    print("qcheck selftest ok"); sys.exit(0)
rep, records = sys.argv[1], sys.argv[2:]
rec_text = norm(" ".join(open(r, errors="replace").read() for r in records))
CITE = re.compile(r"`?([\w./-]+\.(?:md|py|sh|json|js|css|swift)):(\d+)(?:-(\d+))?`?")
QUOTE = re.compile(r'"((?:[^"\\\n]|\\.)*)"|“([^”\n]*)”')  # pair marks in order; a short quote's closer never opens the next; \" stays inside
def quote_in(quote, hay):
    """QUOTE sits in HAY; a `...`/`…` elision splits it into pieces that must each sit there (pieces under 8 chars skip)."""
    parts = [x for x in (norm(p).strip(" .…") for p in re.split(r"\.\.\.|…", quote)) if len(x) >= 8]
    return bool(parts) and all(x in hay for x in parts)
cache = {}
def lines(p):
    if p not in cache:
        f = os.path.join(FROZEN, p)
        cache[p] = open(f, errors="replace").read().split("\n") if os.path.isfile(f) else None
    return cache[p]
ok = bad = unanch = 0; fails = []
text = open(rep, errors="replace").read()
for ln in text.split("\n"):
    cites = [(m.end(), m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))) for m in CITE.finditer(ln)]
    for q in QUOTE.finditer(ln):
        quote = q.group(1).replace('\\"', '"') if q.group(1) is not None else q.group(2)
        if len(quote) < 8: continue
        prev = [c for c in cites if c[0] <= q.start() and q.start() - c[0] <= 25]
        if prev:
            _, p, a, b = prev[-1]
            # a cite without its skill dir (`tokens-model.md:12`) resolves to every FROZEN file ending in that path
            cands = [p] if lines(p) is not None else [os.path.relpath(os.path.join(d, f), FROZEN) for d, _, fs in os.walk(FROZEN) for f in fs if os.path.join(d, f).endswith("/" + p)]
            if not cands: bad += 1; fails.append(f"NOFILE {p}: {quote[:80]}"); continue
            if any(quote_in(quote, norm(" ".join(lines(c)[max(0, a - 2):b + 1]))) for c in cands): ok += 1
            else: bad += 1; fails.append(f"SKILL {p}:{a}: {quote[:100]}")
        elif len(quote.split()) >= 4:
            if not records: unanch += 1
            elif quote_in(quote, rec_text): ok += 1
            else: bad += 1; fails.append(f"RECORD: {quote[:100]}")
print(f"{os.path.basename(rep)}: {ok} ok, {bad} fail, {unanch} unanchored")
for f in fails: print("  " + f)
