"""Large data files: the rows are added up by the columns that group them, so a total that is on no line of the file can
be checked."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from causiva_check import judge
from causiva_check.exact import lookup
from causiva_check.extract import Claim
from causiva_check.sources import load
from causiva_check.totals import add_up

AREAS = {"011": 120, "023": 90, "045": 60}        # area code -> rows


def blocks(units=lambda area, i: 10 + i % 7, sep="|"):
    rows = [sep.join(["STATE", "COUNTY", "BLOCK", "GEOID", "TOTAL HOUSING UNITS", "VACANCY RATE", "MEDIAN RENT"])]
    for area, n in AREAS.items():
        rows += [sep.join(["77", area, str(1000 + i), f"77{area}{1000 + i}", str(units(area, i)), "4.5", "900"]) for i in range(n)]
    return "\n".join(rows) + "\n"


def total(area):
    return sum(10 + i % 7 for i in range(AREAS[area]))


class AddUp(unittest.TestCase):
    def lines(self, text):
        return (add_up(text) or "").splitlines()

    def test_rows_are_added_up_by_the_column_that_groups_them(self):
        lines = self.lines(blocks())
        for area in AREAS:
            self.assertEqual([ln for ln in lines if ln.startswith(f"COUNTY {area} ")],
                             [f"COUNTY {area} | {AREAS[area]} rows | TOTAL HOUSING UNITS {total(area):,}"])
        self.assertIn(f"All rows | 270 rows | TOTAL HOUSING UNITS {sum(map(total, AREAS)):,}", lines)

    def test_only_amounts_are_added_up(self):
        text = "\n".join(self.lines(blocks()))
        for name in ("GEOID", "BLOCK", "VACANCY", "MEDIAN", "STATE"):
            self.assertNotIn(name, text)

    def test_places_written_as_figures_are_not_added_up(self):
        rows = ["District,Month,Visits"] + [f"{d},{1 + i % 12},{20 + i}" for d in (4, 7) for i in range(120)]
        lines = self.lines("\n".join(rows))
        self.assertIn(f"District 7 | 120 rows | Visits {sum(20 + i for i in range(120)):,}", lines)
        self.assertNotIn("| District", "\n".join(lines))
        self.assertNotIn("| Month", "\n".join(lines))

    def test_commas_and_tabs_too(self):
        for sep in (",", "\t", ";"):
            self.assertIn(f"COUNTY 045 | 60 rows | TOTAL HOUSING UNITS {total('045'):,}", self.lines(blocks(sep=sep)))

    def test_decimal_commas_are_not_added_up(self):
        for sep, cells in ((";", ("0,5", "1,5")), ("\t", ("0,5", "12,25")), (";", ("1,250", "2,375")), (";", ("1.250", "2.375"))):
            rows = [sep.join(("town", "ward", "tonnes", "homes"))] + [
                sep.join((("Ashby", "Marlowe")[i % 2], ("N", "S")[i % 2], cells[i % 2], "12")) for i in range(300)]
            text = "\n".join([*rows, sep.join(("Carver", "N", cells[0], "30"))])
            self.assertIn("All rows | 301 rows | homes 3,630", self.lines(text), (sep, cells))

    def test_no_sums_when_some_rows_do_not_fit(self):
        rows = ["town,ward,homes"] + [f"{('Ashby', 'Marlowe')[i % 2]},{'NSE'[i % 3]},{10 + i % 3}" for i in range(300)]
        self.assertIn("All rows | 300 rows | homes 3,300", self.lines("\n".join([*rows, "Source: the council of Ashby"])))
        self.assertEqual(self.lines("\n".join([*rows, "Ashby,N"])), [])

    def test_years_are_never_added_together(self):
        rows = ["Year,District,Students"] + [f"{y},{d},{100 + i}" for y in (2024, 2025) for d in ("North", "South") for i in range(60)]
        lines = self.lines("\n".join(rows))
        each = sum(100 + i for i in range(60))
        self.assertIn(f"Year 2025, District North | 60 rows | Students {each:,}", lines)
        self.assertFalse([ln for ln in lines if ln.startswith(("District", "All rows"))])

    def test_a_list_of_different_measures_is_left_alone(self):
        rows = ["Measure,District,Value"] + [f"{m},{d},{i}" for m in ("Students", "Budget") for d in ("North", "South") for i in range(70)]
        self.assertIsNone(add_up("\n".join(rows)))

    def test_a_cell_without_a_number(self):
        for nothing in ("NaN", "nan", "inf", "-Infinity"):
            rows = ["town,ward,homes"] + [f"{['Ashby', 'Marlowe'][i % 2]},{['North', 'South', 'East'][i % 3]},{nothing if i == 7 else 10}" for i in range(300)]
            self.assertIn("All rows | 300 rows | homes 2,990 (1 rows have no figure)", self.lines("\n".join(rows)), nothing)

    def test_a_file_that_was_read_stays_readable_when_its_sums_fail(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("causiva_check.sources.add_up", side_effect=ValueError("no sum")):
            path = Path(tmp) / "homes.txt"
            path.write_text(blocks())
            source = load(str(path), "S1", None)
        self.assertEqual((source.error, source.totals), ("", ""))
        self.assertIn("VACANCY RATE", source.pages[0])

    def test_a_name_that_starts_with_all_is_no_total(self):
        rows = ["ward,homes"] + [f"{['All Saints', 'Ashby', 'All other wards'][i % 3]},{[8, 12, 16][i % 3]}" for i in range(300)]
        lines = self.lines("\n".join(rows))
        self.assertIn("All rows | 300 rows | homes 3,600", lines)
        self.assertIn("ward All Saints | 100 rows | homes 800", lines)
        for whole in ("All", "All wards", "ALL WARDS", "All Ages", "Total", "Grand total"):
            self.assertIn("All rows | 300 rows | homes 3,600", self.lines("\n".join([*rows, f"{whole},3600"])), whole)

    def test_short_tables_and_plain_text_are_left_alone(self):
        self.assertIsNone(add_up("\n".join(blocks().splitlines()[:60])))
        self.assertIsNone(add_up("The county has 6,284 homes, and 12% of them are new.\n" * 400))


class InACheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f = Path(tmp.name) / "blocks.txt"
        f.write_text(blocks(), encoding="utf-8")
        r = Path(tmp.name) / "report.txt"
        r.write_text("Northport (county 045) has 1,362 housing units.\n")
        self.source, self.doc = load(str(f), "S1", None), load(str(r), "D", None, kind="document")
        self.claim = Claim("C1", "number", "Northport (county 045) has 1,362 housing units.", 1, "")

    def test_the_totals_are_shown_to_the_ai_and_named_as_such_in_the_evidence(self):
        line = f"COUNTY 045 | 60 rows | TOTAL HOUSING UNITS {total('045'):,}"
        said = {"evidence": [{"source": "S1", "where": "page 2", "quote": line}], "calculation": "", "result": "doesnt_match",
                "finding": "The file's rows for county 045 add up to less.", "no_source_case": ""}
        with mock.patch.object(judge, "_call_anthropic", return_value=(json.dumps(said), 0.0)) as ask:
            res, _, note = judge.judge(self.claim, self.doc, [self.doc, self.source], backend="anthropic")
        self.assertIn(line, json.dumps(ask.call_args.args[1]))
        self.assertTrue(res, note)
        self.assertEqual(res["evidence"][0]["where"], "the file's rows, added up by causiva-check")

    def test_a_rule_never_settles_a_claim_on_a_total(self):
        # 780 is on the line of another area: only a reader can tell which area the claim means
        text = f"Northport has {total('045'):,} total housing units"
        self.assertIsNone(lookup(Claim("C1", "number", text, 1, ""), self.source))


if __name__ == "__main__":
    unittest.main()
