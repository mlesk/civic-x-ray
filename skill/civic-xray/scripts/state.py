"""A whole state: list its cities and towns, run the collection for each, combine the results.

state.json in the state's folder holds the list. Every town keeps a folder of its own that works
exactly like one made alone, so a town can be redone, or moved to its own repository, at any time.
Combined figures are read from the towns' built pages: a town counts once its page has passed the checks.
"""
import argparse
import base64
import collections
import contextlib
import csv
import datetime as dt
import html
import io
import json
import os
import re
import shutil
import sys
import traceback
import urllib.error
from pathlib import Path

import xray

HERE = Path(__file__).resolve().parent
CENSUS = "https://www2.census.gov/"
POPEST = CENSUS + "programs-surveys/popest/datasets/"
ZIPS = CENSUS + "geo/docs/maps-data/data/rel2020/zcta520/tab20_zcta520_{}20_natl.txt"
DOTGOV = "https://raw.githubusercontent.com/cisagov/dotgov-data/main/current-full.csv"
KINDS = "city|town|village|borough|township|plantation|municipality|corporation"
FEWEST = 3        # towns behind an average; with fewer, it says more about one town than about the state
STEADY = 0.95     # share of the towns a past year needs, so that a trend isn't a change in who is counted
STAGES = {"proposed": "open", "under review": "open", "approved": "go", "under construction": "go",
          "complete": "done", "denied": "done", "withdrawn": "done"}

STATES = {s.split(":")[0]: s.split(":")[1:] for s in (
    "AL:01:Alabama AK:02:Alaska AZ:04:Arizona AR:05:Arkansas CA:06:California CO:08:Colorado CT:09:Connecticut DE:10:Delaware FL:12:Florida "
    "GA:13:Georgia HI:15:Hawaii ID:16:Idaho IL:17:Illinois IN:18:Indiana IA:19:Iowa KS:20:Kansas KY:21:Kentucky LA:22:Louisiana ME:23:Maine "
    "MD:24:Maryland MA:25:Massachusetts MI:26:Michigan MN:27:Minnesota MS:28:Mississippi MO:29:Missouri MT:30:Montana NE:31:Nebraska NV:32:Nevada "
    "NH:33:New_Hampshire NJ:34:New_Jersey NM:35:New_Mexico NY:36:New_York NC:37:North_Carolina ND:38:North_Dakota OH:39:Ohio OK:40:Oklahoma "
    "OR:41:Oregon PA:42:Pennsylvania RI:44:Rhode_Island SC:45:South_Carolina SD:46:South_Dakota TN:47:Tennessee TX:48:Texas UT:49:Utah VT:50:Vermont "
    "VA:51:Virginia WA:53:Washington WV:54:West_Virginia WI:55:Wisconsin WY:56:Wyoming").split()}


# ------------------------------------------------------------------ the list

def base(name):
    """'Boston city' to ('Boston', 'city'); 'Amesbury Town city' to ('Amesbury', 'city')."""
    name = name.replace(" (balance)", "")
    m = re.fullmatch(rf"(.+?) ({KINDS})", name)
    if not m:
        return re.sub(r" (metropolitan|unified|metro|consolidated) government$", "", name), "city"
    return (re.sub(r" Town$", "", m[1]) if m[2] == "city" else m[1]), m[2]


def governments(rows):
    """Every active city, town, village, borough and township, each one once, from the Census population file."""
    places, towns = [], []
    for r in rows:
        kept = r["SUMLEV"] == "162" and (r["FUNCSTAT"] in "ABC" or "(balance)" in r["NAME"]) or r["SUMLEV"] == "061" and r["FUNCSTAT"] in "ABC"
        if not kept:
            continue
        name, kind = base(r["NAME"])
        pop = {k[-4:]: int(v) for k, v in r.items() if k.startswith("POPESTIMATE")}
        one = r["SUMLEV"] == "162"
        (places if one else towns).append({"name": name, "kind": kind, "population": pop, "status": r["FUNCSTAT"],
                                           "code": r["STATE"] + (r["PLACE"] if one else r["COUNTY"] + r["COUSUB"])})
    held = collections.defaultdict(list)
    for p in places:
        held[p["name"]].append(max(p["population"].values()))
    # a town merged with the city of the same name is one government, not two
    towns = [t for t in towns if t["status"] == "A" or not any(abs(n - max(t["population"].values())) <= .1 * n for n in held[t["name"]])]
    out = sorted(places + towns, key=lambda t: (t["name"], t["kind"]))
    for t in out:
        del t["status"]
    return out


def zip_codes(text, codes, kind):
    """ZIP codes per government, largest part first. A code with under 1% of either area in the other is a line drawn twice.

    `codes` is {code: name}. A few places have changed their code since the 2020 map; those are found by name."""
    out, rows = collections.defaultdict(list), list(csv.DictReader(io.StringIO(text), delimiter="|"))
    known = {r[f"GEOID_{kind}_20"] for r in rows}
    moved = {(c[:2], name): c for c, name in codes.items() if c not in known}
    for r in rows:
        code, z = r[f"GEOID_{kind}_20"], r["GEOID_ZCTA5_20"]
        if moved and code not in codes:
            code = moved.get((code[:2], base(r[f"NAMELSAD_{kind}_20"])[0]), code)
        part = int(r["AREALAND_PART"] or 0)
        if z and code in codes and part >= .01 * min(int(r["AREALAND_ZCTA5_20"]) or 1, int(r[f"AREALAND_{kind}_20"]) or 1):
            out[code].append((-part, z))
    return {c: [z for _, z in sorted(v)] for c, v in out.items()}


def text_of(url):
    try:
        raw = xray.request(url)[0]
    except urllib.error.HTTPError as e:
        xray.die(f"{url} answered {e.code}")
    except (urllib.error.URLError, OSError) as e:
        xray.die(f"{url} can't be reached: {e}. If this machine's network refuses it, ask the person to allow it.")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def newest_estimates():
    spans = sorted(set(re.findall(r'href="(2020-20\d\d)/"', text_of(POPEST))), reverse=True)
    for span in spans:  # the newest folder starts with state totals; its towns come out months later
        folder = f"{POPEST}{span}/"
        if "cities/" in text_of(folder):
            return f"{folder}cities/totals/sub-est{span[-4:]}.csv"
    xray.die(f"no population files for towns listed at {POPEST}")


def websites(text, state):
    """Official sites from the public list of .gov names, only where the organization's name fits exactly."""
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("State") == state and r.get("Domain type") == "City":
            org = re.sub(rf",? {state}$", "", r["Organization name"].strip())
            m = re.fullmatch(rf"(?i)(?:the )?(?:{KINDS}) of (.+)|(.+?) (?:{KINDS})", org)
            name = xray.slug((m[1] or m[2]) if m else org)
            out.setdefault(name, []).append(r["Domain name"].lower())
    return {n: "https://" + min(d, key=len) for n, d in out.items()}


def cmd_init(a):
    root = Path(a.dir)
    if (root / "state.json").exists():
        xray.die(f"{root} already holds a state; continue it with state-status")
    if bool(a.state) == bool(a.towns):
        xray.die('give --state MA for a whole state, or --towns "Lexington, MA; Barrington, RI" for a chosen few')
    picked = [tuple(p.strip() for p in t.rsplit(",", 1)) for t in (a.towns or "").split(";") if t.strip()]
    if any(len(p) != 2 for p in picked):
        xray.die('write each town as "Name, ST"')
    states = list(dict.fromkeys(p[1].upper() for p in picked)) or [a.state.upper()]
    if any(s not in STATES for s in states):
        xray.die(f"unknown state in {', '.join(states)}; use the two letters")
    url = newest_estimates()
    rows = list(csv.DictReader(io.StringIO(text_of(url))))
    gov, towns, seen = text_of(DOTGOV), [], collections.Counter()
    for st in states:
        found = governments([r for r in rows if r["STATE"] == STATES[st][0]])
        if a.kinds:
            found = [t for t in found if t["kind"] in a.kinds.split(",")]
        if picked:
            want = [p[0].lower() for p in picked if p[1].upper() == st]
            lost = [w for w in want if not any(t["name"].lower() == w for t in found)]
            if lost:
                xray.die(f"not a city or town in {st}: {', '.join(lost)}")
            found = [t for t in found if t["name"].lower() in want]
        sites, twice = websites(gov, st), collections.Counter(t["name"] for t in found)
        for t in found:
            t.update(state=st, id=xray.slug(f"{t['name']}-{t['kind']}" if twice[t["name"]] > 1 else t["name"]))
            if twice[t["name"]] == 1 and xray.slug(t["name"]) in sites:
                t["site"] = sites[xray.slug(t["name"])]
            seen[t["id"]] += 1
        towns += found
    for t in towns:
        if seen[t["id"]] > 1:  # the same name again, in another state or as a township in another county
            t["id"] += "-" + (t["state"].lower() if len(states) > 1 else t["code"][2:5])
    for kind, width in (("COUSUB", 10), ("PLACE", 7)):
        codes = {t["code"]: t["name"] for t in towns if len(t["code"]) == width}
        if codes:
            zips = zip_codes(text_of(ZIPS.format(kind.lower())), codes, kind)
            for t in towns:
                t["zips"] = zips.get(t["code"], []) if t["code"] in codes else t["zips"] if "zips" in t else []
    if len({t["id"] for t in towns}) < len(towns):
        xray.die("two places ended up with the same id: " + ", ".join(i for i, n in collections.Counter(t["id"] for t in towns).items() if n > 1))
    name = a.name or STATES[states[0]][1].replace("_", " ")
    xray.save(root / "state.json", {"name": name, "asOf": dt.date.today().isoformat(), **({"sample": a.sample} if a.sample else {}),
                                    "headline": "", "findings": [], "gaps": [], "notes": {}, "populationSource": url, "towns": towns})
    kinds = collections.Counter(t["kind"] for t in towns)
    print(f"{name}: {len(towns)} places ({', '.join(f'{n} {k}' for k, n in kinds.most_common())}), "
          f"{sum(max(t['population'].items())[1] for t in towns):,} residents. {sum('site' in t for t in towns)} official sites known.")
    print("Compare the count with the state's own before you go on. Edit state.json to drop a kind of place that has no say of its own.")


# ------------------------------------------------------------------ the towns

def load_state(a):
    root = Path(a.dir)
    f = root / "state.json"
    if not f.exists():
        xray.die(f"no state.json in {root}; start with state-init")
    return root, xray.load(f)


def folder(root, t):
    """Where the town's own files are: made here, or an X-ray that was there before."""
    if t.get("folder"):
        return (root / t["folder"]).resolve()
    beside = root.parent / "towns" / t["id"]  # state.json in the data/ folder of a results repository
    return beside if root.name == "data" and beside.exists() else root / "towns" / t["id"]


def near(path, root):
    return Path(os.path.relpath(Path(path).resolve(), root.resolve())).as_posix()


def page_of(root, t):
    """The town's built page. A results repository has it at the top, next to data/."""
    d = folder(root, t)
    return next((p for p in (d / "site" / "index.html", d / "index.html") if p.exists()), None)


def home_of(root, t):
    d = folder(root, t)
    return d if (d / "town.json").exists() else d / "data"


def read_page(page):
    m = re.search(r'<script type="application/json" id="data">(.*?)</script>', page.read_text("utf-8"), re.S)
    if not m:
        xray.die(f"{page} is not an X-ray page")
    return json.loads(m[1])


def stage(root, t):
    d, page = folder(root, t), page_of(root, t)
    if page:
        data = read_page(page)
        return "read" if data.get("decisions") else "figures only"
    return "stopped" if t.get("problem") else "started" if d.exists() else "not started"


def cmd_status(a):
    root, st = load_state(a)
    by = collections.defaultdict(list)
    for t in st["towns"]:
        by[stage(root, t)].append(t["name"])
    for k in ("read", "figures only", "started", "stopped", "not started"):
        if by[k]:
            print(f"{len(by[k]):>5} {k}: {', '.join(by[k][:12])}{' ...' if len(by[k]) > 12 else ''}")
    lost = [t["name"] for t in st["towns"] if not t.get("site") and not page_of(root, t)]
    if lost:
        print(f"{len(lost):>5} without an official site in state.json, so no minutes yet: {', '.join(lost[:12])}{' ...' if len(lost) > 12 else ''}")
    why = collections.Counter(re.sub(r"\s+", " ", t["problem"]) for t in st["towns"] if t.get("problem"))
    for w, n in why.most_common(8):
        print(f"      {n} stopped with: {w}")


def cmd_add(a):
    """Use an X-ray that was made before, from its workspace or its results repository."""
    root, st = load_state(a)
    t = next((t for t in st["towns"] if t["id"] == a.town), None)
    if not t:
        xray.die(f"no town {a.town!r} in state.json")
    t["folder"] = near(a.folder, root)
    page = page_of(root, t)
    if not page:
        xray.die(f"{a.folder} has no built page")
    got = read_page(page)["town"]
    if (got["name"].lower(), got.get("state")) != (t["name"].lower(), t["state"]):
        xray.die(f"that page is about {got['name']}, {got.get('state')}, not {t['name']}, {t['state']}")
    if a.url:
        t["url"] = a.url
    xray.save(root / "state.json", st)
    print(f"{t['name']}: {stage(root, t)}, {t.get('url') or 'its page will be part of the state site'}")


def quietly(log, fn, **kw):
    """Run one command of the toolkit for one town, with its output in the town's log. Returns the exit code."""
    with open(log, "a", encoding="utf-8") as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
        try:
            fn(argparse.Namespace(**kw))
        except SystemExit as e:
            if isinstance(e.code, str):
                print(e.code)
            return e.code if isinstance(e.code, int) else 1 if e.code else 0
        except Exception:  # one town must not stop the others
            traceback.print_exc()
            return 1
    return 0


def cmd_run(a):
    """The scripted part of every town: start it, write its recipe, run the steps, build. Safe to stop and start again."""
    import refresh
    root, st = load_state(a)
    today, broken, done = dt.date.today().isoformat(), collections.Counter(), 0
    todo = [t for t in st["towns"] if (not a.only or t["id"] in a.only) and (a.again or a.only or t.get("ran", "") < st["asOf"])
            and not (t.get("folder") and not a.only)]
    if a.only and len(todo) < len(set(a.only)):
        xray.die(f"no such town: {', '.join(set(a.only) - {t['id'] for t in todo})}")
    print(f"{len(todo)} towns to run" + (f", {a.limit} of them now" if a.limit and a.limit < len(todo) else ""), flush=True)
    for t in todo[:a.limit or None]:
        d = folder(root, t)
        w = home_of(root, t) if d.exists() else d
        w.mkdir(parents=True, exist_ok=True)
        log = w / "run.log"
        log.write_text("")
        if not (w / "town.json").exists():
            now = dt.date.today()
            quietly(log, xray.cmd_init, dir=str(w), name=t["name"], state=t["state"], currency="USD", distance="mi",
                    start=(now - dt.timedelta(days=730)).isoformat(), end=(now + dt.timedelta(days=120)).isoformat())
        if not (w / "recipe.json").exists() or t.get("site") and not any(s["id"] == "minutes" for s in xray.load(w / "recipe.json")["steps"]):
            quietly(log, refresh.cmd_recipe, dir=str(w), site=t.get("site"), school=t.get("school"))
        code = quietly(log, refresh.cmd_refresh, dir=str(w), only=None, dry=False, baseline=False)
        said = log.read_text("utf-8")
        failed = {m[1]: m[2] for m in re.finditer(r"✗ ([\w-]+): (.+)", said)}
        series = [x["id"] for r in (w / "records").glob("*.json") for x in xray.load(r).get("series", [])]
        built = quietly(log, xray.cmd_build, dir=str(w)) if series else 1
        t.update(ran=today)
        t.pop("problem", None)
        if failed or not series or built:
            errors = re.findall(r"(?m)^(?:ERROR|error): (.+)", log.read_text("utf-8")) if built and series else []
            t["problem"] = "; ".join(f"{k}: {v}" for k, v in failed.items()) or (errors[0] if errors else "no figures were found")
        xray.save(root / "state.json", st)  # after every town, so that nothing is lost if the run stops
        waiting = [s for s in xray.sources(w) if s["status"] == "fetched"]
        size = sum((w / "text" / f"{s['id']}.txt").stat().st_size for s in waiting if (w / "text" / f"{s['id']}.txt").exists())
        print(f"  {'✗' if built else '✓'} {t['name']}: {len(series)} series, {len(waiting)} documents to read (about {size // 4000:,}k tokens)"
              + (f". {t['problem'][:160]}" if t.get("problem") else ""), flush=True)
        done += 1
        for k, v in failed.items():
            broken[k] += "broken" in v[:8].lower()
            if done >= 3 and broken[k] == done:
                print(f"STOP: the step {k!r} broke in every town so far. Fix it once, in the skill's collector, then run this again with --again. "
                      f"See {w / 'repair'}")
                sys.exit(3)
        if code == 3:
            print(f"      REBUILD: read {w / 'repair'}")


# --------------------------------------------------------------- the average

def per_resident(value, year, pop, per):
    """Set against the newest count of residents up to that year."""
    known = [y for y in pop if y <= year] or [min(pop)]
    return value / pop[max(known)] * per, max(known)


def rounded(v, unit):
    return round(v) if unit == "money" else round(v, 2) if unit == "rate" else round(v, 1)


def measure(towns, metrics, notes=None):
    """The figures every town can be held against. `towns` is a list of (entry, page data).

    One year for all, the newest that at least four in five of the towns with the figure have. Every town counts once,
    however large it is, so the average answers "what is a usual town like?"."""
    out = []
    for m in metrics:
        vals, est = {}, set()
        for t, d in towns:
            by = {x["id"]: x for x in d.get("series", [])}
            x = next((by[s] for s in m["series"] if s in by), None)
            pts = {p["year"]: p["value"] for p in x["points"] if re.fullmatch(r"\d{4}", p["year"]) and p["value"]} if x else {}
            if m.get("per"):
                pts = {y: per_resident(v, y, t["population"], m["per"])[0] for y, v in pts.items() if y >= min(t["population"])}
            if pts:
                vals[t["id"]] = (x["id"], pts)
                if x.get("derived"):
                    est.add(t["id"])
        years = sorted({y for _, p in vals.values() for y in p})
        year = next((y for y in reversed(years) if sum(y in p for _, p in vals.values()) >= max(FEWEST, .8 * len(vals))), None)
        if not year:
            continue
        panel = {i: p for i, (_, p) in vals.items() if year in p}
        mean = lambda y: sum(p[y] for p in panel.values() if y in p) / sum(y in p for p in panel.values())
        now = sorted(((p[year], i) for i, p in panel.items()), reverse=True)
        mid = [v for v, _ in now]
        k = {**{k: m[k] for k in ("id", "name", "short", "unit", "topic", "plain")}, "year": year, "n": len(now),
             "average": rounded(mean(year), m["unit"]), "middle": rounded((mid[len(mid) // 2] + mid[(len(mid) - 1) // 2]) / 2, m["unit"]),
             "high": rounded(now[0][0], m["unit"]), "low": rounded(now[-1][0], m["unit"]),
             "values": {i: rounded(v, m["unit"]) for v, i in now}, "series": {i: vals[i][0] for i in panel}, "estimated": sorted(est & set(panel)),
             "trend": [[y, rounded(mean(y), m["unit"])] for y in years if y <= year and sum(y in p for p in panel.values()) >= STEADY * len(panel)],
             "past": {i: {y: rounded(v, m["unit"]) for y, v in sorted(p.items()) if y <= year} for i, p in panel.items()} if len(panel) <= 8 else {}}
        if m.get("per"):
            k["residents"] = per_resident(1, year, towns[0][0]["population"], 1)[1]
        if (notes or {}).get(m["id"]):
            k["note"] = notes[m["id"]]
        out.append(k)
    return out


def for_town(st, t, measures, n, url):
    """What one town's page shows: its own figure next to the average, with the range."""
    rows = []
    for k in measures:
        if t["id"] not in k["values"]:
            continue
        v = k["values"][t["id"]]
        rows.append({**{x: k[x] for x in ("id", "name", "unit", "topic", "plain", "year", "n", "average", "low", "high", "residents", "note") if x in k},
                     "value": v, "series": k["series"][t["id"]], "place": 1 + sum(o > v for o in k["values"].values()),
                     **({"estimated": True} if t["id"] in k["estimated"] else {})})
    return {"name": st["name"], "towns": n, "asOf": st["asOf"], "url": url, "metrics": rows, **({"sample": st["sample"]} if st.get("sample") else {})}


# ----------------------------------------------------------------- the pages

def link(t, local):
    return t["url"] if t.get("url") and not local else f"towns/{t['id']}/index.html"


def cmd_build(a):
    root, st = load_state(a)
    metrics = xray.load(HERE.parent / "references" / "comparisons.json") + st.get("metrics", [])
    metrics = [m for m in metrics if m["id"] not in st.get("leaveOut", {})]
    ready = [(t, read_page(p)) for t in st["towns"] for p in [page_of(root, t)] if p]
    if not ready:
        xray.die("no town has a built page yet")
    measures = measure(ready, metrics, st.get("notes"))
    if not measures:
        print(f"note: fewer than {FEWEST} towns share a figure, so there are no averages yet")
    site, today = root / "site", dt.date.today().isoformat()
    shutil.rmtree(site, ignore_errors=True)
    site.mkdir(parents=True)
    towns, coming, plans = [], [], collections.defaultdict(collections.Counter)
    for t, d in ready:
        own = t.get("url") and not a.local
        up = st.get("url") if own else "../../index.html"
        if own and not up:
            xray.die(f"{t['name']} has a page of its own, so state.json needs the \"url\" where this state page will be")
        c = for_town(st, t, measures, len(ready), up)
        xray.save(home_of(root, t) / "compare.json", {**c, "url": st.get("url") or up})
        out = site / "towns" / t["id"]
        out.mkdir(parents=True)
        (out / "index.html").write_text(xray.render({**d, "compare": c}), encoding="utf-8")
        name = {b["id"]: b["name"] for b in d["bodies"]}
        for m in d["meetings"]:
            if m.get("status") == "upcoming" and m["date"] >= today:
                coming.append({"date": m["date"], "town": t["id"], "id": m["id"], "name": name.get(m.get("body"), "Meeting"), "what": "; ".join(m.get("items") or [])})
        held = {m["date"] for m in d["meetings"] if m.get("items")}
        coming += [{"date": p["nextDate"], "town": t["id"], "id": p["id"], "name": p["name"], "what": p.get("nextStep") or ""}
                   for p in d["projects"] if (p.get("nextDate") or "") >= today and p["nextDate"] not in held]
        for p in d["projects"]:
            plans[{"planning": "plan"}.get(p.get("kind"), p.get("kind")) or "other"][STAGES.get(p["status"], "open")] += 1
        towns.append({"decisions": len(d["decisions"]), "projects": len(d["projects"]), "edition": d["town"]["asOf"], "documents": len(d["sources"]), "id": t["id"]})
    have = {x["id"]: x for x in towns}
    listed = [{**{k: t[k] for k in ("id", "name", "state", "kind") if k in t}, "zips": t.get("zips", []), "pop": max(t["population"].items())[1],
               **({"url": link(t, a.local), **have[t["id"]]} if t["id"] in have else {})} for t in st["towns"]]
    data = {**{k: st[k] for k in ("name", "sample", "asOf", "headline", "findings", "gaps", "leaveOut", "madeWith", "contact", "populationSource") if st.get(k)},
            "popYear": max(st["towns"][0]["population"]), "towns": listed, "metrics": measures, "coming": sorted(coming, key=lambda x: x["date"]),
            "plans": [{"kind": k, **c} for k, c in sorted(plans.items(), key=lambda x: -sum(x[1].values()))]}
    (site / "index.html").write_text(page(data), encoding="utf-8")
    (site / ".nojekyll").write_text("")
    print(f"{site}/index.html: {len(ready)} of {len(st['towns'])} towns, {len(measures)} comparisons")
    for m in metrics:
        if m["id"] not in {k["id"] for k in measures}:
            print(f"  not compared: {m['name']} (fewer than {FEWEST} towns have it for one year)")
    for k in measures:
        far = [i for i, v in k["values"].items() if not .2 < v / k["average"] < 5]
        if far:
            print(f"  check {k['name']}: {', '.join(far)} is far from the average")
        if k["estimated"] and "note" not in k:
            print(f"  note missing for {k['name']}: {', '.join(k['estimated'])} is an estimate; say so in state.json, notes")


def page(data):
    assets = HERE.parent / "assets"
    style = re.search(r"<style>(.*?)</style>", (assets / "explorer.html").read_text("utf-8"), re.S)[1]  # one look for both
    about = f"Every city and town in {data['name']}: find yours, and see how taxes, schools, spending and home prices compare."
    if data.get("sample"):
        about = f"{data['name']}: a sample that combines a few towns, to show how their taxes, schools, spending and home prices compare."
    return xray.fill_in((assets / "state.html").read_text("utf-8").replace("__STYLE__", style),
                        {"__TITLE__": html.escape(f"{data['name']} X-ray"), "__ABOUT__": html.escape(about)}, data)


def cmd_export(a):
    """The state page on top, the towns under towns/, the list in data/. Towns with an address of their own are updated in their own folder."""
    root, st = load_state(a)
    a.local = False
    cmd_build(a)
    repo = Path(a.repo)
    (repo / "data").mkdir(parents=True, exist_ok=True)
    for f in ("index.html", ".nojekyll"):
        shutil.copy(root / "site" / f, repo / f)
    if (repo / "data").resolve() != root.resolve():
        xray.save(repo / "data" / "state.json", {**st, "towns": [{**t, "folder": near(folder(root, t), repo / "data")} if t.get("url") and page_of(root, t) else
                                                                 {k: v for k, v in t.items() if k != "folder"} for t in st["towns"]]})
    for t in st["towns"]:
        new, old = root / "site" / "towns" / t["id"] / "index.html", page_of(root, t)
        if not new.exists():
            continue
        if t.get("url"):
            shutil.copy(new, old)
            print(f"  {t['name']}: comparisons added to {old}; publish that repository too")
            continue
        out = repo / "towns" / t["id"]
        (out / "data").mkdir(parents=True, exist_ok=True)
        shutil.copy(new, out / "index.html")
        xray.copy_records(home_of(root, t), out / "data")
    (repo / ".gitignore").write_text("data/site/\n" + "".join(f"towns/*/data/{x}\n" for x in ("docs/", "text/", "site/", "repair/", "dataset.json", "run.log")))
    print(f"Ready in {repo}")
