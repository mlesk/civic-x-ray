"""One SQLite file with everything collected about every town, from which the pages are made.

Each town's data is loaded under its collection date, `as_of`. A row is written only when something is new,
changed or gone since the collection before, so history costs little and nothing is overwritten:

  records   one row per decision, project, meeting, board, source ... `body` is the record as JSON; NULL means it is gone
  figures   one row per town, series and year; `value` NULL means it is gone
  residents, places, collections (which town was collected when)

To see a town as it was on a day, take for every key the last row with as_of on or before that day.
The views latest_records, latest_figures, decisions, votes and projects do that for today.
"""
import datetime as dt
import hashlib
import json
import sqlite3

import xray

SCHEMA = """
CREATE TABLE IF NOT EXISTS places (id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL, kind TEXT, code TEXT, site TEXT, url TEXT, zips TEXT);
CREATE TABLE IF NOT EXISTS residents (place TEXT NOT NULL, year TEXT NOT NULL, as_of TEXT NOT NULL, value INTEGER, PRIMARY KEY (place, year, as_of));
CREATE TABLE IF NOT EXISTS collections (place TEXT NOT NULL, as_of TEXT NOT NULL, loaded TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY (place, as_of));
CREATE TABLE IF NOT EXISTS records (seq INTEGER PRIMARY KEY, place TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL, as_of TEXT NOT NULL, body TEXT,
  UNIQUE (place, kind, id, as_of));
CREATE TABLE IF NOT EXISTS figures (place TEXT NOT NULL, series TEXT NOT NULL, year TEXT NOT NULL, as_of TEXT NOT NULL, value NUMERIC, more TEXT,
  PRIMARY KEY (place, series, year, as_of)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS figures_series ON figures (series, place, year, as_of);
CREATE VIEW IF NOT EXISTS latest_records AS SELECT place, kind, id, as_of, body FROM records r WHERE body IS NOT NULL
  AND as_of = (SELECT max(as_of) FROM records WHERE place = r.place AND kind = r.kind AND id = r.id);
CREATE VIEW IF NOT EXISTS latest_figures AS SELECT place, series, year, value, as_of FROM figures f WHERE value IS NOT NULL
  AND as_of = (SELECT max(as_of) FROM figures WHERE place = f.place AND series = f.series AND year = f.year);
CREATE VIEW IF NOT EXISTS decisions AS SELECT place, id, body ->> 'date' AS date, body ->> 'body' AS board, body ->> 'title' AS title,
  body ->> 'topic' AS topic, body ->> 'outcome' AS outcome, body ->> 'amount' AS amount, as_of FROM latest_records WHERE kind = 'decisions';
CREATE VIEW IF NOT EXISTS votes AS SELECT r.place, r.id AS decision, r.body ->> 'date' AS date, v.value ->> 'person' AS person, v.value ->> 'vote' AS vote
  FROM latest_records r, json_each(r.body, '$.votes') v WHERE r.kind = 'decisions';
CREATE VIEW IF NOT EXISTS projects AS SELECT place, id, body ->> 'name' AS name, body ->> 'kind' AS kind, body ->> 'status' AS status,
  body ->> 'address' AS address, as_of FROM latest_records WHERE kind = 'projects';
"""
MAP = ("lines", "places", "landmarks")
LISTS = xray.COLLECTIONS + ["sources"]
NOW = "9999-12-31"
dump = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def connect(path):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def digest(data):
    return hashlib.sha256(json.dumps({k: v for k, v in data.items() if k != "compare"}, sort_keys=True).encode()).hexdigest()


def last(con, place):
    return con.execute("SELECT as_of, digest FROM collections WHERE place = ? ORDER BY as_of DESC LIMIT 1", (place,)).fetchone()


def take_apart(data):
    """A town's page data as rows: {(kind, id): body} and {(series, year): (value, the rest of the point)}."""
    town = {k: v for k, v in data["town"].items() if k != "asOf"}
    rows = {("town", "map"): dump({k: town.pop(k) for k in MAP if k in town}), ("town", "town"): dump(town)}
    if data.get("changes"):
        rows["town", "changes"] = dump(data["changes"])
    points = {}
    for kind in LISTS:
        for x in data.get(kind) or []:
            if kind == "series":
                for p in x["points"]:
                    points[x["id"], str(p["year"])] = (p["value"], dump({k: v for k, v in p.items() if k not in ("year", "value")}))
                x = {k: v for k, v in x.items() if k != "points"}
            rows[kind, x["id"]] = dump(x)
    return rows, points


def standing(con, place, day):
    """The rows in force for a town on a day, in the order in which they first came in."""
    rows = {(k, i): b for k, i, b in con.execute(
        "SELECT kind, id, body FROM records r WHERE place = ?1 AND as_of = (SELECT max(as_of) FROM records WHERE place = ?1 AND kind = r.kind AND id = r.id AND as_of <= ?2) "
        "AND body IS NOT NULL ORDER BY (SELECT min(seq) FROM records WHERE place = ?1 AND kind = r.kind AND id = r.id)", (place, day))}
    points = {(s, y): (v, m) for s, y, v, m in con.execute(
        "SELECT series, year, value, more FROM figures f WHERE place = ?1 AND as_of = (SELECT max(as_of) FROM figures WHERE place = ?1 AND series = f.series AND year = f.year AND as_of <= ?2) "
        "AND value IS NOT NULL ORDER BY series, year", (place, day))}
    return rows, points


def store(con, place, data):
    """Load one collection of a town. The same day again replaces that day; an earlier day than the last is refused.

    Returns the number of rows written, or None if nothing had to be done."""
    as_of, mark, was = data["town"]["asOf"], digest(data), last(con, place)
    if was and was == (as_of, mark):
        return None
    if was and as_of < was[0]:
        raise ValueError(f"{place}: collected {as_of}, but the database already holds {was[0]}")
    rows, points = take_apart(data)
    with con:  # all of it or nothing
        for t in ("records", "figures", "collections"):
            con.execute(f"DELETE FROM {t} WHERE place = ? AND as_of = ?", (place, as_of))
        had, had_points = standing(con, place, as_of)
        new = [(place, *k, as_of, b) for k, b in rows.items() if had.get(k) != b] + [(place, *k, as_of, None) for k in had if k not in rows]
        con.executemany("INSERT INTO records (place, kind, id, as_of, body) VALUES (?, ?, ?, ?, ?)", new)
        now = [(place, *k, as_of, *v) for k, v in points.items() if had_points.get(k) != v] + [(place, *k, as_of, None, None) for k in had_points if k not in points]
        con.executemany("INSERT INTO figures (place, series, year, as_of, value, more) VALUES (?, ?, ?, ?, ?, ?)", now)
        con.execute("INSERT INTO collections VALUES (?, ?, ?, ?)", (place, as_of, dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), mark))
    return len(new) + len(now)


def town_data(con, place, day=NOW):
    """A town's page data as it stood on a day, or None if it had not been collected yet."""
    when = con.execute("SELECT max(as_of) FROM collections WHERE place = ? AND as_of <= ?", (place, day)).fetchone()[0]
    if not when:
        return None
    rows, points = standing(con, place, when)
    out = {"town": {**json.loads(rows["town", "town"]), **json.loads(rows["town", "map"]), "asOf": when}, **{k: [] for k in LISTS}}
    if ("town", "changes") in rows:
        out["changes"] = json.loads(rows["town", "changes"])
    for (kind, _), body in rows.items():
        if kind != "town":
            out[kind].append(json.loads(body))
    held = {}
    for (s, y), (v, more) in points.items():
        held.setdefault(s, []).append({"year": y, "value": v, **json.loads(more)})
    for x in out["series"]:
        x["points"] = held.get(x["id"], [])
    for k in ("decisions", "meetings"):
        out[k].sort(key=lambda d: d.get("date") or "", reverse=True)
    return out


def figures(con, ids, day=NOW):
    """{town: {series: (is it an estimate, {year: value})}} for whole years, on a day."""
    marks, out = ",".join("?" * len(ids)), {}
    est = {(p, s) for p, s, d in con.execute(
        f"SELECT place, id, body ->> 'derived' FROM records r WHERE kind = 'series' AND id IN ({marks}) AND body IS NOT NULL AND as_of = "
        "(SELECT max(as_of) FROM records WHERE place = r.place AND kind = 'series' AND id = r.id AND as_of <= ?)", (*ids, day)) if d}
    for p, s, y, v in con.execute(
            f"SELECT place, series, year, value FROM figures f WHERE series IN ({marks}) AND length(year) = 4 AND value IS NOT NULL AND as_of = "
            "(SELECT max(as_of) FROM figures WHERE place = f.place AND series = f.series AND year = f.year AND as_of <= ?) ORDER BY place, series, year", (*ids, day)):
        out.setdefault(p, {}).setdefault(s, ((p, s) in est, {}))[1][y] = v
    return out


def places(con, towns, as_of):
    """The list of towns, and the residents counted in each. New counts are added next to the old ones."""
    with con:
        con.execute("DELETE FROM places")
        con.executemany("INSERT INTO places VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(t["id"], t["name"], t["state"], t.get("kind"), t.get("code"), t.get("site"), t.get("url"), json.dumps(t.get("zips", []))) for t in towns])
        have = {(p, y): v for p, y, v in con.execute("SELECT place, year, value FROM residents ORDER BY as_of")}
        con.executemany("INSERT OR REPLACE INTO residents VALUES (?, ?, ?, ?)",
                        [(t["id"], y, as_of, v) for t in towns for y, v in t["population"].items() if have.get((t["id"], y)) != v])


def counts(con, day=NOW):
    """Decisions, projects and documents per town, and projects by type and status over all towns."""
    out, plans = {}, []
    now = "body IS NOT NULL AND as_of = (SELECT max(as_of) FROM records WHERE place = r.place AND kind = r.kind AND id = r.id AND as_of <= ?)"
    for p, k, n in con.execute(f"SELECT place, kind, count(*) FROM records r WHERE kind IN ('decisions', 'projects', 'sources') AND {now} GROUP BY 1, 2", (day,)):
        out.setdefault(p, {})[k] = n
    plans = con.execute(f"SELECT body ->> 'kind', body ->> 'status', count(*) FROM records r WHERE kind = 'projects' AND {now} GROUP BY 1, 2", (day,)).fetchall()
    return out, plans
