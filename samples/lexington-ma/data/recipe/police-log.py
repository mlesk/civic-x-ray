"""Counts Lexington's weekly police call logs by type. Only the counts are kept: the logs hold street addresses."""
import datetime as dt
import re

import xray
from collectors import Broken, links, pdf_pages

INDEX = "https://www.lexingtonma.gov/489/Weekly-Police-Logs"
SID, RID = "police-log-counts", "a-police-log"
# First match wins. Types that point at one household's trouble are not listed; they are in the last row
KINDS = [
    ("Checks of businesses, streets, homes and people", r"cruiser check"),
    ("Traffic patrols and stops", r"directed ?--? ?traffic|mv ?- ?(traffic viol|erratic)|mv-op aft|oui |mobile radar|stop sign"),
    ("Help to the fire department and ambulance", r"assist fire"),
    ("Alarms", r"alarm"),
    ("Crashes", r"mv[- ]crash|bicycle crash"),
    ("Checks of 911 calls", r"911"),
    ("Leaf blower complaints", r"town bylaw-leaf"),
    ("Fraud", r"fraud|forgery|uttering"),
    ("Suspicious activity", r"susp "),
    ("Break-ins to vehicles", r"b&e mv"),
    ("Theft", r"larceny|mailbox theft|stolen prop"),
    ("Noise complaints", r"noise"),
    ("Break-ins to buildings", r"burglary"),
    ("Vandalism", r"vandalism|malicious"),
    ("Everything else", r""),
]
CALL = re.compile(r"^\s*(\d\d-\d{6})\s+(\d\d)/(\d\d)/(\d\d) \d\d:\d\d\s+(\S.*)$", re.M)


def collect(ctx, first=2025):
    page = ctx.page(INDEX)
    found = list(links(page, INDEX))
    for url, title in list(found):
        m = re.match(r"(\d{4}) Weekly Police Logs", title)
        if m and int(m[1]) >= first and "/DocumentCenter/" not in url:
            found += links(ctx.page(url), url)
    logs = {}
    for url, title in found:
        m = re.search(r"/DocumentCenter/View/(\d+)", url)
        if m and re.search(r"\blog\b", title, re.I):
            logs[m[1]] = title
    if len(logs) < 40:
        raise Broken(f"only {len(logs)} weekly logs are linked from {INDEX}")
    known = ctx.learned.setdefault("logs", {})  # one log -> {day: [calls of each kind]}
    for i in logs:
        if i in known:
            continue
        text = "\n".join(pdf_pages(ctx.get(f"https://www.lexingtonma.gov/DocumentCenter/View/{i}")))
        days = known[i] = {}
        if "CAD CFS" not in text:  # an arrest log, which names people: nothing is taken from it
            continue
        for mo, d, y, rest in {m[0]: m[1:] for m in CALL.findall(text)}.values():
            n = next(n for n, (_, pat) in enumerate(KINDS) if re.match(pat, rest, re.I))
            days.setdefault(f"20{y}-{mo}-{d}", [0] * len(KINDS))[n] += 1
    best = {}
    for days in known.values():
        for day, row in days.items():
            if int(day[:4]) >= first and sum(row) > sum(best.get(day, [0])):
                best[day] = row
    if not best:
        raise Broken("no calls were recognised in any log")
    names, columns, weeks, notes = [], [], [], []
    for year in sorted({d[:4] for d in best}):
        days = [d for d in best if d[:4] == year]
        last = dt.date.fromisoformat(max(days))
        whole = (last - dt.date(int(year), 1, 1)).days + 1
        done = (last.month, last.day) == (12, 31)
        names.append(year if done else f"{year}, to {last:%b} {last.day}")
        weeks.append(len(days) / 7)
        columns.append([sum(best[d][n] for d in days) for n in range(len(KINDS))])
        notes.append(f"{year}: {sum(columns[-1]):,} calls on {len(days)} of {whole} days")
    if weeks[-1] < 8 and len(weeks) > 1:  # too little of a new year to compare
        names, columns, weeks, notes = names[:-1], columns[:-1], weeks[:-1], notes[:-1]
    names, columns, weeks, notes = names[-3:], columns[-3:], weeks[-3:], notes[-3:]
    rate = lambda c, w: round(c / w) if c / w >= 10 else round(c / w, 1)
    rows = [{"label": "All calls in the log", "values": [rate(sum(c), w) for c, w in zip(columns, weeks)]}]
    rows += [{"label": k, "values": [rate(c[n], w) for c, w in zip(columns, weeks)]} for n, (k, _) in enumerate(KINDS)]
    today = max(best)
    record = {"id": RID, "name": "Calls in an average week, by type", "topic": "police-activity", "years": names, "rows": rows, "derived": True,
              "plain": "Counted from the call logs that Lexington police post each week. Officers start many of these themselves, such as checks of closed shops.",
              "note": "Our count, sorted by the type printed in the log, then divided by the weeks we have. " + ". ".join(notes)
                      + ". For the other days the town's link opens another file. Calls the police leave out of the public log are not in it.",
              "sources": [{"id": SID}]}
    body = "\n".join(["Calls by type, counted from the weekly logs", "Type | " + " | ".join(names)]
                     + [f"{k} | " + " | ".join(f"{c[n]:,}" for c in columns) for n, (k, _) in enumerate(KINDS)] + notes)
    xray.save(ctx.root / "records" / "police-log.json", {"date": today, "activity": [record]})
    return {"own": True, "texts": [{"id": SID, "url": INDEX, "title": "Weekly police call logs, counted by type", "type": "statistics", "date": today, "text": body}]}
