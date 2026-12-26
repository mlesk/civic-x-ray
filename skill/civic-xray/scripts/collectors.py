"""Collectors: the parts of a run that need no reading. Each one asks a known system a known question.

A collector is a function `name(ctx, **args)` that returns what it found and saves nothing:

  {"documents": [{"url", "title", "type", "body", "date"}],      new files to read
   "texts":     [{"id", "url", "title", "type", "date", "text" or "raw"}],   sources that feed a chart
   "series": [...], "breakdowns": [...],                          as in references/records.md
   "remove": [ids], "notes": [lines for the person who runs it]}

It raises Broken when the answer isn't what it knows how to read. `refresh.py` checks the result,
saves it, and decides what to do about a failure. A town can bring its own collector: a file
`recipe/<step>.py` with a function `collect(ctx, **args)`, written against this same contract.
"""
import datetime as dt
import html
import http.cookiejar
import json
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import xray


class Trouble(Exception):
    """Base for the three ways a source fails. They need different answers, so keep them apart."""


class Broken(Trouble):
    """It answered, but not with what we know how to read: the page moved or changed. Rebuild the step."""


class Blocked(Trouble):
    """It refuses us, or this machine's network does. New code won't help; a person has to allow it."""


class Down(Trouble):
    """No proper answer at the moment. Try again later."""


class Context:
    """What a collector may use: the town, the clock, polite requests, and what was learned last time."""

    def __init__(self, root, step, learned=None, delay=0.5):
        self.root, self.step, self.delay = root, step, delay
        self.town = xray.load(root / "town.json")
        self.today = dt.date.today()
        self.period = self.town["period"]
        self.sources = xray.sources(root)
        self.learned = dict(learned or {})  # ids and addresses found earlier; empty means look them up afresh
        self.log = []                       # (address, answer) for the repair note
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.opener.addheaders = [("User-Agent", xray.UA)]

    def get(self, url, data=None, tries=3):
        """The body of a page as bytes. `data` makes it a POST."""
        if data is not None:
            data = urllib.parse.urlencode(data, doseq=True).encode()
        url = urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]")
        last = None
        for attempt in range(tries):
            try:
                with self.opener.open(url, data=data, timeout=60) as r:
                    raw = r.read()
                self.log.append((url, raw))
                time.sleep(self.delay)
                return raw
            except urllib.error.HTTPError as e:
                self.log.append((url, f"HTTP {e.code}".encode()))
                if e.code in (401, 403, 407, 451):
                    raise Blocked(f"{url} answered {e.code}") from e
                if e.code not in (429, 500, 502, 503, 504):
                    raise Broken(f"{url} answered {e.code}") from e
                last = e
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if re.search(r"tunnel connection failed: 40[37]", str(e), re.I):
                    raise Blocked(f"this machine's network does not allow {urllib.parse.urlparse(url).netloc}") from e
                last = e
            if attempt < tries - 1:
                time.sleep(2 * 2 ** attempt)
        raise Down(f"{url}: {last}")

    def page(self, url, data=None, tries=3):
        return self.get(url, data, tries).decode("utf-8", "replace")

    def json(self, url):
        raw = self.get(url)
        try:
            return json.loads(raw)
        except ValueError as e:
            raise Broken(f"{url} did not answer with JSON") from e

    def years(self):
        """Years to ask for: all of the period the first time, later only those that can still change."""
        first, last = int(self.period["from"][:4]), max(int(self.period["to"][:4]), self.today.year)
        since = self.learned.get("since")
        if since:
            first = max(first, int(since[:4]) - (since[5:7] <= "04"))  # winter minutes are posted late
        return range(first, last + 1)


# ------------------------------------------------------------------- helpers

def strip(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def table(page):
    """Every row of every table on a page, as lists of cell texts."""
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    return [[strip(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
            for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.S | re.I)]


def number(s):
    """'$1,234.50' to 1234.5, whole numbers to int, anything else to None."""
    s = re.sub(r"[$,%\s]", "", s or "")
    if not re.fullmatch(r"[-−+]?\d+(\.\d+)?", s):
        return None
    v = float(s.replace("−", "-"))
    return int(v) if v == int(v) else v


def same(a, b):
    """Names of places and boards, compared without case, punctuation or a trailing abbreviation."""
    f = lambda s: re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", "", s).lower()).strip()
    return f(a) == f(b)


def links(page, base):
    for m in re.finditer(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", page, re.I | re.S):
        href = urllib.parse.urljoin(base, html.unescape(m[1]).strip())
        if href.startswith("http"):
            yield href, strip(m[2])


def pdf_pages(raw):
    if raw[:5] != b"%PDF-":
        raise Broken("expected a PDF and got something else")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(raw)
        f.flush()
        r = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True)
    if r.returncode:
        raise Broken("the PDF could not be read")
    return r.stdout.decode("utf-8", "replace").rstrip("\f").split("\f")


def fmt(v):
    return f"{v:,}" if isinstance(v, int) else f"{v:,.2f}"


def point(year, value, source, **more):
    return {"year": str(year), "value": value, "sources": [source], **more}


def series(sid, name, topic, unit, points, plain, **more):
    used = list(dict.fromkeys(s for p in points for s in p["sources"]))
    return {"id": "s-" + sid, "name": name, "topic": topic, "unit": unit, "plain": plain, **more,
            "points": points, "sources": [{"id": s} for s in used[-2:]]}


# ------------------------------------------------------- lists of documents

def civicplus(ctx, site, boards, agendas=45):
    """CivicPlus Agenda Center. `boards` maps the board's name on the site to its id in the records.

    Minutes for the whole period; agendas from `agendas` days ago on, unless the minutes are there already."""
    site = site.rstrip("/")
    cats = ctx.learned.get("categories")
    if not cats:
        home = ctx.page(site + "/AgendaCenter")
        cats = {strip(m[2]): m[1] for m in re.finditer(r"aria-controls=\"category-panel-(\d+)\"[^>]*>(.*?)</h2>", home, re.S)}
        if not cats:
            raise Broken("no list of boards on the Agenda Center page")
    ctx.learned["categories"] = cats
    out = []
    since = (ctx.today - dt.timedelta(days=agendas)).isoformat()
    for name, body in boards.items():
        cat = next((c for n, c in cats.items() if same(n, name)), None)
        if cat is None:
            raise Broken(f"the board {name!r} is not on the Agenda Center page")
        for year in ctx.years():
            page = ctx.page(site + "/AgendaCenter/UpdateCategoryList", {"year": year, "catID": cat})
            rows = re.findall(r"<tr[^>]*catAgendaRow.*?</tr>", page, re.S)
            if not rows and len(page) > 200 and "ViewFile" in page:
                raise Broken(f"the list for {name} has documents but no rows we can read")
            for row in rows:
                for kind, mdy, num in dict.fromkeys(re.findall(r"/AgendaCenter/ViewFile/(Agenda|Minutes)/_(\d{8})-(\d+)", row)):
                    date = f"{mdy[4:]}-{mdy[:2]}-{mdy[2:4]}"
                    if not xray.is_date(date) or not ctx.period["from"] <= date <= ctx.period["to"] or kind == "Agenda" and date < since:
                        continue
                    out.append({"url": f"{site}/AgendaCenter/ViewFile/{kind}/_{mdy}-{num}", "type": kind.lower(),
                                "body": body, "date": date, "title": f"{strip(name)} {kind.lower()}, {date}"})
    held = {(d["body"], d["date"]) for d in out if d["type"] == "minutes"}
    return {"documents": [d for d in out if d["type"] == "minutes" or (d["body"], d["date"]) not in held],
            "boards": sorted(cats)}


def clerkbase(ctx, client, folders, start=None):
    """ClerkBase (clerkshq.com). `folders` maps a pattern for the folder path to a board id.

    `start` names the branches to open first, such as "Town_Council,". Without it, or when they no longer
    hold anything, the whole tree is searched, which takes a few minutes."""
    base, years = "https://clerkshq.com", {str(y) for y in ctx.years()}

    def walk(front):
        out, seen, dead, tops = [], set(), {}, set()
        for depth in range(5):
            deeper = []
            for path in front:
                parent = path.rstrip(",").rpartition(",")[0]
                if parent and dead.get(parent, 0) > 2:
                    continue  # these are documents listed as folders; none of them opens
                body = next((b for pat, b in folders.items() if re.search(pat, path)), None)
                try:
                    page = ctx.page(f"{base}/toc/{client}?path={urllib.parse.quote(path, safe=',')}", tries=3 if body and depth < 3 else 1)
                except (Down, Broken):
                    if body and depth < 3 and not dead.get(parent):
                        raise
                    dead[parent] = dead.get(parent, 0) + 1
                    continue
                for a in re.findall(r"<a\b[^>]*>", page):
                    at = {k: html.unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', a)}
                    sub, href = at.get("data-path"), at.get("href")
                    if href and body:
                        date = xray.guess_date(re.sub(r"\.\s*", ". ", at.get("title") or ""))
                        if date and date[:4] in years and ctx.period["from"] <= date <= ctx.period["to"]:
                            kind = "agenda" if re.search(r"ag\d?\.\w+$", href) else "minutes"
                            out.append({"url": urllib.parse.urljoin(base, href), "type": kind, "body": body, "date": date, "title": at["title"]})
                            tops.add(path.split(",")[0] + ",")
                    elif sub and sub not in seen and not body:
                        y = re.findall(r"(?:19|20)\d\d", sub)
                        if not y or y[-1] in years:
                            seen.add(sub)
                            deeper.append(sub)
                    elif sub and sub not in seen and re.search(r"(?:19|20)\d\d", sub) and re.findall(r"(?:19|20)\d\d", sub)[-1] in years:
                        seen.add(sub)  # a board's folder with one folder a year
                        deeper.append(sub)
            front = deeper
        return out, sorted(tops)

    out, tops = walk(ctx.learned.get("roots") or start or [])
    if len({d["body"] for d in out}) < len(set(folders.values())) and not ctx.learned.get("roots"):
        front = [html.unescape(p) for p in re.findall(r'data-path="([^"]+)"', ctx.page(f"{base}/{client}"))]
        if not front:
            raise Broken("no folders on the town's ClerkBase page")
        out, tops = walk(front)
    if not out:
        raise Broken("the folders no longer hold any dated document")
    ctx.learned["roots"] = tops  # next time, open only the branches that matter
    return {"documents": out}


def ri_meetings(ctx, boards, agendas=45, minutes=True):
    """Rhode Island open meetings site. `boards` maps the public body's full name there to a board id.

    `minutes=False` takes agendas only, for a board whose minutes come from another place."""
    base, out, posted = "https://opengov.sos.ri.gov", [], set()
    ids, done = ctx.learned.setdefault("entities", {}), ctx.learned.setdefault("meetings", {})
    since = (ctx.today - dt.timedelta(days=agendas)).isoformat()
    years = {str(y) for y in ctx.years()}
    for name, body in boards.items():
        if name not in ids:
            raw = ctx.get(base + "/OpenMeetingsPublic/SuggestSearchPublicPostingEntity/", {"value": name})
            try:
                hit = next((x for x in json.loads(raw) if same(x["Description"], name)), None)
            except (ValueError, KeyError, TypeError) as e:
                raise Broken("the search for public bodies answers in a new way") from e
            if not hit:
                raise Broken(f"no public body named {name!r}")
            ids[name] = hit["uniqueID"]
        page = ctx.page(f"{base}/OpenMeetingsPublic/OpenMeetingDashboard?EntityID={ids[name]}")
        found = set(re.findall(r"ViewMeetingDetails\((\d+)\)'>\s*<div id='hdn(?:Next|)Date[^>]*>(\d{8})", page)) \
            | set(re.findall(r"ViewMeetingDetails\((\d+)\)'><div[^>]*>(\d{8})\d{6}", page))
        if not found:
            raise Broken(f"no meetings on the page of {name}")
        for mid, d in sorted(found, key=lambda x: x[1]):
            date = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            if date[:4] not in years or not ctx.period["from"] <= date <= ctx.period["to"]:
                continue
            files = done.get(mid)
            if not (files and files.get("minutes")):  # with minutes posted, nothing more will come
                page = ctx.page(f"{base}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={mid}")
                paths = [html.unescape(p).replace("\\\\", "\\") for p in re.findall(r"DownloadMeetingFiles\('([^']+)'\)", page)]
                text = strip(page)
                files = {"date": date, "off": bool(re.search(r"cancel+ed on|been cancel|Annual Calendar: Yes", text, re.I)),
                         "minutes": next((p for p in paths if "Minutes" in p), None),
                         "agenda": next((p for p in paths if "Notices" in p), None)}
                done[mid] = files
            kind = "minutes" if files["minutes"] else "agenda"
            if kind == "minutes" and not minutes:
                continue
            if files[kind] in posted:
                continue  # minutes are often attached again to the meeting that approved them
            if files[kind] and (kind == "minutes" or date >= since and not files["off"]):
                posted.add(files[kind])
                out.append({"url": f"{base}/Common/DownloadMeetingFiles?FilePath={urllib.parse.quote(files[kind])}",
                            "type": kind, "body": body, "date": date, "title": f"{name} {kind}, {date}"})
    return {"documents": out}


def link_list(ctx, pages, match, type="other", body=None, follow=None, depth=1):
    """Documents linked from ordinary pages. `follow` opens the subpages whose link matches it, `depth` levels down."""
    out, todo, seen = [], [(p, 0) for p in pages], set()
    host = lambda u: urllib.parse.urlparse(u).netloc.removeprefix("www.")
    home, years = {host(p) for p in pages}, {y for y in range(int(ctx.period["from"][:4]), int(ctx.period["to"][:4]) + 1)}
    while todo and len(seen) < 80:
        url, level = todo.pop(0)
        if url in seen:
            continue
        seen.add(url)
        for href, label in links(ctx.page(url), url):
            href = href.split("#")[0]
            if re.search(match, urllib.parse.unquote(href) + " " + label, re.I):
                date = xray.guess_date(label) or xray.guess_date(href)
                if not date or ctx.period["from"] <= date <= ctx.period["to"]:
                    out.append({"url": href, "type": type, "body": body, "date": date, "title": label or href.rsplit("/", 1)[-1]})
            elif follow and level < depth and host(href) in home and re.search(follow, href + " " + label, re.I):
                said = {int(y) for y in re.findall(r"20\d\d", href + " " + label)}
                if said and not said & years:
                    continue
                href = re.sub(r"^https?://[^/]+", re.match(r"https?://[^/]+", url)[0], href)
                todo.append((href, level + 1))
    if not out:
        raise Broken("none of the pages has a matching link")
    return {"documents": out}


def legistar(ctx, client, token=None):
    """Legistar: meetings and roll calls as data. It writes its own records, one per meeting."""
    import argparse
    try:
        xray.cmd_legistar(argparse.Namespace(dir=str(ctx.root), client=client, token=token, refresh=False, delay=0.1))
    except urllib.error.HTTPError as e:
        raise (Blocked if e.code in (401, 403) else Broken)(f"Legistar answered {e.code} for {client!r}") from e
    except urllib.error.URLError as e:
        raise Down(str(e)) from e
    except (ValueError, KeyError) as e:
        raise Broken(f"Legistar answers in a new way: {e!r}") from e
    return {"documents": [], "own": True}


# ------------------------------------------------- one row a year, any state

def table_rows(ctx, row, sets):
    """State tables that come out as one file a year (or a quarter) with a row per town.

    Each set: {"id": "tax-rates-{year}", "title": ..., "date": "{prev}-12-31", "header": regex that must be in the file,
               "index": page and "link": regex with (?P<year>..)   or   "url": address with {year} and "first": year,
               "quarters": [names for {q} in the address],   if it comes out by quarter
               "numbers": regex for a figure in this table (default: any number),
               "columns": {series id: position}, "words": {series id: name, topic, unit and the rest for a first run}}
    A position counts the figures in the town's row from 0, or from the end if negative. {"row": other row, "at": position}
    takes a statewide figure from the same file. Files already in the ledger are not fetched again, except the newest,
    in case it was corrected."""
    texts, points, words, notes = [], {}, {}, []
    have = {s["id"] for s in ctx.sources}
    for st in sets:
        todo, names = {}, st.get("quarters") or [None]
        say = lambda t, y, n: t.format(year=y, prev=y - 1, q=n and names[n - 1], n=n, month=n and f"{3 * n:02d}", last=n and (31, 30, 30, 31)[n - 1])
        if st.get("index"):
            for href, label in links(ctx.page(st["index"]), st["index"]):
                m = re.search(st["link"], urllib.parse.unquote(href) + " " + label, re.I)
                if m:
                    y = m["year"]
                    todo.setdefault((int(y) + 2000 if len(y) == 2 else int(y), 0), href)
            if not todo:
                raise Broken(f"{st['index']} has no link that matches {st['link']!r}")
        else:
            now = (ctx.today.year, (ctx.today.month + 2) // 3 if st.get("quarters") else 0)
            todo = {(y, n): say(st["url"], y, n) for y in range(st.get("first", ctx.today.year - 1), ctx.today.year + 1)
                    for n in (range(1, len(names) + 1) if st.get("quarters") else [0]) if (y, n) < now}
        ids = {k: say(st["id"], *k) for k in todo}
        known = [k for k in ids if ids[k] in have]
        def read(k):
            raw = ctx.get(todo[k])
            text = "\n".join(pdf_pages(raw))
            head = say(st.get("header", ""), *k)
            if not re.search(head, text, re.I):
                raise Broken(f"{ids[k]}: the heading {head!r} is not in the file")

            def pick(name, at):
                line = next((l for l in text.splitlines() if re.search(rf"^\W*(?:\d+\s+)?{re.escape(name)}\d?(?=\s|$)", l, re.I)
                             and len(re.findall(r"\d[\d,.]*", l)) > 2), None)
                if line is None:
                    raise Broken(f"{ids[k]}: no row for {name}")
                nums = [number(v) for v in re.findall(st.get("numbers", r"\d[\d,]*(?:\.\d+)?"),
                                                      line[re.search(re.escape(name), line, re.I).end():])]
                try:
                    return nums[at]
                except IndexError:
                    raise Broken(f"{ids[k]}: the row for {name} has only {len(nums)} figures") from None

            return raw, {s: pick(c["row"], c["at"]) if isinstance(c, dict) else pick(row, c) for s, c in st["columns"].items()}

        after, wait = {}, True
        for k in sorted(todo, reverse=True):
            if known and k < max(known):
                break  # read before, or left out on purpose
            y, n = k
            try:
                raw, got = read(k)
                odd = [s for s, v in got.items() if after.get(s) and not n and not 0.5 < v / after[s] < 2]
                if odd:
                    raise Broken(f"{ids[k]}: {', '.join(odd)} is nothing like the year after")
            except Broken as e:
                if wait and not st.get("index") and k not in known:
                    notes.append(f"{ids[k]}: not posted yet")  # the newest one is often still to come
                    if k < (ctx.today.year - 1, 0):
                        raise
                    continue
                if wait or k in known:
                    raise
                notes.append(f"older layout, read it by hand: {e}")  # the format changes over the decades
                continue
            wait, after = False, {**after, **got}
            for s, v in got.items():
                points.setdefault(s, []).append(point(f"{y} Q{n}" if n else y, v, ids[k]))
                words[s] = st.get("words", {}).get(s, {})
            texts.append({"id": ids[k], "url": todo[k], "title": say(st["title"], y, n), "type": "statistics",
                          "date": say(st["date"], y, n), "raw": raw, "ext": ".pdf"})
    for p in points.values():
        p.sort(key=lambda q: q["year"])
    return {"texts": texts, "series": [{"id": s, **words[s], "points": p} for s, p in points.items()], "notes": notes}


# ------------------------------------------------------------- Massachusetts

DLS = "https://dls-gw.dor.state.ma.us/reports/rdPage.aspx?rdReport="
DESE = "https://educationtocareer.data.mass.gov/resource/"


def _hidden(page):
    d = {}
    for m in re.finditer(r"<input\b[^>]*>", page):
        at = dict(re.findall(r'(\w+)="([^"]*)"', m[0]))
        if at.get("name") and at.get("type", "").lower() == "hidden":
            d[at["name"]] = html.unescape(at.get("value", ""))
    return d


def _rows(page, town, header):
    """The town's rows of a state report as dicts, found by the names in the heading, not by position."""
    head, out = None, []
    for r in table(page):
        if all(any(h.lower() in c.lower() for c in r) for h in header) and len(r) < 40:
            head = r
        elif head and len(r) == len(head) and any(same(c, town) for c in r[:3]):
            out.append(dict(zip(head, r)))
    if head is None:
        raise Broken(f"no table with the columns {', '.join(header)}")
    if not out:
        raise Broken(f"the table has no row for {town}")
    return out


def _col(row, *words):
    k = next((k for k in row if all(w.lower() in k.lower() for w in words)), None)
    if k is None:
        raise Broken(f"no column named like {' '.join(words)!r}")
    return row[k]


def ma_taxes(ctx, town=None):
    """Tax rates since 1998 and the average single-family bill since 1988, from the state's municipal databank."""
    town, ctx.delay = town or ctx.town["name"], max(ctx.delay, 2)
    last = ctx.today.year + 1
    # the average bill
    rep = DLS + "AverageSingleTaxBill.SingleFamTaxBill_wRange"
    form = _hidden(ctx.page(rep))
    form.update(iclMuni=[town], iclYear=[str(y) for y in range(1988, last + 1)])
    bills = {}
    for r in _rows(ctx.page(rep, form), town, ["Fiscal Year", "Single-Family Parcels", "Tax Bill"]):
        y = number(_col(r, "fiscal year"))
        homes, value = number(_col(r, "parcels")), number(_col(r, "average", "value"))
        bill = number(next(v for k, v in r.items() if "tax bill" in k.lower() and "%" not in k))
        if not (y and homes and value and bill):
            continue
        income = number(_col(r, "income per capita"))
        share = number(next((v for k, v in r.items() if "% of income" in k.lower()), ""))
        bills[y] = (homes, value, bill, income, share)
    # rates by class
    rep2 = DLS + "PropertyTaxInformation.taxratesbyclass.taxratesbyclass"
    ctx.page(rep2 + "_main")
    page = ctx.page(rep2 + "&rdSubReport=True&rdResizeFrame=True")
    form = _hidden(page)
    names = set(re.findall(r'<(?:input|select)\b[^>]*name="([^"]*)"', page))
    muni, year = (next((n for n in names if w in n.lower()), None) for w in ("uni", "year"))
    if not muni or not year:
        raise Broken("the tax rate form lost its town or year box")
    form.update({muni: [town], year: [str(y) for y in range(1998, last + 1)]})
    rates = {}
    for r in _rows(ctx.page(rep2 + "&rdSubReport=True", form), town, ["Fiscal Year", "Residential", "Commercial"]):
        y, home, shop = number(_col(r, "fiscal year")), number(_col(r, "residential")), number(_col(r, "commercial"))
        if y and home:
            rates[y] = (float(home), float(shop or home))
    if len(rates) < 5 or len(bills) < 5:
        raise Broken(f"only {len(rates)} years of rates and {len(bills)} of bills")
    off = [y for y in bills if y in rates and abs(bills[y][1] * rates[y][0] / 1000 - bills[y][2]) > 2]
    if len(off) > 2:  # value times rate is the bill; if not, a column has moved
        raise Broken(f"value times rate is not the bill in {len(off)} years")
    R, B = "state-tax-rates", "state-average-tax-bill"
    two = any(a != b for a, b in rates.values())
    a, z = min(rates), max(rates)
    texts = [
        {"id": R, "url": rep2 + "_main", "type": "statistics",
         "title": f"Massachusetts tax rates by class: {town}, fiscal years {a} to {z}",
         "note": "Copied from the state's report, which is built on request.",
         "text": f"{town}. Fiscal year | Residential rate | Commercial rate\n"
                 + "\n".join(f"{y} | {h:.2f} | {c:.2f}" for y, (h, c) in sorted(rates.items()))},
        {"id": B, "url": rep, "type": "statistics",
         "title": f"Massachusetts average single-family tax bill: {town}, fiscal years {min(bills)} to {max(bills)}",
         "note": "Copied from the state's report, which is built on request.",
         "text": f"{town}. Fiscal year | Single-family homes | Average value | Average tax bill | Income per resident | Bill as percent of it\n"
                 + "\n".join(f"{y} | {fmt(n)} | {fmt(v)} | {fmt(b)} | " + (f"{fmt(i)} | {s:.2f}" if i and s else "not given | not given")
                             for y, (n, v, b, i, s) in sorted(bills.items()))}]
    out = [series("tax-rate", "Residential tax rate" if two else "Tax rate", "taxes", "rate",
                  [point(y, h, R) for y, (h, _) in sorted(rates.items())],
                  "Dollars of tax for each $1,000 of assessed value. When values climb faster than the budget, the rate falls, but the bill still goes up.",
                  chart="line", **({"with": "s-tax-rate-commercial"} if two else {}))]
    if two:
        out.append(series("tax-rate-commercial", "Business tax rate", "taxes", "rate",
                          [point(y, c, R) for y, (_, c) in sorted(rates.items())],
                          "Dollars of tax for each $1,000 of a business property's assessed value.", chart="line", hidden=True))
    out += [series("tax-bill", "Average single-family tax bill", "taxes", "money",
                   [point(y, b[2], B) for y, b in sorted(bills.items())],
                   "The tax on a single-family home of average value, as the state works it out. Not adjusted for inflation.", chart="columns"),
            series("home-value", "Average assessed value of a single-family home", "taxes", "money",
                   [point(y, b[1], B) for y, b in sorted(bills.items())],
                   "What the town's assessors say an average single-family home is worth.", chart="line"),
            series("tax-share", "Tax bill next to income per resident", "taxes", "percent",
                   [point(y, b[4], B) for y, b in sorted(bills.items()) if b[4]],
                   "The average single-family bill as a share of the income of one resident, not one family. Households often have more than one earner, so a family pays a smaller share than this. The income figures are about three years old. Read the direction, not the level.",
                   chart="line")]
    return {"texts": texts, "series": out}


MA_GROUPS = [
    ("schools", "Schools", ["Education"], "Running the schools, or the town's payment to a regional district. Health insurance and pensions for staff are often under shared costs."),
    ("safety", "Police and fire", ["Public Safety"], "Police, fire, ambulance, dispatch and building inspection together. The state report does not split them."),
    ("works", "Public works", ["Public Works"], "Roads, snow, trash and town grounds."),
    ("shared", "Insurance, pensions and other shared costs", ["Fixed Costs"], "Health insurance, pensions, unemployment and property insurance for employees."),
    ("debt", "Debt payments", ["Debt Service"], "Principal and interest on borrowing."),
    ("people", "Library, recreation, health and human services", ["Human Services", "Culture and Recreation"], "Not adjusted for inflation."),
    ("other", "Everything else", ["General Government", "Intergov Assessments", "Other Expenditures"], "Town offices, state charges and smaller lines.")]


def ma_spending(ctx, town=None, first=2002):
    """What the town's general fund spent each year, from Schedule A. One request a year, so old years are kept."""
    town, ctx.delay = town or ctx.town["name"], max(ctx.delay, 2)
    sid, rep = "state-schedule-a", DLS + "ScheduleA.GeneralFund"
    kept, f = {}, ctx.root / "text" / f"{sid}.txt"
    if f.exists():  # our own copy of the years read before
        lines = f.read_text("utf-8").splitlines()
        head = next((l.split(" | ")[1:] for l in lines if "Fiscal year |" in l), [])
        for l in lines:
            c = l.split(" | ")
            if re.fullmatch(r"\d{4}", c[0]) and len(c) == len(head) + 1:
                kept[int(c[0])] = dict(zip(head, map(number, c[1:])))
    ctx.page(DLS + "ScheduleA.GenFund_MAIN")
    page = ctx.page(rep + "&rdSubReport=True&rdResizeFrame=True")
    code = next((m[1] for m in re.finditer(r'name="iclMuni"[^>]*value="([^"]*)"[^>]*/?>\s*<span>([^<]*)', page) if same(m[2], town)), None)
    if not code:
        raise Broken(f"{town} is not in the form's list of towns")
    newest = max(map(int, re.findall(r'name="islYear"[^>]*value="(\d{4})"', page)), default=0)
    if not newest:
        raise Broken("the form no longer lists years")
    data = {y: v for y, v in kept.items() if y < newest - 1}
    for y in range(newest, first - 1, -1):
        if y in data:
            continue
        form = {"iclMuni": [code], "islYear": str(y), "islAmountType": "Expenditures", "rdSubReport": "True", "rdResizeFrame": "True"}
        try:
            r = _rows(ctx.page(rep + "&rdSubReport=True", form), town, ["Fiscal Year", "Education", "Total Expenditures"])[0]
        except Broken:
            if y == newest:  # listed before the town has reported
                continue
            raise
        data[y] = {k: number(v) or 0 for k, v in r.items() if k not in ("DOR Code", "Municipality", "Fiscal Year")}
    cols = [c for _, _, cs, _ in MA_GROUPS for c in cs]
    for y, r in data.items():
        if any(c not in r for c in cols) or sum(r[c] for c in cols) != r.get("Total Expenditures"):
            raise Broken(f"{y}: the columns don't add up to the total, so one was added, dropped or renamed")
    heads = [k for k in next(iter(data.values()))]
    a, z = min(data), max(data)
    text = {"id": sid, "url": DLS + "ScheduleA.GenFund_MAIN", "type": "statistics",
            "title": f"Massachusetts Schedule A: what {town}'s general fund spent, fiscal years {a} to {z}",
            "note": "Reported to the state by the town after each year ends.",
            "text": f"{town} general fund spending. Fiscal year | " + " | ".join(heads) + "\n"
                    + "\n".join(f"{y} | " + " | ".join(fmt(data[y][h]) for h in heads) for y in sorted(data))}
    out = [series("budget-total", "Whole town, actual spending", "budget", "money",
                  [point(y, data[y]["Total Expenditures"], sid) for y in sorted(data)],
                  "What the town's general fund really spent each year, as the town reported it to the state. Not adjusted for inflation. Years are fiscal years, which end on June 30.",
                  chart="columns", total=True)]
    for key, name, cs, plain in MA_GROUPS:
        also = {"schools": {"also": "schools", "title": "What the town spent on schools"},
                "safety": {"also": "police", "title": "Police and fire together, actual spending"}}.get(key, {})
        out.append(series("budget-" + key, name, "budget", "money",
                          [point(y, sum(data[y][c] for c in cs), sid, **({"derived": True} if len(cs) > 1 else {})) for y in sorted(data)],
                          plain, chart="columns", group=True, **also))
    return {"texts": [text], "series": out}


MA_PUPIL = {"Teachers": "Classroom teachers", "Insurance, Retirement Programs and Other": "Health insurance, pensions and other shared costs",
            "Other Teaching Services": "Aides, therapists and other teaching help", "Pupil Services": "Buses, food, health, sports and clubs",
            "Instructional Leadership": "Principals and curriculum leaders", "Operations and Maintenance": "Buildings and upkeep",
            "Guidance, Counseling and Testing": "Counseling and testing", "Administration": "District administration",
            "Instructional Materials, Equipment and Technology": "Books, equipment and technology", "Professional Development": "Teacher training"}


def ma_schools(ctx, district=None, compare=10):
    """Cost per student, students and what the money buys, from the state's education data."""
    district = district or ctx.town["name"]
    q = urllib.parse.quote
    code = ctx.learned.get("district")
    if not code:
        hit = ctx.json(f"{DESE}8szy-v4ed.json?dist_name={q(district)}&$order=sy%20DESC&$limit=1")
        if not hit:
            raise Broken(f"no school district named {district!r}")
        code = hit[0]["dist_code"]
    ctx.learned["district"] = code
    cost_url, sum_url = f"{DESE}8szy-v4ed.json?dist_code={code}", f"{DESE}8szy-v4ed.json?$select=sy,sum(tot_exp),sum(tot_fte)&$group=sy&$order=sy"
    cat_url = f"{DESE}er3w-dyti.json?dist_code={code}"
    try:
        rows = sorted(ctx.json(cost_url), key=lambda r: r["sy"])
        cost = {int(r["sy"]): (int(float(r["tot_exp"])), float(r["tot_fte"]), int(float(r["tot_exp_per_pupil"]))) for r in rows}
        state = {int(r["sy"]): (int(float(r["sum_tot_exp"])), float(r["sum_tot_fte"])) for r in ctx.json(sum_url)}
        cats = {}
        for r in ctx.json(cat_url + "&$limit=5000"):
            if r.get("ind_cat") == "Expenditures Per Pupil":
                cats.setdefault(int(r["sy"]), {})[r["ind_subcat"]] = int(float(r["ind_value"]))
    except (KeyError, ValueError, TypeError) as e:
        raise Broken(f"the education data has other fields now: {e!r}") from e
    if not cost or not state:
        raise Broken("the education data came back empty")
    if any(abs(t / n - p) > p * .02 for t, n, p in cost.values()):
        raise Broken("spending divided by students is not the cost per student")
    a, z = min(cost), max(cost)
    S, T, C = "state-school-cost", "state-school-totals", "state-school-categories"
    texts = [{"id": S, "url": cost_url, "type": "statistics", "note": "State data file.",
              "title": f"Massachusetts education department: {district} spending per student, {a} to {z}",
              "text": f"{district}. School year ending | Total spending | Students | Spending per student\n"
                      + "\n".join(f"{y} | {fmt(t)} | {n} | {fmt(p)}" for y, (t, n, p) in sorted(cost.items()))},
             {"id": T, "url": sum_url, "type": "statistics", "note": "State data file.",
              "title": f"Massachusetts education department: spending and students, all districts, {min(state)} to {max(state)}",
              "text": "All districts. School year ending | Total spending | Students\n"
                      + "\n".join(f"{y} | {fmt(t)} | {n}" for y, (t, n) in sorted(state.items()))}]
    out = [series("school-cost", district, "schools", "money", [point(y, c[2], S) for y, c in sorted(cost.items())],
                  "Everything spent on public school students from all sources, health insurance and pensions included, divided by the number of students. The state counts it the same way for every town.",
                  title="Cost per student", chart="line", note="The year shown is the one the school year ends in.", **{"with": "s-school-cost-state"}),
           series("school-cost-state", "Massachusetts average", "schools", "money", [point(y, round(t / n), T) for y, (t, n) in sorted(state.items())],
                  "All public school spending in the state divided by all students.", title="Cost per student, state average", chart="line",
                  hidden=True, derived=True, how="Total spending of all districts divided by all their students."),
           series("school-students", "Students", "schools", "count", [point(y, c[1], S) for y, c in sorted(cost.items())],
                  "Students the district pays for, averaged over the year, including those taught elsewhere.", chart="columns"),
           series("school-spend", "School spending from all sources", "schools", "money", [point(y, c[0], S) for y, c in sorted(cost.items())],
                  "Grants, insurance and pensions are included, so it is higher than the school budget the town votes.", chart="columns")]
    splits = []
    now = max((y for y, d in cats.items() if "Total In-District Expenditures" in d), default=None)
    if now:
        was = now - compare if now - compare in cats else min(cats)
        parts = [{"label": l, "amount": cats[now][k], "compare": cats[was].get(k, 0)} for k, l in MA_PUPIL.items() if k in cats[now]]
        total = cats[now]["Total In-District Expenditures"]
        if abs(sum(p["amount"] for p in parts) - total) > len(parts):
            raise Broken("the parts of the cost per student don't add up, so a category was added or renamed")
        texts.append({"id": C, "url": cat_url, "type": "statistics", "note": "State data file.",
                      "title": f"Massachusetts education department: what {district} spends per student, by purpose, {min(cats)} to {now}",
                      "text": "\n".join(f"School year ending {y}: " + "; ".join(f"{k} {fmt(v)}" for k, v in sorted(d.items())) for y, d in sorted(cats.items()))})
        splits.append({"id": f"k-student-{now}", "name": "What the cost per student pays for", "topic": "schools", "year": str(now), "stage": "actual",
                       "total": total, "compareYear": str(was), "compareLabel": str(was), "compareTotal": sum(p["compare"] for p in parts),
                       "plain": f"What {district} spends for each student taught in its own schools, next to {was}.",
                       "parts": sorted(parts, key=lambda p: -p["amount"]), "sources": [{"id": C}]})
    return {"texts": texts, "series": out, "breakdowns": splits}


MONTH = "January February March April May June July August September October November December".split()


def ma_home_sales(ctx, town=None, first=2013):
    """Median price and number of homes sold, from the Massachusetts Association of Realtors' monthly town report."""
    town = town or ctx.town["name"]
    have = {s["id"] for s in ctx.sources}
    url = lambda y, m: f"https://marketstatsreports.showingtime.com/MAR_z4jps/sst/{y}{m:02d}/{town.replace(' ', '')}.pdf"

    def read(raw, y, m):
        pages = pdf_pages(raw)
        if f"{MONTH[m - 1]} {y}" not in pages[0] or town.lower() not in pages[0].lower():
            raise Broken(f"the report for {MONTH[m - 1]} {y} is about something else")
        parts = re.split(rf"(?m)^\s*(?:Single-Family|Condominium) Properties(?=\s+(?:20\d\d|{MONTH[m - 1]}))", pages[0])[1:]
        if len(parts) != 2:
            raise Broken("the report lost its single-family or condominium table")
        got = []
        for part in parts:
            for label in ("Closed Sales", "Median Sales"):
                line = next((l for l in part.splitlines() if l.strip().startswith(label)), None)
                if line is None:
                    raise Broken(f"the report has no line {label!r}")
                cells = re.split(r"\s{2,}", line.strip())
                if len(cells) != 7:  # label, month before and now, change, year to date before and now, change
                    raise Broken(f"the line {label!r} has {len(cells)} columns, not 7")
                got.append((number(cells[4]), number(cells[5])))
        return got  # homes sold, median, condominiums sold, condominium median: (last year, this year)

    texts, pts, notes = [], {k: [] for k in ("home-sales", "home-price", "condo-price")}, []

    def keep(y, m, raw):
        sid = f"home-sales-{y}" if m == 12 else f"home-sales-{y}-{m:02d}"
        last = (dt.date(y + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()
        texts.append({"id": sid, "url": url(y, m), "title": f"Massachusetts Association of Realtors: {town} home sales, {MONTH[m - 1]} {y}",
                      "type": "statistics", "date": last, "raw": raw, "ext": ".pdf"})
        return sid

    full = 0
    for y in range(first, ctx.today.year + (ctx.today.month > 11)):
        if f"home-sales-{y}" in have and y < ctx.today.year - 1:
            full = y
            continue
        try:
            raw = ctx.get(url(y, 12))
        except (Broken, Blocked):  # this server answers 403 for a report that does not exist
            if y >= ctx.today.year - 1:
                continue
            raise
        sold, price, _, condo = read(raw, y, 12)
        sid, full = keep(y, 12, raw), y
        for yy, i in ([(y - 1, 0)] if y == first else []) + [(y, 1)]:
            for k, v in (("home-sales", sold), ("home-price", price), ("condo-price", condo)):
                if v[i]:
                    pts[k].append(point(yy, v[i], sid))
    out = [series("home-price", "Single-family homes", "homes", "money", pts["home-price"],
                  "The middle price of homes sold each year. Half sold for more and half for less. It moves with which homes sell, so it is not the change in value of any one home.",
                  title="Median sale price", chart="line", **{"with": "s-condo-price"}),
           series("condo-price", "Condominiums", "homes", "money", pts["condo-price"], "The middle price of condominiums sold each year.",
                  title="Median sale price, condominiums", chart="line", hidden=True),
           series("home-sales", "Homes sold", "homes", "count", pts["home-sales"],
                  "Single-family homes sold each year through the real estate listing service. Private sales are not counted.", chart="columns")]
    remove = ["s-home-price-ytd"]
    end = ctx.today.replace(day=1)
    for _ in range(3):  # the newest month is posted two or three weeks after it ends
        end = (end - dt.timedelta(days=1)).replace(day=1)
        y, m = end.year, end.month
        if y <= full or m == 12:
            break
        try:
            raw = ctx.get(url(y, m))
        except (Broken, Blocked):
            continue
        sold, price, _, _ = read(raw, y, m)
        sid = keep(y, m, raw)
        if price[0] and price[1]:
            span = "January" if m == 1 else f"January to {MONTH[m - 1]}"
            out.append(series("home-price-ytd", f"Median price, {span}", "homes", "money", [point(y - 1, price[0], sid), point(y, price[1], sid)],
                              f"This year so far next to the same months last year. {sold[0]} homes sold in those months of {y - 1} and {sold[1]} in {y}.",
                              chart="columns", fresh=True))
            remove = []
        break
    if not texts:
        raise Broken("none of the monthly reports could be found")
    return {"texts": texts, "series": [s for s in out if s["points"]], "remove": remove, "notes": notes}


# ------------------------------------------------------- every state: police

FBI = "https://cde.ucr.cjis.gov/LATEST/"


def fbi_police(ctx, agency=None, first=2015):
    """Crimes reported, arrests and officers per year, counted the FBI's way for every police department in the country.

    `agency` is the department's name there if it is not "Town Police Department". Only full years count: a department
    that skipped months would look safer than it is. A town without a department of its own gets a note and no figures."""
    want, state = agency or f"{ctx.town['name']} Police Department", ctx.town["state"]
    code, now = ctx.learned.get("agency"), ctx.today.year
    if not code:
        listed = ctx.json(f"{FBI}agency/byStateAbbr/{state}")
        if not isinstance(listed, dict) or not listed:
            raise Broken("the list of police departments answers in a new way")
        hits = {a["ori"] for l in listed.values() for a in l if same(a["agency_name"], want)}
        if len(hits) > 1:
            raise Broken(f"{len(hits)} departments are named {want!r}; set `agency` to one of these codes: {', '.join(sorted(hits))}")
        code = want if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{7}", want) else next(iter(hits), None)
        if not code:
            if any(s["id"] == "fbi-police" for s in ctx.sources) or agency:
                raise Broken(f"no department named {want!r} any more")
            return {"notes": [f"no {want} reports to the FBI; the town may use the state police, a sheriff or a neighbor"]}
    ctx.learned["agency"] = code
    span = f"from=01-{first}&to=12-{now}"

    def ours(d, ending):
        hit = [v for k, v in d.items() if k.endswith(ending) and not k.startswith("United States")]
        if len(hit) != 1:
            raise Broken(f"the FBI's answer has {len(hit)} series ending in {ending!r}")
        return hit[0]

    def years(actual, took_part):
        got = {}
        for month, v in actual.items():
            if v is not None and took_part.get(month):
                got.setdefault(month[-4:], []).append(v)
        return {y: int(sum(v)) for y, v in got.items() if len(v) == 12}

    try:
        data, part = {}, None
        for key, offense in (("violent", "V"), ("property", "P")):
            d = ctx.json(f"{FBI}summarized/agency/{code}/{offense}?{span}")
            part = ours(d["populations"]["participated_population"], "Department") if want.endswith("Department") else list(d["populations"]["participated_population"].values())[-1]
            data[key] = years(ours(d["offenses"]["actuals"], "Offenses"), part)
        d = ctx.json(f"{FBI}arrest/agency/{code}/all?type=counts&{span}")
        data["arrests"] = years(ours(d["actuals"], "Arrests"), part)
        d = ctx.json(f"{FBI}pe/{state}/{code}?from={first}&to={now}")["actuals"]
        men, women = d["Male Officers"], d["Female Officers"]
        data["officers"] = {y: int((men[y] or 0) + (women.get(y) or 0)) for y in men if (men[y] or 0) + (women.get(y) or 0)}
    except (KeyError, AttributeError, TypeError) as e:
        raise Broken(f"the FBI's data has other fields now: {e!r}") from e
    if not any(data.values()):
        return {"notes": [f"{want} is on the FBI's list but has no full year since {first}"]}
    sid = "fbi-police"
    show = lambda y, k: fmt(data[k][y]) if y in data[k] else "not reported"
    text = {"id": sid, "url": f"{FBI}webapp/#/pages/explorer/crime/crime-trend", "type": "statistics", "note": "Copied from the FBI's data service, which has no page per town.",
            "title": f"FBI Crime Data Explorer: {want}, {first} to {max(y for d in data.values() for y in d)}",
            "text": f"{want} ({code}). Year | Violent crimes | Property crimes | Arrests | Officers\n"
                    + "\n".join(f"{y} | " + " | ".join(show(y, k) for k in ("violent", "property", "arrests", "officers")) for y in sorted({y for d in data.values() for y in d}))}
    words = {"property": ("Property crimes reported", "Burglaries, thefts and car thefts reported in the calendar year, counted the FBI's way so that towns can be compared."),
             "violent": ("Violent crimes reported", "Murders, rapes, robberies and serious assaults reported in the calendar year, counted the FBI's way. In a small town a few cases make a large change."),
             "arrests": ("Arrests, as the FBI counts them", "Arrests, citations and court summonses in the calendar year, so it can differ from the town's own count. An arrest is not a conviction."),
             "officers": ("Police officers", "Sworn officers on October 31, as reported to the FBI. Dispatchers and office staff are not counted.")}
    return {"texts": [text], "series": [series("fbi-" + k, n, "police-activity", "count", [point(y, v, sid) for y, v in sorted(data[k].items())], plain, chart="columns")
                                        for k, (n, plain) in words.items() if data[k]]}


BUILT_IN = {"civicplus": civicplus, "clerkbase": clerkbase, "ri-meetings": ri_meetings, "links": link_list, "legistar": legistar,
            "table-rows": table_rows, "ma-taxes": ma_taxes, "ma-spending": ma_spending, "ma-schools": ma_schools,
            "ma-home-sales": ma_home_sales, "fbi-police": fbi_police}
