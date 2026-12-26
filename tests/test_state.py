"""A whole state: the list of towns, the averages and the pages. No network: python3 -m unittest discover tests"""
import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skill" / "civic-xray" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import state as S  # noqa: E402
import xray  # noqa: E402

HEAD = "SUMLEV,STATE,COUNTY,PLACE,COUSUB,FUNCSTAT,NAME,POPESTIMATE2024,POPESTIMATE2025"
ROWS = """040,25,000,00000,00000,A,Massachusetts,9,9
162,25,000,07000,00000,A,Boston city,670000,672973
157,25,025,07000,00000,A,Boston city,670000,672973
061,25,025,00000,07000,F,Boston city,670000,672973
162,25,000,01185,00000,A,Amesbury Town city,17000,17588
061,25,017,00000,35215,A,Lexington town,34602,34648
061,25,017,00000,99999,S,Nowhere UT,5,5
061,25,003,00000,00001,C,Boston town,670000,672973
061,25,005,00000,00002,C,Merged town,500,510"""
ZIP_HEAD = "GEOID_ZCTA5_20|AREALAND_ZCTA5_20|GEOID_COUSUB_20|NAMELSAD_COUSUB_20|AREALAND_COUSUB_20|AREALAND_PART"


def quiet(fn, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        fn(argparse.Namespace(**kw))
    return out.getvalue()


def town(name, value, homes=10, **more):
    return ({"id": name.lower(), "name": name, "state": "MA", "kind": "town", "population": {"2024": 1000, "2025": 2000}, "zips": ["01234"], **more},
            {"town": {"name": name, "state": "MA", "asOf": "2026-12-26", "period": {"from": "2025-01-01", "to": "2027-01-01"}},
             "series": [{"id": "s-tax-bill", "name": "Bill", "topic": "taxes", "unit": "money", "points": [{"year": y, "value": value + i} for i, y in enumerate(("2024", "2025"))]},
                        {"id": "s-home-sales", "name": "Sold", "topic": "homes", "unit": "count", "points": [{"year": "2025", "value": homes}]}],
             **{c: [] for c in xray.COLLECTIONS if c != "series"}, "sources": []})


METRICS = xray.load(SCRIPTS.parent / "references" / "comparisons.json")


class List(unittest.TestCase):
    def test_every_government_once(self):
        import csv
        got = S.governments(list(csv.DictReader(io.StringIO(HEAD + "\n" + ROWS))))
        self.assertEqual([(t["name"], t["kind"]) for t in got], [("Amesbury", "city"), ("Boston", "city"), ("Lexington", "town"), ("Merged", "town")])

    def test_names(self):
        for raw, want in {"Milford city (balance)": ("Milford", "city"), "West Tisbury town": ("West Tisbury", "town"),
                          "Nashville-Davidson metropolitan government (balance)": ("Nashville-Davidson", "city")}.items():
            self.assertEqual(S.base(raw), want)

    def test_zip_codes(self):
        text = "\n".join([ZIP_HEAD, "02420|1000|2501735215|Lexington town|4000|900", "02421|3000|2501735215|Lexington town|4000|2900",
                          "01803|5000|2501735215|Lexington town|4000|3", "01913|10|2501260|Amesbury Town city|10|10"])
        got = S.zip_codes(text, {"2501735215": "Lexington", "2501185": "Amesbury"}, "COUSUB")
        self.assertEqual(got, {"2501735215": ["02421", "02420"], "2501185": ["01913"]})  # slivers dropped, a changed code found by name

    def test_websites(self):
        text = ("Domain name,Domain type,Organization name,City,State\nlexingtonma.gov,City,Town of Lexington MA,Lexington,MA\n"
                "lexington-ma.gov,City,Town of Lexington,Lexington,MA\nlexingtonwater.gov,City,Lexington Water District,Lexington,MA\nlexingtonky.gov,City,City of Lexington,Lexington,KY")
        self.assertEqual(S.websites(text, "MA")["lexington"], "https://lexingtonma.gov")


class Average(unittest.TestCase):
    def test_each_town_counts_once(self):
        m = {k["id"]: k for k in S.measure([town("A", 100), town("B", 200), town("C", 600)], METRICS)}
        self.assertEqual((m["tax-bill"]["year"], m["tax-bill"]["average"], m["tax-bill"]["middle"]), ("2025", 301, 201))
        self.assertEqual(m["homes-sold"]["average"], 5.0)  # 10 homes, 2,000 residents, per 1,000

    def test_two_towns_are_no_average(self):
        self.assertEqual(S.measure([town("A", 100), town("B", 200)], METRICS), [])

    def test_a_year_most_towns_lack_is_not_used(self):
        l = [town(n, 100) for n in "ABCDE"]
        l[0][1]["series"][0]["points"].append({"year": "2026", "value": 900})
        self.assertEqual(S.measure(l, METRICS)[0]["year"], "2025")

    def test_a_town_without_the_figure_is_left_out(self):
        l = [town(n, 100) for n in "ABCD"]
        del l[0][1]["series"][0]
        k = S.measure(l, METRICS)[0]
        self.assertEqual((k["n"], "a" in k["values"]), (3, False))


class Pages(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name) / "work"
        towns = []
        for t, d in (town("A", 100), town("B", 200), town("C", 600)):
            towns.append(t)
            home = self.root / "towns" / t["id"]
            xray.save(home / "town.json", d["town"])
            xray.save(home / "records" / "figures.json", {"series": d["series"]})
            xray.save(home / "sources.json", [])
            (home / "docs").mkdir()
            (home / "site").mkdir()
            (home / "site" / "index.html").write_text(xray.render(d))
        towns.append(town("D", 1)[0])
        xray.save(self.root / "state.json", {"name": "Test", "asOf": "2026-12-26", "towns": towns})

    def test_build_and_export(self):
        repo = Path(self.dir.name) / "repo"
        quiet(S.cmd_export, dir=str(self.root), repo=str(repo))
        page = S.read_page(repo / "towns" / "a" / "index.html")["compare"]
        first = page["metrics"][0]
        self.assertEqual((first["value"], first["average"], first["place"], first["n"]), (101, 301, 3, 3))
        self.assertEqual(page["url"], "../../index.html")
        st = S.read_page(repo / "index.html")
        self.assertEqual([bool(t.get("url")) for t in st["towns"]], [True, True, True, False])
        self.assertTrue((repo / "towns" / "a" / "data" / "records" / "figures.json").exists())
        self.assertFalse((repo / "towns" / "a" / "data" / "docs").exists())
        # the next edition starts from the repository alone
        self.assertIn("3 figures only", quiet(S.cmd_status, dir=str(repo / "data")))
        quiet(S.cmd_export, dir=str(repo / "data"), repo=str(repo))
        self.assertEqual(S.read_page(repo / "index.html"), st)

    def test_a_town_builds_with_and_without_a_state(self):
        home = self.root / "towns" / "a"
        xray.save(home / "town.json", {**json.loads((home / "town.json").read_text()), "headline": "x"})
        home.joinpath("text").mkdir()
        (home / "text" / "bills.txt").write_text("Bill 100 and 101. Sold 10")
        xray.save(home / "sources.json", [{"id": "bills", "title": "Bills", "type": "statistics", "status": "figures", "url": "https://example.gov"}])
        figures = json.loads((home / "records" / "figures.json").read_text())
        for x in figures["series"]:
            x["sources"] = [{"id": "bills"}]
        xray.save(home / "records" / "figures.json", figures)
        quiet(xray.cmd_build, dir=str(home))
        self.assertNotIn("compare", S.read_page(home / "site" / "index.html"))
        quiet(S.cmd_build, dir=str(self.root), local=False)
        quiet(xray.cmd_build, dir=str(home))
        self.assertEqual(S.read_page(home / "site" / "index.html")["compare"]["towns"], 3)

    def test_run_goes_on_after_a_town_fails(self):
        import refresh
        def fake(a):
            if a.dir.endswith("d"):
                print("  ✗ taxes: broken. the table is gone")
                sys.exit(3)
        with mock.patch.object(refresh, "cmd_refresh", fake), mock.patch.object(refresh, "cmd_recipe", lambda a: xray.save(Path(a.dir) / "recipe.json", {"steps": []})), \
                mock.patch.object(xray, "cmd_build", lambda a: None):
            out = quiet(S.cmd_run, dir=str(self.root), only=None, limit=None, again=False)
        self.assertIn("✗ D", out)
        st = json.loads((self.root / "state.json").read_text())
        self.assertEqual([t.get("problem") for t in st["towns"]], [None, None, None, "taxes: broken. the table is gone"])


if __name__ == "__main__":
    unittest.main()
