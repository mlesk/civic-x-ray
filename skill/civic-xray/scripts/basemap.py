#!/usr/bin/env python3
"""Draw the whole town under the map, and find address points.

Downloads the town outline, water, roads and address points from Overture Maps
(open data, mostly OpenStreetMap) and writes them into the town folder:

  basemap.py DIR --bbox W,S,E,N --release 2026-12-16.0 [--name "Town"] [--label "Main Street" ...] [--path "Rail Trail"]
  basemap.py DIR --find "283 County Road" "66 County Road"

The first form sets `lines` and `mapCredit` in town.json. The second prints coordinates.
Needs: pip install pyarrow shapely
"""
import argparse, collections, json, os, pathlib, sys

import pyarrow.dataset as ds
import pyarrow.fs as fs
import pyarrow.parquet as pq
import shapely

DETAIL = .00006  # degrees, about 6 m
CREDIT = "Map data: OpenStreetMap contributors and Overture Maps Foundation."
SHORT = {"AVE": "AVENUE", "RD": "ROAD", "ST": "STREET", "DR": "DRIVE", "HWY": "HIGHWAY", "LN": "LANE",
         "CT": "COURT", "PL": "PLACE", "BLVD": "BOULEVARD", "TER": "TERRACE", "PKWY": "PARKWAY", "CIR": "CIRCLE"}


def fetch(folder, release, kind, box):
    """One Overture layer inside the box, kept on disk so that a second run is quick."""
    out = folder / f"{kind}.parquet"
    if not out.exists():
        theme = {"division_area": "divisions", "water": "base", "segment": "transportation", "address": "addresses"}[kind]
        opts = {"proxy_options": os.environ["HTTPS_PROXY"]} if os.environ.get("HTTPS_PROXY") else {}
        s3 = fs.S3FileSystem(anonymous=True, region="us-west-2", **opts)
        data = ds.dataset(f"overturemaps-us-west-2/release/{release}/theme={theme}/type={kind}/", filesystem=s3)
        f, (w, s, e, n) = ds.field, box
        cols = [c for c in ("names", "subtype", "class", "geometry", "bbox", "number", "street") if c in data.schema.names]
        table = data.to_table(columns=cols, filter=(f("bbox", "xmin") < e) & (f("bbox", "xmax") > w)
                              & (f("bbox", "ymin") < n) & (f("bbox", "ymax") > s))
        pq.write_table(table, out)
        print(f"{kind}: {table.num_rows} rows", file=sys.stderr)
    return pq.read_table(out).to_pylist()


def name(row):
    return (row["names"] or {}).get("primary") or ""


def point(c):
    return [round(c[1], 5), round(c[0], 5)]


def rings(shape):
    out = []
    for p in getattr(shape, "geoms", [shape]):
        if p.geom_type == "Polygon" and p.area > 6e-7:
            holes = [i for i in p.interiors if shapely.Polygon(i).area > 3e-7]
            out += [[point(c) for c in r.coords] for r in (p.exterior, *holes)]
    return out


def town_shape(rows, town):
    found = [shapely.from_wkb(r["geometry"]) for r in rows if name(r) == town]
    if not found:
        sys.exit(f"No area named {town!r}. Names here: {sorted({name(r) for r in rows})}")
    return max(found, key=lambda g: g.area)


def draw(folder, release, box, town, labels, paths):
    outline = town_shape(fetch(folder, release, "division_area", box), town)
    w, s, e, n = outline.bounds
    frame = shapely.box(w - .02, s - .008, e + .02, n + .008)
    water = [shapely.make_valid(shapely.from_wkb(r["geometry"])).intersection(frame)
             for r in fetch(folder, release, "water", box)
             if r["subtype"] in ("ocean", "river", "water", "pond", "reservoir", "lake", "canal")]
    water = shapely.union_all([g for g in water if g.geom_type.endswith("Polygon")]).simplify(DETAIL)

    near = outline.buffer(.0002).simplify(.0002)
    shapely.prepare(near)
    roads = collections.defaultdict(list)
    for r in fetch(folder, release, "segment", box):
        if r["subtype"] != "road":
            continue
        kind = ("path" if name(r) in paths else "main" if r["class"] in ("trunk", "primary", "secondary", "tertiary")
                else "side" if r["class"] in ("residential", "unclassified") else None)
        g = shapely.from_wkb(r["geometry"])
        if kind and near.intersects(g):
            roads[kind, "" if kind == "side" else name(r)].append(g if near.contains(g) else g.intersection(near))

    lines = [{"kind": "town", "rings": rings(outline.simplify(DETAIL))}, {"kind": "water", "rings": rings(water)}]
    for (kind, road), shapes in sorted(roads.items(), key=lambda x: ("side", "main", "path").index(x[0][0])):
        merged = shapely.line_merge(shapely.union_all(shapes))
        parts = [[point(c) for c in g.simplify(DETAIL).coords] for g in getattr(merged, "geoms", [merged])
                 if g.geom_type == "LineString" and g.length > .00025]
        if parts:
            line = {"kind": "path" if kind == "path" else "road", "parts": sorted(parts, key=len, reverse=True)}
            if kind != "path":
                line["width"] = 3 if kind == "main" else 1
            if road and (kind == "path" or road in labels):
                line["name"] = road
            lines.append(line)
    return lines


def norm(address):
    return " ".join(SHORT.get(w, w) for w in address.upper().replace(".", "").split())


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dir", type=pathlib.Path)
    p.add_argument("--bbox", help="west,south,east,north; a little larger than the town")
    p.add_argument("--release", help="Overture release, such as 2026-12-16.0")
    p.add_argument("--name", help="the town's name on the map, if it differs from town.json")
    p.add_argument("--label", nargs="*", default=[], help="main roads to name on the map, eight or so")
    p.add_argument("--path", nargs="*", default=[], help="bike paths or trails to draw")
    p.add_argument("--find", nargs="*", help="addresses to look up")
    a = p.parse_args()
    folder = a.dir / "basemap"
    folder.mkdir(exist_ok=True)
    asked = folder / "area.json"
    if a.bbox and a.release:
        area = {"box": [float(x) for x in a.bbox.split(",")], "release": a.release}
        if asked.exists() and json.loads(asked.read_text()) != area:
            for f in folder.glob("*.parquet"):
                f.unlink()
        asked.write_text(json.dumps(area))
    elif not asked.exists():
        p.error("the first run needs --bbox and --release")
    area = json.loads(asked.read_text())
    box, release = area["box"], area["release"]
    file = a.dir / "town.json"
    town = json.loads(file.read_text())
    label = a.name or town["name"]

    if a.find is not None:
        shape = town_shape(fetch(folder, release, "division_area", box), label).simplify(.0003).buffer(.0004)
        shapely.prepare(shape)
        points = {}
        for r in fetch(folder, release, "address", box):
            lat, lon = r["bbox"]["ymin"], r["bbox"]["xmin"]
            if r["number"] and shape.contains(shapely.Point(lon, lat)):
                points.setdefault(norm(f"{r['number']} {r['street']}"), (round(lat, 6), round(lon, 6)))
        for q in a.find:
            print(q, *points.get(norm(q), ["not found"]), sep="\t")
        return

    town["lines"] = draw(folder, release, box, label, a.label, a.path)
    town["mapCredit"] = CREDIT
    file.write_text(json.dumps(town, indent=1, ensure_ascii=False))
    print(f"{len(town['lines'])} lines, {len(json.dumps(town['lines'])) // 1024} KB, written to {file}")


if __name__ == "__main__":
    main()
