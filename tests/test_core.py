import unittest

from causiva_check.exact import arithmetic, lookup
from causiva_check.extract import Claim, extract
from causiva_check.numbers import find_numbers, meaningful
from causiva_check.sources import Source


class Numbers(unittest.TestCase):
    def test_parse(self):
        n = {x.raw: x for x in find_numbers("rose 85% to $312,000 and $1.5 billion, about 2,960 people in 2025")}
        self.assertTrue(n["85%"].percent)
        self.assertEqual(n["$312,000"].value, 312000)
        self.assertEqual(n["$1.5 billion"].value, 1.5e9)
        self.assertTrue(n["2,960"].hedged)
        self.assertEqual([x.raw for x in meaningful(find_numbers("in 2025 there were 3 of 2,960"))], ["2,960"])

    def test_rounding(self):
        (a,) = find_numbers("$200,000")
        self.assertTrue(a.same_as(199640))
        self.assertFalse(a.same_as(206000))
        (b,) = find_numbers("12.1%")
        self.assertFalse(b.same_as(10.9, True))


class Arithmetic(unittest.TestCase):
    def test_change_wrong(self):
        c = Claim("C1", "number", "home value increased by 60% from $200,000 in 2015 to $300,000 in 2025", 1)
        r = arithmetic(c)
        self.assertEqual(r["result"], "doesnt_match")
        self.assertIn("50.0", r["calculation"])

    def test_change_right(self):
        c = Claim("C1", "number", "home value increased by 50% from $200,000 in 2015 to $300,000 in 2025", 1)
        self.assertEqual(arithmetic(c)["result"], "matches")

    def test_ranks_not_amounts(self):
        c = Claim("C1", "number", "Bellmont posted the largest gain of 4.8%, climbing the rankings from 25th to 18th.", 1)
        self.assertIsNone(arithmetic(c))

    def test_average(self):
        c = Claim("C1", "number", "including 1,250 units in 2020, 980 in 2021, 540 in 2022, 710 in 2023, 1,120 in 2024 "
                  "and 420 in 2025 or a record average of more than 800 units per year", 1)
        self.assertEqual(arithmetic(c)["result"], "matches")


class Lookup(unittest.TestCase):
    table = Source("S1", "web", ["County    2019-2023\nBellmont  21.4\nAda       12.6\nState     15.1\n"])

    def test_wrong_row(self):
        c = Claim("C1", "number", "The teen birth rate in Ada County is 21.4 per 1,000 females", 1)
        self.assertEqual(lookup(c, self.table)["result"], "doesnt_match")

    def test_match(self):
        c = Claim("C1", "number", "The teen birth rate in Ada County is 12.6 per 1,000 females", 1)
        self.assertEqual(lookup(c, self.table)["result"], "matches")


class Extract(unittest.TestCase):
    def test_prose_not_tables(self):
        page = ("Home values in the county rose 12% over the last five years, according to Zillow (Smith, 2024).\n"
                "County        2019      2024\nAda           100       112\n")
        doc = Source("D", "document", [page])
        kinds = [c.kind for c in extract(doc)]
        self.assertEqual(kinds, ["number"])
        self.assertIn("Smith, 2024", extract(doc)[0].cited)


if __name__ == "__main__":
    unittest.main()
