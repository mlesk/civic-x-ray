"""What happens to a step when the source changes under it. No network: python3 -m unittest discover tests"""
import argparse
import contextlib
import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skill" / "civic-xray" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import collectors as C  # noqa: E402
import reading  # noqa: E402
import refresh as R  # noqa: E402
import xray  # noqa: E402

SITE = "https://www.example.gov"
YEAR = dt.date.today().year


class Web:
    """A pretend internet: CivicPlus minutes and one state table that the tests can break."""

    def __init__(self):
        self.cat, self.minutes, self.status, self.calls = "7", 12, {}, []
        self.heading, self.rates = "Town | Year | Rate", {YEAR - 4 + i: 12 + i / 10 for i in range(5)}

    def get(self, ctx, url, data=None, tries=3):
        self.calls.append(url)
        for part, err in self.status.items():
            if part in url:
                raise err(f"{url} says no")
        if url.endswith("/AgendaCenter"):
            out = f'<h2 aria-controls="category-panel-{self.cat}">Town Council</h2>'
        elif "UpdateCategoryList" in url:
            out = "".join(f'<tr class="catAgendaRow"><a href="/AgendaCenter/ViewFile/Minutes/_{m:02d}10{data["year"]}-{m}">x</a></tr>'
                          for m in range(1, self.minutes + 1)) if data["catID"] == self.cat else ""
        elif "table" in url:
            out = self.heading + "\n" + "\n".join(f"Elm | {y} | {v}" for y, v in self.rates.items())
        else:
            out = "<p>nothing</p>"
        ctx.log.append((url, out.encode()))
        return out.encode()


OWN = '''
from collectors import Broken, point

def collect(ctx, heading="Town | Year | Rate"):
    page = ctx.page("https://state.example.gov/table")
    if heading not in page:
        raise Broken("the table has another heading")
    rows = [l.split(" | ") for l in page.splitlines()[1:]]
    return {"texts": [{"id": "rates", "url": "https://state.example.gov/table", "title": "Rates", "type": "statistics", "text": page}],
            "series": [{"id": "s-rate", "points": [point(y, float(v), "rates") for _, y, v in rows]}]}
'''


class Steps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir, self.web = Path(self.tmp.name), Web()
        today = dt.date.today()
        xray.save(self.dir / "town.json", {"name": "Elm", "state": "ZZ", "asOf": today.isoformat(),
                                           "period": {"from": f"{YEAR - 1}-01-01", "to": f"{YEAR}-12-31"}})
        xray.save(self.dir / "sources.json", [{"id": "rates", "type": "statistics", "status": "figures", "title": "Rates"}])
        xray.save(self.dir / "records" / "figures.json", {"series": [
            {"id": "s-rate", "name": "Our words", "plain": "Kept.", "topic": "taxes", "unit": "rate", "sources": [{"id": "rates"}],
             "points": [{"year": str(YEAR - 4 + i), "value": 12 + i / 10, "sources": ["rates"], "note": "hand" if i == 1 else ""} for i in range(4)]}]})
        self.recipe({"id": "minutes", "use": "civicplus", "args": {"site": SITE, "boards": {"Town Council": "council"}}}, {"id": "rate"})
        (self.dir / "recipe").mkdir()
        (self.dir / "recipe" / "rate.py").write_text(OWN)
        for p in (mock.patch.object(C.Context, "get", lambda ctx, url, data=None, tries=3: self.web.get(ctx, url, data, tries)),
                  mock.patch.object(xray, "download", lambda root, s: s.update(status="fetched"))):
            p.start()
            self.addCleanup(p.stop)

    def recipe(self, *steps):
        xray.save(self.dir / "recipe.json", {"version": 1, "steps": list(steps)})

    def run_it(self, only=None, dry=False, baseline=False):
        out, code = io.StringIO(), 0
        with contextlib.redirect_stdout(out):
            try:
                R.cmd_refresh(argparse.Namespace(dir=str(self.dir), only=only, dry=dry, baseline=baseline))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def rate(self):
        return xray.load(self.dir / "records" / "figures.json")["series"][0]

    def test_new_figures_keep_the_words(self):
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        s = self.rate()
        self.assertEqual((s["name"], s["plain"], len(s["points"]), s["points"][1]["note"]), ("Our words", "Kept.", 5, "hand"))
        self.assertIn(f"added {YEAR}", out)
        code, out = self.run_it()
        self.assertIn("figures unchanged", out)
        self.assertIn("0 new of", out)

    def test_renumbered_board_heals_by_itself(self):
        self.run_it()
        self.web.cat = "31"
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("repaired itself", out)
        self.assertEqual(xray.load(self.dir / "recipe-state.json")["steps"]["minutes"]["learned"]["categories"], {"Town Council": "31"})

    def test_changed_table_is_handed_over_and_then_rebuilt(self):
        self.run_it()
        good = self.rate()
        self.web.heading = "Municipality | FY | Residential"
        self.web.rates[YEAR] = 99
        code, out = self.run_it()
        self.assertEqual(code, 3)
        self.assertIn("REBUILD rate", out)
        self.assertEqual(self.rate(), good)  # the last good figures stay
        note = (self.dir / "repair" / "rate.md").read_text()
        self.assertIn("another heading", note)
        self.assertIn("ends with", note)
        self.assertIn("Municipality", (self.dir / "repair" / "rate" / "01.html").read_text())
        self.recipe({"id": "rate", "args": {"heading": "Municipality | FY | Residential"}})  # what the note asks for
        self.web.rates[YEAR] = 12.5
        code, out = self.run_it(only=["rate"])
        self.assertEqual(code, 0, out)
        self.assertFalse((self.dir / "repair" / "rate.md").exists())
        self.assertEqual(self.rate()["points"][-1]["value"], 12.5)
        self.assertIn("rebuilt after", json.dumps(xray.load(next((self.dir / "runs").glob("*.json")))))

    def test_another_column_is_not_believed(self):
        self.web.rates = {y: v * 3 for y, v in self.web.rates.items()}
        code, out = self.run_it()
        self.assertEqual(code, 3)
        self.assertIn("another column", out)

    def test_one_restated_year_is_taken_and_reported(self):
        self.web.rates[YEAR - 1] = 12.35
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("restated from 12.3 to 12.35", out)

    def test_empty_or_shrunken_list(self):
        self.run_it()
        for left in (0, 3):
            self.web.minutes = left
            code, out = self.run_it()
            self.assertEqual(code, 3, out)
            self.assertIn("REBUILD minutes", out)
        self.assertGreater(len(xray.sources(self.dir)), 10)

    def test_blocked_is_for_a_person(self):
        self.web.status = {"state.example": C.Blocked}
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("BLOCKED rate", out)
        self.assertFalse((self.dir / "repair" / "rate.md").exists())

    def test_down_waits_and_then_counts_as_broken(self):
        self.web.status = {"state.example": C.Down}
        for n in (1, 2):
            code, out = self.run_it()
            self.assertEqual((code, "LATER rate" in out), (0, True), out)
        code, out = self.run_it()
        self.assertEqual((code, "REBUILD rate" in out), (3, True), out)

    def test_other_source_takes_over(self):
        self.recipe({"id": "minutes", "use": "links", "args": {"pages": ["https://old.example.gov/m"], "match": "pdf"},
                     "else": [{"use": "civicplus", "args": {"site": SITE, "boards": {"Town Council": "council"}}}]})
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("using else 1", out)

    def test_broken_own_script_does_not_stop_the_rest(self):
        (self.dir / "recipe" / "rate.py").write_text("def collect(ctx): return 1 / 0")
        code, out = self.run_it()
        self.assertEqual(code, 3)
        self.assertIn("✓ minutes", out)
        self.assertIn("ZeroDivisionError", out)

    def test_dry_run_and_baseline(self):
        before = {p: p.read_text() for p in self.dir.rglob("*.json")}
        self.run_it(dry=True)
        self.assertEqual(before, {p: p.read_text() for p in self.dir.rglob("*.json")})
        self.run_it(baseline=True)
        self.assertEqual(len(xray.sources(self.dir)), 1)
        code, out = self.run_it()  # what was there at the baseline is not new later
        self.assertIn("0 new of", out)


class Reading(unittest.TestCase):
    def test_digest(self):
        talk = "\n\n".join(["The chair spoke at length about the weather and the town picnic."] * 60)
        text = f"=== page 1 ===\n{talk}\n=== page 2 ===\nMain Street sidewalk\n\nMr. Oak moved to fund it. The motion passed 4-1, Ash opposed.\n"
        got = reading.digest(text)
        self.assertEqual([n for n, _ in got], [2, 2])
        self.assertIn("4-1", got[1][1])

    def test_quiet_board(self):
        old = [{"type": "minutes", "body": "council", "date": f"2025-{m:02d}-01"} for m in range(1, 13)]
        self.assertEqual(len(R.quiet(old, "2026-12-01")), 1)
        self.assertEqual(R.quiet(old, "2025-12-20"), [])


if __name__ == "__main__":
    unittest.main()
