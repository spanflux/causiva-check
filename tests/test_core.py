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

    def change(self, text):
        r = arithmetic(Claim("C1", "number", text, 1))
        return r and r["result"]

    def test_change_near_miss_is_never_a_match(self):
        # round inputs may be rounded, so a near miss is left undecided; it is never called a match
        for text in ("Sales rose from 120 to 150, an increase of 35%.",
                     "Sales rose from 120 to 150, an increase of 26%.",
                     "Sales rose from 100 to 200, an increase of 90%.",
                     "Revenue grew 30% from $1.2 million to $1.5 million."):
            self.assertIsNone(self.change(text), text)

    def test_change_exact_still_matches(self):
        for text in ("Sales rose from 120 to 150, an increase of 25%.",
                     "Sales rose from 100 to 200, an increase of 100%.",
                     "Sales fell from 200 to 150, a decrease of 25%.",
                     "Revenue grew 25% from $1.2 million to $1.5 million.",
                     "Staff grew from 1,234 to 1,543, up 25%.",
                     "This increases the budget by 25% from 120 to 150.",
                     "The fee declines 25% from 200 to 150."):
            self.assertEqual(self.change(text), "matches", text)

    def test_change_far_off_doesnt_match(self):
        for text in ("Sales rose from 120 to 150, an increase of 50%.",
                     "Staff grew from 1,234 to 1,543, up 35%.",
                     "Sales fell from 200 to 150, a decrease of 45%."):
            self.assertEqual(self.change(text), "doesnt_match", text)

    def test_change_in_the_wrong_direction_is_not_a_match(self):
        self.assertIsNone(self.change("Sales rose from 150 to 120, an increase of 20%."))
        self.assertIsNone(self.change("Sales fell from 120 to 150, a decrease of 25%."))

    def test_change_bounds_that_hold_are_not_flagged(self):
        self.assertIsNone(self.change("Staff grew by more than 20% from 1,234 to 1,543."))

    def test_a_percentage_that_is_not_the_change_is_left_alone(self):
        for text in ("Shops with less than 30% of their stock online grew from 410 in 2019 to 440 in 2023.",
                     "Homes for the poorest 40% rose from 1,234 to 1,543."):
            self.assertIsNone(self.change(text), text)

    def test_ways_to_state_a_change(self):
        for text in ("Orders increased by 111 (22%) from 505 to 616.",
                     "Membership went from 1,234 to 3,021, a 144.8% increase.",
                     "Visits increased by approximately 9% from 8,111 to 8,841.",
                     "Sales went up from 120 to 150, 25% more than before."):
            self.assertEqual(self.change(text), "matches", text)

    def test_change_calculation_shows_the_true_sign(self):
        r = arithmetic(Claim("C1", "number", "Sales fell from 200 to 150, a decrease of 25%.", 1))
        self.assertIn("= -25.0%", r["calculation"])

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
