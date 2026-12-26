#!/usr/bin/env python3
"""Civic X-ray toolkit: collect, check and build. Standard library only.

  xray.py init DIR --name "Town" --state ST --from 2024-01-01 --to 2025-12-31
  xray.py harvest DIR URL [--type minutes] [--body council] [--match REGEX]
  xray.py add DIR --url URL|--file PATH --title T --type minutes [--body B] [--date D]
  xray.py fetch DIR [--limit N]           download pending sources, extract text
  xray.py fetch DIR --missing             download again what a results repository leaves out
  xray.py ocr DIR                         recognize the text of scans
  xray.py recipe DIR [--site URL]         write down the steps a script can repeat for this town
  xray.py refresh DIR                     run those steps, check them, say what is left to read
  xray.py digest DIR [ID ...]             only the passages with motions, votes and decisions
  xray.py find DIR REGEX [--source ID]    search the text of all documents
  xray.py review DIR                      after a run: what was done by hand and could be scripted
  xray.py legistar DIR CLIENT [--token T] pull meetings, members and roll calls
  xray.py mark DIR SOURCE_ID STATUS [--note N]
  xray.py status DIR                      what has been read, what has not
  xray.py merge DIR                       records/*.json -> dataset.json
  xray.py validate DIR                    check facts against sources
  xray.py build DIR                       site/index.html, the whole explorer in one file
  xray.py export DIR REPO                 page and records into a folder to put on GitHub

A whole state, or a few chosen towns (references/states.md):
  xray.py state-init DIR --state ST       list every city and town, with residents and ZIP codes
  xray.py state-run DIR [--limit N]       the scripted steps for each town, one after another
  xray.py state-add DIR TOWN FOLDER       use a town X-ray that was made before
  xray.py state-status DIR                how far each town is
  xray.py state-load DIR                  bring new town data into xray.db, under its collection date
  xray.py state-build DIR [--as-of DATE]  averages, the state page and every town page, from xray.db
  xray.py state-export DIR REPO           all of it into a folder to put on GitHub
"""
import argparse, base64, collections, datetime as dt, html, json, math, os, re, shutil
import subprocess, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
UA = "civic-xray/1.0 (public records research)"
COLLECTIONS = ["bodies", "people", "meetings", "decisions", "projects", "budget", "series", "breakdowns", "pathways",
               "activity", "obituaries"]
ACTIVITY = {"police-activity", "fire-activity"}
TOPICS_MONEY = {"budget", "schools", "police", "taxes", "homes", "other"}
ENUMS = {
    ("activity", "topic"): ACTIVITY,
    ("bodies", "power"): {"final", "advisory", "administrative"},
    ("bodies", "kind"): {"elected", "appointed", "staff", "regional", "state"},
    ("meetings", "status"): {"held", "upcoming", "cancelled"},
    ("decisions", "kind"): {"ordinance", "resolution", "zoning", "budget", "contract",
                            "appointment", "procedural", "other"},
    ("decisions", "outcome"): {"passed", "failed", "tabled", "withdrawn", "recommended",
                               "not recommended", "unknown"},
    ("decisions", "voteType"): {"rollcall", "voice", "consent", "tally", "unknown"},
    ("projects", "status"): {"proposed", "under review", "approved", "under construction",
                             "complete", "denied", "withdrawn"},
    ("budget", "stage"): {"proposed", "adopted", "amended", "actual"},
    ("budget", "flow"): {"spending", "revenue"},
    ("series", "topic"): TOPICS_MONEY | ACTIVITY | {"deaths"},
    ("series", "unit"): {"money", "rate", "count", "percent"},
    ("series", "chart"): {"line", "columns"},
    ("breakdowns", "topic"): TOPICS_MONEY,
    ("breakdowns", "stage"): {"proposed", "adopted", "amended", "actual"},
}
VOTES = {"yes", "no", "abstain", "absent", "recused"}
READ = ("read", "motions", "figures", "summarized")
SOURCE_STATUS = {"found", "fetched", "read", "motions", "figures", "summarized", "needs-ocr", "failed", "missing", "skipped"}
SOURCE_TYPES = {"minutes", "agenda", "packet", "budget", "audit", "zoning", "plan", "code", "page", "api", "statistics", "other"}


def die(msg):
    sys.exit("error: " + msg)


def load(path, default=None):
    if not path.exists():
        if default is None:
            die(f"{path} not found")
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        die(f"{path} is not valid JSON: {e}")


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def slug(text, n=60):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].strip("-") or "x"


def is_date(s):
    try:
        dt.date.fromisoformat(s)
        return True
    except (TypeError, ValueError):
        return False


def sources(root):
    return load(root / "sources.json", [])


def request(url):
    url = urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]")
    if not url.startswith(("https://", "http://")):
        raise ValueError("only http and https addresses are fetched")
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read(), r.headers.get_content_type(), r.geturl()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504):
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(2 * 2 ** attempt)
    raise last


# ---------------------------------------------------------------- collecting

def cmd_init(a):
    root = Path(a.dir)
    if (root / "town.json").exists():
        die(f"{root} already holds an X-ray; continue it with status")
    if not (is_date(a.start) and is_date(a.end)) or a.start > a.end:
        die("--from and --to must be YYYY-MM-DD, in order")
    save(root / "town.json", {
        "name": a.name, "state": a.state, "currency": a.currency, "distance": a.distance,
        "period": {"from": a.start, "to": a.end}, "asOf": dt.date.today().isoformat(),
        "headline": "", "findings": [], "gaps": [], "center": None, "landmarks": [], "lines": []})
    save(root / "sources.json", [])
    for d in ("docs", "text", "records"):
        (root / d).mkdir(exist_ok=True)
    print(f"Started {root}")


def new_source(items, **kw):
    for s in items:
        if kw.get("url") and s.get("url") == kw["url"]:
            return s, False
    base = slug("-".join(filter(None, [kw.get("type"), kw.get("body"), kw.get("date") or kw.get("title")])), 70)
    ids, sid, n = {s["id"] for s in items}, base, 2
    while sid in ids:
        sid, n = f"{base}-{n}", n + 1
    s = {"id": sid, "status": "found", **{k: v for k, v in kw.items() if v}}
    items.append(s)
    return s, True


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def guess_date(text):
    text = urllib.parse.unquote(text)
    for pat, order in ((r"(20\d\d)[-_./](\d{1,2})[-_./](\d{1,2})", "ymd"),
                       (r"(?<!\d)(\d{1,2})[-_./](\d{1,2})[-_./](20\d\d)", "mdy"),
                       (r"_(\d\d)(\d\d)(20\d\d)-", "mdy")):  # last one is CivicPlus
        m = re.search(pat, text)
        if m:
            p = dict(zip(order, map(int, m.groups())))
            try:
                return dt.date(p["y"], p["m"], p["d"]).isoformat()
            except ValueError:
                pass
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s_-]+(\d{1,2})(?:st|nd|rd|th)?,?[\s_-]+(20\d\d)", text, re.I)
    if m:
        try:
            return dt.date(int(m[3]), MONTHS[m[1].lower()], int(m[2])).isoformat()
        except ValueError:
            pass
    return None


def cmd_harvest(a):
    root, items = Path(a.dir), sources(Path(a.dir))
    period = load(root / "town.json")["period"]
    raw, _, final = request(a.url)
    page = raw.decode("utf-8", "replace")
    pat = re.compile(a.match or r"\.pdf|/ViewFile/|/DocumentCenter/View|minutes|agenda", re.I)
    added = old = 0
    for m in re.finditer(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", page, re.I | re.S):
        href = urllib.parse.urljoin(final, html.unescape(m[1]))
        label = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m[2]))).strip()
        if not href.startswith("http") or not pat.search(href + " " + label):
            continue
        date = guess_date(label) or guess_date(href)
        if date and not period["from"] <= date <= period["to"]:
            old += 1
            continue
        _, fresh = new_source(items, url=href, title=label or href.rsplit("/", 1)[-1],
                              type=a.type, body=a.body, date=date)
        added += fresh
    save(root / "sources.json", items)
    print(f"{added} new documents listed, {old} outside the period")
    if not added and not old:
        print("Nothing matched. The page may build its list with JavaScript: see references/platforms.md")


def cmd_add(a):
    root, items = Path(a.dir), sources(Path(a.dir))
    if not a.url and not a.file:
        die("give --url or --file")
    if a.type not in SOURCE_TYPES:
        die(f"--type must be one of {', '.join(sorted(SOURCE_TYPES))}")
    if a.date and not is_date(a.date):
        die("--date must be YYYY-MM-DD")
    s, _ = new_source(items, url=a.url, title=a.title, type=a.type, body=a.body, date=a.date)
    if a.file:
        src = Path(a.file)
        if not src.is_file():
            die(f"{src} not found")
        dest = root / "docs" / (s["id"] + src.suffix.lower())
        if src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
        s["file"] = f"docs/{dest.name}"
        extract(root, s)
        if s["status"] == "needs-ocr":
            recognise(root, s)
    save(root / "sources.json", items)
    print(s["id"], s["status"])


def extract(root, s):
    """Turn a downloaded file into text with page marks; flags scans."""
    f = root / s["file"]
    pages = None
    if f.suffix == ".pdf":
        if shutil.which("pdftotext"):
            r = subprocess.run(["pdftotext", "-layout", str(f), "-"], capture_output=True)
            if r.returncode == 0:
                pages = r.stdout.decode("utf-8", "replace").split("\f")
        if pages is None:
            try:
                from pypdf import PdfReader
                pages = [p.extract_text() or "" for p in PdfReader(str(f)).pages]
            except Exception as e:
                s.update(status="failed", note=f"could not read the PDF: {type(e).__name__}")
                return
        while pages and not pages[-1].strip():
            pages.pop()
    elif f.suffix in (".htm", ".html"):
        t = f.read_text("utf-8", "replace")
        t = re.sub(r"<(script|style)\b.*?</\1>", " ", t, flags=re.S | re.I)
        t = re.sub(r"</(p|div|tr|li|h\d)>|<br\s*/?>", "\n", t, flags=re.I)
        pages = [html.unescape(re.sub(r"<[^>]+>", " ", t))]
    elif f.suffix in (".txt", ".md", ".csv", ".json"):
        pages = [f.read_text("utf-8", "replace")]
    else:
        s.update(status="failed", note=f"no text reader for {f.suffix or 'this file type'}; convert it and add again")
        return
    chars = sum(len(p.strip()) for p in pages)
    s["pages"] = max(1, len(pages))
    if chars < 60 * s["pages"]:
        s.update(status="needs-ocr", note="scanned images, little or no text layer")
        return
    write_text(root, s["id"], pages)
    s["status"] = "fetched"
    s.pop("note", None)


EXT = {"application/pdf": ".pdf", "text/html": ".html", "text/plain": ".txt", "text/csv": ".csv", "application/json": ".json"}


def download(root, s):
    """Fetch one source and get its text. A scan goes through text recognition when that is installed."""
    for d in ("docs", "text"):
        (root / d).mkdir(exist_ok=True)
    try:
        raw, ctype, _ = request(s["url"])
        ext = ".pdf" if raw[:5] == b"%PDF-" else EXT.get(ctype) or Path(urllib.parse.urlparse(s["url"]).path).suffix.lower()
        s["file"] = f"docs/{s['id']}{ext}"
        (root / s["file"]).write_bytes(raw)
        extract(root, s)
        if s["status"] == "needs-ocr":
            recognise(root, s)
    except Exception as e:
        s.update(status="failed", note=str(e)[:160])


def recognise(root, s):
    import reading
    pages = reading.recognise(root / s["file"])
    if pages and sum(len(p.strip()) for p in pages) >= 60 * len(pages):
        write_text(root, s["id"], pages)
        s.update(status="fetched", scan=True, pages=len(pages))
        s.pop("note", None)


def write_text(root, sid, pages):
    (root / "text").mkdir(exist_ok=True)
    (root / "text" / f"{sid}.txt").write_text("".join(f"=== page {i} ===\n{p}\n" for i, p in enumerate(pages, 1)), encoding="utf-8")


def cmd_ocr(a):
    root, items = Path(a.dir), sources(Path(a.dir))
    todo = [s for s in items if s["status"] == "needs-ocr" and s.get("file") and (root / s["file"]).exists()]
    for s in todo:
        recognise(root, s)
        print(s["id"], s["status"])
    save(root / "sources.json", items)
    if any(s["status"] == "needs-ocr" for s in todo):
        print("Still without text. This needs tesseract and pdftoppm (packages tesseract-ocr and poppler-utils).")


def cmd_fetch(a):
    root, items = Path(a.dir), sources(Path(a.dir))
    if a.missing:
        todo = [s for s in items if s["status"] in READ and s.get("url") and not (root / "text" / f"{s['id']}.txt").exists()]
    else:
        todo = [s for s in items if s["status"] == "found" and s.get("url")]
    done = collections.Counter()
    for s in todo[:a.limit]:
        was = {k: s[k] for k in ("status", "note") if k in s}
        download(root, s)
        done[s["status"]] += 1
        if a.missing:  # it was read before; validate says so if the text is still not there
            s.pop("note", None)
            s.update(was)
        save(root / "sources.json", items)
        time.sleep(a.delay)
    print(dict(done) or "nothing pending", f"- {max(0, len(todo) - a.limit)} left" if todo else "")


def cmd_mark(a):
    root, items = Path(a.dir), sources(Path(a.dir))
    if a.status not in SOURCE_STATUS:
        die(f"status must be one of {', '.join(sorted(SOURCE_STATUS))}")
    s = next((s for s in items if s["id"] == a.source), None) or die(f"no source {a.source}")
    if a.status in ("read", "motions") and not (root / "text" / (s["id"] + ".txt")).exists():
        die("'read' and 'motions' need the document's own text in text/. Use 'summarized' for a page read through a summary")
    s["status"] = a.status
    if a.note:
        s["note"] = a.note
    save(root / "sources.json", items)


# ----------------------------------------------------------------- Legistar

VOTE_WORDS = [("absent", r"absent|excused|not present|away"), ("recused", r"recus|disqualif|conflict"),
              ("abstain", r"abstain|abstention|present"), ("no", r"^(no|nay|noes|nays|opposed|against|negative)\b"),
              ("yes", r"^(yes|yea|aye|ayes|yeas|in favor|affirmative|for)\b")]
TOPICS = [("zoning", r"zon|variance|subdivision|plat\b|land use|conditional use|special permit|site plan"),
          ("housing", r"housing|apartment|dwelling|rent\b"), ("budget", r"budget|appropriat|tax levy|bond\b"),
          ("roads", r"street|road|traffic|sidewalk|parking|paving|transit"),
          ("water", r"water|sewer|storm"), ("safety", r"police|fire dep|emergency|ambulance"),
          ("parks", r"park\b|parks|recreation|trail|librar"), ("contracts", r"contract|agreement|purchase|bid\b"),
          ("appointments", r"appoint")]


def vote_word(v):
    v = (v or "").strip().lower()
    return next((k for k, pat in VOTE_WORDS if re.search(pat, v)), None)


def topic_of(text):
    return next((k for k, pat in TOPICS if re.search(pat, text or "", re.I)), "other")


def kind_of(t, title):
    t = f"{t or ''} {title or ''}".lower()
    for k, pat in (("zoning", r"zon|variance|conditional use|site plan"), ("budget", r"budget|appropriat"),
                   ("ordinance", r"ordinance|bylaw"), ("resolution", r"resolution"),
                   ("contract", r"contract|agreement"), ("appointment", r"appoint"),
                   ("procedural", r"minutes|adjourn|recess|roll call|agenda")):
        if re.search(pat, t):
            return k
    return "other"


def cmd_legistar(a):
    root = Path(a.dir)
    period, items = load(root / "town.json")["period"], sources(root)
    base = f"https://webapi.legistar.com/v1/{urllib.parse.quote(a.client)}"

    def get(path, **q):
        rows, skip = [], 0
        while True:
            q2 = {"$top": 1000, "$skip": skip, **q, **({"token": a.token} if a.token else {})}
            raw, _, _ = request(f"{base}/{path}?{urllib.parse.urlencode(q2)}")
            page = json.loads(raw)
            rows += page
            if len(page) < 1000:
                return rows
            skip += 1000

    end = (dt.date.fromisoformat(period["to"]) + dt.timedelta(days=1)).isoformat()
    events = get("events", **{"$filter": f"EventDate ge datetime'{period['from']}' and EventDate lt datetime'{end}'",
                              "$orderby": "EventDate"})
    today, bodies, people, failed = dt.date.today().isoformat(), {}, {}, 0
    print(f"{len(events)} meetings")
    for e in events:
        date, bid = e["EventDate"][:10], slug(e["EventBodyName"])
        bodies[bid] = {"id": bid, "name": e["EventBodyName"].strip()}
        sid = f"legistar-{e['EventId']}"
        s = next((s for s in items if s["id"] == sid), None)
        if s and s["status"] == "read" and not a.refresh:
            continue
        if not s:
            s = {"id": sid}
            items.append(s)
        s.update(type="api", body=bid, date=date, title=f"{e['EventBodyName'].strip()}, {date} (Legistar record)",
                 url=e.get("EventInSiteURL") or f"{base}/events/{e['EventId']}")
        meeting = {"id": f"m-{sid}", "body": bid, "date": date, "sources": [{"id": sid}],
                   "status": "upcoming" if date > today else "held"}
        for f in ("EventMinutesFile", "EventAgendaFile"):
            if e.get(f):
                d, _ = new_source(items, url=e[f], type=f[5:-4].lower(), body=bid, date=date,
                                  title=f"{e['EventBodyName'].strip()} {f[5:-4].lower()}, {date}")
                meeting["sources"].append({"id": d["id"]})
        out, lines = [], []
        try:
            for it in get(f"events/{e['EventId']}/eventitems"):
                title = re.sub(r"\s+", " ", it.get("EventItemTitle") or "").strip()
                lines.append(f"{it.get('EventItemMatterFile') or ''} {title} | {it.get('EventItemActionName') or ''} | {it.get('EventItemPassedFlagName') or ''}")
                if not title or not (it.get("EventItemPassedFlagName") or it.get("EventItemActionName")):
                    continue
                flag = it.get("EventItemPassedFlag")
                votes = []
                if it.get("EventItemPassedFlagName") or it.get("EventItemRollCallFlag"):
                    for v in get(f"eventitems/{it['EventItemId']}/votes"):
                        w, name = vote_word(v.get("VoteValueName")), (v.get("VotePersonName") or "").strip()
                        lines.append(f"  {name}: {v.get('VoteValueName')}")
                        if w and name:
                            pid = slug(name)
                            p = people.setdefault(pid, {"id": pid, "name": name, "seats": []})
                            if not any(x["body"] == bid for x in p["seats"]):
                                p["seats"].append({"body": bid})
                            votes.append({"person": pid, "vote": w})
                d = {"id": f"d-{it['EventItemId']}", "date": date, "body": bid, "title": title[:400],
                     "kind": kind_of(it.get("EventItemMatterType"), title), "topic": topic_of(title),
                     "outcome": "passed" if flag == 1 else "failed" if flag == 0 else "unknown",
                     "voteType": "rollcall" if votes else "unknown", "votes": votes, "sources": [{"id": sid}]}
                if it.get("EventItemMatterFile"):
                    d["file"] = it["EventItemMatterFile"]
                out.append(d)
        except Exception as x:
            failed += 1
            s.update(status="failed", note=str(x)[:160])
            save(root / "sources.json", items)
            continue
        (root / "text").mkdir(exist_ok=True)
        (root / "text" / f"{sid}.txt").write_text("\n".join(lines) or "(no items)", encoding="utf-8")
        s["status"] = "read"
        s.pop("note", None)
        save(root / "records" / f"{sid}.json", {"date": date, "meetings": [meeting], "decisions": out})
        save(root / "sources.json", items)
        time.sleep(a.delay)
    old = load(root / "records" / "_legistar.json", {"bodies": [], "people": []})
    for key, now in (("bodies", bodies), ("people", people)):
        known = {x["id"]: x for x in old[key]}
        for i, x in now.items():
            if key == "people" and i in known:
                x["seats"] += [q for q in known[i]["seats"] if q not in x["seats"]]
            known[i] = {**known.get(i, {}), **x}
        old[key] = list(known.values())
    save(root / "records" / "_legistar.json", old)
    save(root / "sources.json", items)
    print(f"done, {failed} meetings failed" if failed else "done")


# ----------------------------------------------------------- merge and check

def merge(root):
    town = load(root / "town.json")
    recs = [(r.get("date") or "", p.name, r) for p in sorted((root / "records").glob("*.json")) for r in [load(p)]]
    recs.sort(key=lambda x: x[:2])  # oldest first, so the newest document has the last word
    data, notes = {c: collections.OrderedDict() for c in COLLECTIONS}, []
    for _, fname, r in recs:
        if not isinstance(r, dict):
            die(f"records/{fname} must hold one object")
        extra = set(r) - set(COLLECTIONS) - {"date", "source", "note"}
        if extra:
            notes.append(f"records/{fname}: unknown keys {sorted(extra)}")
        for c in COLLECTIONS:
            for x in r.get(c, []):
                if c == "budget" and not x.get("id"):
                    x["id"] = "b-" + slug("-".join(str(x.get(k, "")) for k in ("year", "stage", "flow", "fund", "category")), 90)
                if not x.get("id"):
                    die(f"records/{fname}: a record in {c} has no id")
                was = data[c].get(x["id"])
                if was is None:
                    data[c][x["id"]] = dict(x)
                    continue
                for k, v in x.items():
                    if k in ("sources", "seats", "aliases", "decides"):
                        was[k] = was.get(k, []) + [i for i in v if i not in was.get(k, [])]
                    elif v not in (None, "", [], {}):
                        if c in ("decisions", "budget", "series", "breakdowns") and k in was and was[k] not in (None, "", [], {}) and was[k] != v:
                            notes.append(f"{x['id']}: {k} differs between documents ({str(was[k])[:50]!r} and {str(v)[:50]!r}); kept the one in records/{fname}")
                        was[k] = v
    alias = {}
    for p in data["people"].values():
        for n in p.get("aliases", []):
            alias[slug(n)] = p["id"]
    for i in [i for i in data["people"] if alias.get(i, i) != i]:
        dup, keep = data["people"].pop(i), data["people"][alias[i]]
        keep["seats"] = keep.get("seats", []) + [s for s in dup.get("seats", []) if s not in keep.get("seats", [])]
    for d in data["decisions"].values():
        for v in d.get("votes", []):
            v["person"] = alias.get(v.get("person"), v.get("person"))
    out = {"town": town, **{c: list(v.values()) for c, v in data.items()}, "sources": sources(root)}
    out["decisions"].sort(key=lambda d: d.get("date") or "", reverse=True)
    out["meetings"].sort(key=lambda d: d.get("date") or "", reverse=True)
    save(root / "dataset.json", out)
    return out, notes


def cmd_merge(a):
    out, notes = merge(Path(a.dir))
    print(", ".join(f"{len(out[c])} {c}" for c in COLLECTIONS + ["sources"]))
    for n in notes:
        print("note:", n)


def squash(t):
    t = unicodedata.normalize("NFKC", t).lower().translate(str.maketrans("‘’“”–—", "''\"\"--"))
    return re.sub(r"[\W_]+", " ", t).strip()


def km(a, b):
    p, q = math.radians(a["lat"]), math.radians(b["lat"])
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def printed(v, raw):
    """Is this number in the document, in any of the ways a table prints it?"""
    n = abs(v)
    forms = {f"{n:,.0f}", f"{n:.0f}"} if n == int(n) else set()
    forms |= {f"{n:,.2f}", f"{n:.2f}", f"{n:g}"} | ({f"{n:,.1f}"} if round(n, 1) == n else set())
    return any(re.search(rf"(?<![\d.,]){re.escape(f)}(?:\.0+)?(?![\d]|,\d|\.\d)", raw) for f in forms)


def figures(d, src, texts, text, err, warn):
    """Figures over time and split budgets: each one numeric, sourced, adding up, and found in its document."""
    def found(owner, what, v, sids):
        for sid in sids:
            text(sid)  # loads it
        raws = [texts[s] for s in sids if texts.get(s)]
        if raws and not any(printed(v, t) for t in raws):
            warn.append(f"{owner}: {what} {v:,} is not printed in {', '.join(sids)}; mark it derived and say how, or fix it")

    for x in d["series"]:
        i, own, last = x["id"], [s["id"] for s in x.get("sources", [])], None
        if not x.get("name") or not x.get("unit") or not x.get("topic"):
            err.append(f"{i}: a series needs a name, a topic and a unit")
        if x.get("derived") and not x.get("how"):
            err.append(f"{i}: worked-out figures need a how, in words a reader can follow")
        for k in ("with",):
            if x.get(k) and not any(y["id"] == x[k] for y in d["series"]):
                err.append(f"{i}: {k} {x[k]!r} is not one of the series")
        years = [str(q.get("year")) for q in x.get("points", [])]
        if not years:
            err.append(f"{i}: no points")
        if years != sorted(set(years)):
            err.append(f"{i}: years must run upward with no repeats")
        for q in x.get("points", []):
            v = q.get("value")
            if not is_num(v):
                err.append(f"{i} {q.get('year')}: value must be a plain number")
                continue
            for sid in q.get("sources", []):
                if sid not in src:
                    err.append(f"{i} {q['year']}: source {sid!r} is not in sources.json")
            if not (x.get("derived") or q.get("derived")):
                found(f"{i} {q['year']}", "the figure", v, [s for s in q.get("sources", own) if s in src])
            if last and not (q.get("note") or q.get("mark")) and x["unit"] != "percent" and not 0.6 < v / last < 1.67:
                warn.append(f"{i} {q['year']}: jumps from {last:,} to {v:,}; check it, then explain it in a note")
            last = v or None
    for x in d["activity"]:
        i, sids, years = x["id"], [s["id"] for s in x.get("sources", []) if s["id"] in src], x.get("years") or []
        if not x.get("name") or not x.get("topic") or not years or not x.get("rows"):
            err.append(f"{i}: counts need a name, a topic, years and rows")
        if x.get("derived") and not x.get("note"):
            err.append(f"{i}: counts we made ourselves need a note that says how")
        for q in x.get("rows", []):
            if len(q.get("values", [])) != len(years):
                err.append(f"{i}: {q.get('label')!r} has {len(q.get('values', []))} values for {len(years)} years")
            for v in q.get("values", []):
                if v is None:
                    continue
                if not is_num(v):
                    err.append(f"{i}: {q.get('label')!r}: {v!r} must be a plain number, or null when not given")
                elif not x.get("derived"):
                    found(i, q["label"], v, sids)
    for x in d["breakdowns"]:
        i, sids, parts = x["id"], [s["id"] for s in x.get("sources", [])], x.get("parts", [])
        if not x.get("name") or not x.get("topic") or not is_num(x.get("total")):
            err.append(f"{i}: a breakdown needs a name, a topic and a total")
            continue
        found(i, "the total", x["total"], sids)
        for key, want in (("amount", x["total"]), ("compare", x.get("compareTotal"))):
            got = sum(q.get(key) or 0 for q in parts)
            if want is not None and abs(got - want) > max(2, len(parts)):
                err.append(f"{i}: {key} parts add to {got:,.0f}, the total is {want:,.0f}")
        for q in parts:
            lines = q.get("lines", [])
            got = sum(l["amount"] for l in lines)
            if lines and abs(got - q["amount"]) > max(2, len(lines)):
                err.append(f"{i}: lines in {q['label']!r} add to {got:,.0f}, the part says {q['amount']:,.0f}")
            if not q.get("derived"):
                for l in lines or [q]:
                    if not l.get("derived"):
                        found(i, l["label"], l["amount"], sids)


def validate(root):
    d, notes = merge(root)
    err, warn = [], list(notes)
    ids, dup = {}, collections.Counter()
    for c in COLLECTIONS + ["sources"]:
        for x in d[c]:
            dup[x["id"]] += 1
            ids[x["id"]] = c
    err += [f"id {i} is used {n} times" for i, n in dup.items() if n > 1]
    src = {s["id"]: s for s in d["sources"]}
    texts = {}

    def text(sid, page=None):
        if sid not in texts:
            f = root / "text" / f"{sid}.txt"
            texts[sid] = f.read_text("utf-8") if f.exists() else None
        t = texts[sid]
        if t is None:
            return None
        if page:
            m = re.search(rf"=== page {int(page)} ===\n(.*?)(?==== page \d+ ===|\Z)", t, re.S)
            return squash(m[1]) if m else ""
        return squash(re.sub(r"=== page \d+ ===", " ", t))

    def ref(owner, key, value, want):
        if value and ids.get(value) != want:
            err.append(f"{owner}: {key} {value!r} is not one of the {want}")

    quotes = unver = 0
    for c in COLLECTIONS:
        for x in d[c]:
            i = x["id"]
            for (cc, k), allowed in ENUMS.items():
                if cc == c and x.get(k) is not None and x[k] not in allowed:
                    err.append(f"{i}: {k} {x[k]!r} is not one of {sorted(allowed)}")
            if c not in ("people", "obituaries") and not x.get("sources"):
                (err if c in ("decisions", "projects", "budget", "series", "breakdowns", "activity") else warn).append(f"{i}: no source")
            for s in x.get("sources", []):
                ref(i, "source", s.get("id"), "sources")
                if c != "meetings" and s.get("id") in src and src[s["id"]]["status"] not in READ:
                    warn.append(f"{i}: cites {s['id']}, which is marked {src[s['id']]['status']}")
                if s.get("quote"):
                    t = text(s["id"], s.get("page"))
                    if t is None:
                        unver += 1
                    elif squash(s["quote"]) in t:
                        quotes += 1
                    elif s.get("page") and squash(s["quote"]) in (text(s["id"]) or ""):
                        err.append(f"{i}: quote is in {s['id']} but not on page {s['page']}")
                    else:
                        err.append(f"{i}: quote not found in {s['id']}: {s['quote'][:70]!r}")
            for k in ("date", "nextDate"):
                if x.get(k) and not is_date(x[k]):
                    err.append(f"{i}: {k} {x[k]!r} is not YYYY-MM-DD")
    for x in d["bodies"]:
        ref(x["id"], "reportsTo", x.get("reportsTo"), "bodies")
        if not x.get("power"):
            warn.append(f"{x['id']}: body has no power (final, advisory or administrative)")
    for x in d["people"]:
        for s in x.get("seats", []):
            ref(x["id"], "seat body", s.get("body"), "bodies")
    for x in d["meetings"]:
        ref(x["id"], "body", x.get("body"), "bodies")
        if x.get("status") == "upcoming" and (x.get("date") or "9") < d["town"]["asOf"]:
            warn.append(f"{x['id']}: marked upcoming but its date has passed")
    period = d["town"]["period"]
    for x in d["decisions"]:
        i = x["id"]
        for k in ("date", "body", "title", "outcome"):
            if not x.get(k):
                err.append(f"{i}: no {k}")
        ref(i, "body", x.get("body"), "bodies")
        if x.get("outcome") == "passed" and any(b["id"] == x.get("body") and b.get("power") == "advisory" for b in d["bodies"]):
            warn.append(f"{i}: an advisory board's vote is marked passed; use recommended if it was advice")
        ref(i, "project", x.get("project"), "projects")
        if is_date(x.get("date")) and not period["from"] <= x["date"] <= period["to"]:
            warn.append(f"{i}: {x['date']} is outside the period")
        seen, count = set(), collections.Counter()
        for v in x.get("votes", []):
            ref(i, "voter", v.get("person"), "people")
            if v.get("vote") not in VOTES:
                err.append(f"{i}: vote {v.get('vote')!r} is not one of {sorted(VOTES)}")
            if v.get("person") in seen:
                err.append(f"{i}: {v['person']} is counted twice")
            seen.add(v.get("person"))
            count[v.get("vote")] += 1
        t = x.get("tally")
        if t and x.get("votes"):
            for k in ("yes", "no", "abstain"):
                # minutes often give "4-1, Brandt opposed": fewer names than votes is fine, more is not
                if k in t and (t[k] < count[k] or x.get("voteType") == "rollcall" and t[k] != count[k]):
                    err.append(f"{i}: tally says {t[k]} {k}, the named votes say {count[k]}")
        yes, no = (t or count).get("yes", 0), (t or count).get("no", 0)
        if yes + no and x.get("outcome") == "passed" and yes <= no:
            warn.append(f"{i}: passed with {yes} yes and {no} no; check it")
        if yes + no and x.get("outcome") == "failed" and yes > no:
            warn.append(f"{i}: failed with {yes} yes and {no} no; right only if it needed a supermajority")
    c0 = d["town"].get("center")
    for x in d["projects"]:
        if ("lat" in x) != ("lon" in x):
            err.append(f"{x['id']}: needs both lat and lon, or neither")
        elif "lat" in x and c0 and km(x, c0) > 40:
            err.append(f"{x['id']}: {km(x, c0):.0f} km from the town center; wrong coordinates?")
        elif "lat" not in x:
            warn.append(f"{x['id']}: no coordinates, so it is listed but not on the map")
        if not x.get("name") or not x.get("status"):
            err.append(f"{x['id']}: needs a name and a status")
    totals = collections.defaultdict(lambda: [0, None])
    for x in d["budget"]:
        if not isinstance(x.get("amount"), (int, float)) or isinstance(x.get("amount"), bool):
            err.append(f"{x['id']}: amount must be a plain number")
            continue
        k = (x.get("year"), x.get("stage"), x.get("flow"), x.get("fund", ""))
        if x.get("total"):
            totals[k][1] = x["amount"]
        else:
            totals[k][0] += x["amount"]
    for k, (s, t) in sorted(totals.items(), key=str):
        name = " ".join(str(v) for v in k if v)
        if t is None:
            warn.append(f"budget {name}: no stated total to check the lines against")
        elif s and abs(s - t) > max(1, abs(t) * 0.001):
            err.append(f"budget {name}: lines add to {s:,.0f}, the document says {t:,.0f}")
    figures(d, src, texts, text, err, warn)
    for x in d["obituaries"]:  # a wrong entry here says that a living person has died
        i = x["id"]
        for k in ("name", "date", "url", "publisher", "residence", "checked"):
            if not x.get(k):
                err.append(f"{i}: no {k}" + ("; open the notice itself before listing anyone" if k in ("residence", "checked") else ""))
        if x.get("url") and not str(x["url"]).startswith("https://"):
            err.append(f"{i}: url must be the published notice, https")
        if set(x) - {"id", "name", "date", "url", "publisher", "residence", "checked"}:
            err.append(f"{i}: list only the name, date, publisher and link, nothing else from the notice")
        if is_date(x.get("date")) and x["date"] > d["town"]["asOf"]:
            err.append(f"{i}: died after the edition's date")
    for x in d["pathways"]:
        for st in x.get("steps", []):
            ref(x["id"], "step body", st.get("body"), "bodies")
    for f in d["town"].get("findings", []):
        if not f.get("refs"):
            err.append(f"finding has no refs: {f.get('text', '')[:60]!r}")
        for r in f.get("refs", []):
            if r not in ids:
                err.append(f"finding cites unknown record {r!r}")
    if not d["town"].get("headline"):
        warn.append("town.json has no headline yet")
    for s in d["sources"]:
        if s["status"] not in SOURCE_STATUS or s.get("type") not in SOURCE_TYPES:
            err.append(f"source {s['id']}: bad status or type")
        if s["status"] in ("read", "motions", "figures") and not (root / "text" / f"{s['id']}.txt").exists():
            err.append(f"source {s['id']}: marked {s['status']} but has no text")
    return d, err, warn, quotes, unver


def show(label, rows, n=40):
    for r in rows[:n]:
        print(f"{label}: {r}")
    if len(rows) > n:
        print(f"{label}: ... and {len(rows) - n} more")


def cmd_validate(a):
    _, err, warn, q, u = validate(Path(a.dir))
    show("ERROR", err)
    show("warn", warn)
    print(f"{len(err)} errors, {len(warn)} warnings, {q} quotes confirmed in the source text, {u} that could not be checked")
    sys.exit(1 if err else 0)


def cmd_status(a):
    root = Path(a.dir)
    items, town = sources(root), load(root / "town.json")
    table = collections.defaultdict(collections.Counter)
    latest = {}
    for s in items:
        k = (s.get("body") or "-", s.get("type") or "-")
        table[k][s["status"]] += 1
        if s["status"] in READ and s.get("date"):
            latest[k] = max(latest.get(k, ""), s["date"])
    print(f"{town['name']}, {town['period']['from']} to {town['period']['to']}")
    for k in sorted(table):
        n = sum(table[k].values())
        print(f"  {k[0]:<28} {k[1]:<9} {n:>4}  " + ", ".join(f"{v} {s}" for s, v in table[k].items())
              + (f"  latest {latest[k]}" if k in latest else ""))
    todo = [s["id"] for s in items if s["status"] == "fetched"]
    if todo:
        print(f"next to read ({len(todo)}): " + ", ".join(todo[:12]))


# ------------------------------------------------------------------ building

def compare(root, d):
    """What is new since the last earlier edition. Each build leaves a small snapshot in editions/."""
    now = d["town"]["asOf"]
    snap = {"asOf": now, "decisions": [x["id"] for x in d["decisions"]],
            "projects": {x["id"]: x["status"] for x in d["projects"]}}
    folder = root / "editions"
    folder.mkdir(exist_ok=True)
    save(folder / f"{now}.json", snap)
    earlier = sorted(f for f in folder.glob("*.json") if f.stem < now)
    if not earlier:
        return None
    old = load(earlier[-1])
    known = set(old["decisions"])
    items = []
    for x in d["projects"]:
        was = old["projects"].get(x["id"])
        if was is None:
            items.append({"id": x["id"], "what": "New project"})
        elif was != x["status"]:
            items.append({"id": x["id"], "what": f"Was {was}, now {x['status']}"})
    for x in sorted(d["decisions"], key=lambda x: x["date"], reverse=True):
        if x["id"] not in known:
            day = dt.date.fromisoformat(x["date"])
            items.append({"id": x["id"], "what": f"{x['outcome'].capitalize()} {day:%b} {day.day}"})
    return {"since": old["asOf"], "items": items}


def fill_in(template, words, data):
    fill = {**words, **{f"__FONT:{f.name}__": base64.b64encode(f.read_bytes()).decode() for f in (HERE.parent / "assets").glob("*.woff2")},
            "__DATA__": json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")}
    # one pass, so that nothing in the records is mistaken for a placeholder
    return re.sub("|".join(fill), lambda m: fill[m[0]], template)


def render(d):
    """The town page for data that has passed the checks."""
    town = d["town"]
    place = town["name"] + (f", {town['state']}" if town.get("state") else "")
    return fill_in((HERE.parent / "assets" / "explorer.html").read_text(encoding="utf-8"), {
        "__TITLE__": html.escape(f"{town['name']} X-ray"),
        "__ABOUT__": html.escape(f"What is planned in {place}, who decides, how they vote and where the money goes, from the public record.")}, d)


def cmd_build(a):
    root = Path(a.dir)
    d, err, warn, *_ = validate(root)
    if err:
        show("ERROR", err)
        die("fix these first; the explorer never ships facts that failed a check")
    for s in d["sources"]:  # local paths are of no use to a reader
        s.pop("file", None)
        if not str(s.get("url", "")).startswith(("https://", "http://")):
            s.pop("url", None)
    changes = compare(root, d)
    if changes:
        d["changes"] = changes
    beside = load(root / "compare.json", {})  # written by state-build when the town is part of a state
    if beside:
        d["compare"] = beside
    for s in d["sources"]:
        s.pop("figs", None)
    for x in d["obituaries"]:
        x.pop("residence", None)
        x.pop("checked", None)
    page = render(d)
    site = root / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text(page, encoding="utf-8")
    (site / ".nojekyll").write_text("")  # tells GitHub Pages to serve the file as it is
    print(f"{site}/index.html is the whole site: one file, {len(page.encode()) // 1024} KB, {len(warn)} warnings")


def copy_records(root, data):
    """All that may be published of a town's folder: the records, not the documents."""
    inside = data.resolve() == root.resolve()  # working in the repository itself
    for f in () if inside else ("town.json", "sources.json"):
        shutil.copy(root / f, data / f)
    for f in () if inside else ("recipe.json", "recipe-state.json", "compare.json"):
        if (root / f).exists():
            shutil.copy(root / f, data / f)
    for d, kind in () if inside else (("records", "*.json"), ("editions", "*.json"), ("runs", "*.json"), ("recipe", "*.py")):
        if not (root / d).is_dir():
            continue
        (data / d).mkdir(exist_ok=True)
        keep = {f.name for f in (root / d).glob(kind)}
        for f in (data / d).glob(kind):
            if f.name not in keep:
                f.unlink()
        for f in keep:
            shutil.copy(root / d / f, data / d / f)


def cmd_export(a):
    """The page at the top, where GitHub Pages looks for it, and the records in data/.

    The documents and their text stay behind: they are the town's, they are large, and minutes
    hold the names and addresses of residents who only spoke at a meeting."""
    root, repo = Path(a.dir), Path(a.repo)
    cmd_build(a)
    data = repo / "data"
    data.mkdir(parents=True, exist_ok=True)
    for f in ("index.html", ".nojekyll"):
        shutil.copy(root / "site" / f, repo / f)
    copy_records(root, data)
    ignore = repo / ".gitignore"
    lines = ignore.read_text().splitlines() if ignore.exists() else []
    lines += [x for x in ("data/docs/", "data/text/", "data/site/", "data/dataset.json", "data/repair/", "__pycache__/") if x not in lines]
    ignore.write_text("\n".join(lines) + "\n")
    print(f"{repo}: index.html for GitHub Pages, data/ with {len(list((data / 'records').glob('*.json')))} record files")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, *args):
        s = sub.add_parser(name)
        s.add_argument("dir")
        for flags, kw in args:
            s.add_argument(*flags, **kw)
        s.set_defaults(fn=fn)

    o = lambda *f, **k: (f, k)
    today = dt.date.today()
    delay = o("--delay", type=float, default=0.5)
    cmd("init", cmd_init, o("--name", required=True), o("--state", default=""), o("--currency", default="USD"),
        o("--distance", choices=["mi", "km"], default="mi"),
        o("--from", dest="start", default=(today - dt.timedelta(days=730)).isoformat()),
        o("--to", dest="end", default=(today + dt.timedelta(days=120)).isoformat()))
    cmd("harvest", cmd_harvest, o("url"), o("--type", default="minutes", choices=sorted(SOURCE_TYPES)), o("--body"), o("--match"))
    cmd("add", cmd_add, o("--url"), o("--file"), o("--title", required=True), o("--type", default="other"), o("--body"), o("--date"))
    cmd("fetch", cmd_fetch, o("--limit", type=int, default=200), o("--missing", action="store_true"), delay)
    cmd("legistar", cmd_legistar, o("client"), o("--token"), o("--refresh", action="store_true"),
        o("--delay", type=float, default=0.1))
    import reading, refresh
    cmd("ocr", cmd_ocr)
    cmd("recipe", refresh.cmd_recipe, o("--site", help="the town's official website"), o("--school", help="school district, if named differently"))
    cmd("refresh", refresh.cmd_refresh, o("--only", action="append", help="run just this step"), o("--dry", action="store_true", help="change nothing"),
        o("--baseline", action="store_true", help="for a town made by hand: learn what is there, add nothing"))
    cmd("review", refresh.cmd_review)
    cmd("digest", reading.cmd_digest, o("ids", nargs="*"))
    cmd("find", reading.cmd_find, o("pattern"), o("--source"), o("--around", type=int, default=120), o("--max", type=int, default=40))
    cmd("mark", cmd_mark, o("source"), o("status"), o("--note"))
    for n, f in (("status", cmd_status), ("merge", cmd_merge), ("validate", cmd_validate), ("build", cmd_build)):
        cmd(n, f)
    cmd("export", cmd_export, o("repo"))
    import state
    cmd("state-init", state.cmd_init, o("--state", help="two letters: list every city and town"), o("--towns", help='only these: "Name, ST; Name, ST"'),
        o("--name"), o("--sample", help="one sentence that says why this is not a real state"), o("--kinds", help="keep only these, such as city,town"))
    only = o("--only", action="append", help="this town's id; repeat for more")
    cmd("state-run", state.cmd_run, only, o("--limit", type=int, help="stop after this many towns"), o("--again", action="store_true", help="also towns already run for this edition"))
    cmd("state-add", state.cmd_add, o("town"), o("folder"), o("--url", help="where that town's page is published"))
    cmd("state-status", state.cmd_status)
    cmd("state-build", state.cmd_build, o("--local", action="store_true", help="link to the pages built here, also for towns published elsewhere"),
        o("--as-of", help="YYYY-MM-DD: the pages as they stood on that day, from the database"))
    cmd("state-load", state.cmd_load, o("--town"), o("--page", help="load this built page, such as an older one, for --town"))
    cmd("state-export", state.cmd_export, o("repo"))
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
