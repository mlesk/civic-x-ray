"""Reading aids: show the part of a document that holds the votes, find a passage, recognise a scan."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import xray

# what a decision looks like in minutes, across the towns read so far
ACT = re.compile(r"""\bmov(?:ed|es)\b|\bmotion|\bvot(?:e|ed|es|ing)\b|\broll[- ]call|\bunanim|\bin favor\b|\bopposed\b|\babst(?:ain|ention)
    |\bayes?\b|\bnays?\b|\byeas?\b|\bsecond(?:ed)?\s+by\b|\bcarrie[sd]\b|\bdefeated\b|\brecus|\bappropriat|\braise and\b
    |\barticle\s+\d+|\bordinance\b|\bresol(?:ved|ution)\b|\bspecial permit\b|\bvariance\b|\bcontinu(?:ed?|ance)\s+(?:the|to|until)
    |\b(?:members?|board|committee)\b[^.]{0,30}\b(?:support|against)|\bsupport passage|\bapprov(?:e|ed|al)\b|\bden(?:y|ied|ial)\b|\badopt(?:ed)?\b|\brecommend|\bappoint|\b\d{1,3}\s?[-–/]\s?\d{1,3}(?:\s?[-–/]\s?\d)?\b""", re.I | re.X)
ROUTINE = re.compile(r"adjourn|minutes of|(?:approve|accept)[^.]{0,30}minutes|pledge of allegiance|warrants?\s*#|payroll|executive session", re.I)
SPLIT = re.compile(r"\b(\d+)\s?[-–]\s?([1-9]\d*)\b|\bnay|\bopposed:?\s+[A-Z]|\bfail|\babst", re.I)


def pages(text):
    parts = re.split(r"=== page (\d+) ===\n", text)
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts), 2)] or [(1, text)]


def tokens(text):
    return len(text) // 4


def paragraphs(text):
    out = []
    for n, body in pages(text):
        for p in re.split(r"\n\s*\n", body):
            p = re.sub(r"\s+", " ", p).strip()
            if p:
                out.append((n, p))
    return out


def digest(text, around=260):
    """The paragraphs with a motion, a vote or a decision, with their page. Long ones are cut around the action."""
    out, ps, last = [], paragraphs(text), -2
    if tokens(text) < 700:
        return ps
    for i, (n, p) in enumerate(ps):
        if not ACT.search(p) or ROUTINE.search(p) and len(p) < 330 and not SPLIT.search(p):
            continue
        if len(p) > 4 * around:  # page-long paragraphs: keep a window around every hit, joined where they touch
            spans = []
            for m in ACT.finditer(p):
                a, b = max(0, m.start() - around), min(len(p), m.end() + around)
                if spans and a <= spans[-1][1]:
                    spans[-1][1] = b
                else:
                    spans.append([a, b])
            p = " … ".join(p[a:b] for a, b in spans)
        if last < i - 1 and i and len(ps[i - 1][1]) < 160:
            out.append((ps[i - 1][0], ps[i - 1][1]))  # the heading above says what it is about
        out.append((n, p))
        last = i
    return out


def cmd_digest(a):
    root, whole, shown = Path(a.dir), 0, 0
    items = {s["id"]: s for s in xray.sources(root)}
    ids = a.ids or [i for i, s in items.items() if s["status"] == "fetched" and s.get("type") == "minutes"]
    for sid in ids:
        f = root / "text" / f"{sid}.txt"
        if not f.exists():
            print(f"## {sid}: no text")
            continue
        text = f.read_text("utf-8")
        got = digest(text)
        whole, shown = whole + tokens(text), shown + sum(tokens(p) for _, p in got)
        print(f"\n## {sid} | {items.get(sid, {}).get('title', '')}")
        page = None
        for n, p in got:
            print(("" if n == page else f"[page {n}] ") + p)
            page = n
    print(f"\n{len(ids)} documents: about {shown:,} tokens shown of {whole:,}")


def cmd_find(a):
    root, n = Path(a.dir), 0
    pat = re.compile(a.pattern, re.I)
    for f in sorted((root / "text").glob((a.source or "*") + ".txt")):
        for page, body in pages(f.read_text("utf-8")):
            body, end = re.sub(r"\s+", " ", body), -1
            for m in pat.finditer(body):
                if m.start() < end:
                    continue
                end = m.end() + a.around
                print(f"[{f.stem} p{page}] {body[max(0, m.start() - a.around):end]}")
                n += 1
                if n >= a.max:
                    print(f"stopped at {n}; narrow it with --source or a longer pattern")
                    return
    print(f"{n} passages")


def recognise(pdf):
    """Text of a scanned PDF, page by page, or None when the tools are not installed."""
    if not (shutil.which("tesseract") and shutil.which("pdftoppm")):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", "200", "-gray", "-png", str(pdf), f"{tmp}/p"], check=True, capture_output=True)
        out = []
        for img in sorted(Path(tmp).glob("p*.png")):
            r = subprocess.run(["tesseract", str(img), "-", "--psm", "4"], capture_output=True)
            out.append(r.stdout.decode("utf-8", "replace"))
    return out
