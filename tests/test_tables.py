"""Tables and diagrams that disagree with themselves or with each other. Their figures state no claim in words, so they
are looked at only where the arithmetic that holds in the other rows or columns breaks."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from causiva_check.check import run
from causiva_check.sources import Source
from causiva_check.tables import odd_figures

sys.path.insert(0, str(Path(__file__).parent))
from test_ai import NO_CREDIT, anthropic, answer, api  # noqa: E402

TOWNS = ["Ashby", "Brook Hill", "Carver", "Dunmore", "East Lea", "Fenwick", "Garnet"]
PARTS = {"Ashby": (33, 15, 44, 90), "Brook Hill": (26, 19, 88, 0), "Carver": (17, 0, 61, 48), "Dunmore": (64, 0, 39, 83),
         "East Lea": (41, 0, 52, 67), "Fenwick": (188, 96, 214, 277), "Garnet": (217, 47, 159, 306)}


def table(head, rows):
    return "\n".join(["    " + head] + ["    " + name.ljust(26) + "".join(str(c).rjust(13) for c in cells) for name, *cells in rows]) + "\n"


def report(*pages):
    return Source("D", "document", list(pages))


def texts(doc):
    return [(o.page, " ".join(o.text.split())) for o in odd_figures(doc)]


def demand(senior=lambda t: sum(PARTS[t])):
    """Two tables: homes by town, and the senior homes of the same towns by kind."""
    rows = [(t, f"{1000 + 37 * i:,}", f"{senior(t):,}", f"{1000 + 37 * i + senior(t):,}") for i, t in enumerate(TOWNS)]
    first = table("Town                          General       Senior        Total", rows)
    second = table("Town                         Assisted      Shared        Owner       Rental", [(t, *PARTS[t]) for t in TOWNS])
    return report("Homes needed by 2050\n\n" + first, "Senior homes needed by 2050\n\n" + second)


class OddFigures(unittest.TestCase):
    def test_tables_that_agree_are_left_alone(self):
        self.assertEqual(texts(demand()), [])

    def test_a_row_that_another_table_adds_up_differently(self):
        doc = demand(lambda t: sum(PARTS[t]) - (50 if t == "Dunmore" else 0))
        odd = odd_figures(doc)
        self.assertEqual([(o.page, " ".join(o.text.split())) for o in odd], [(1, "Dunmore 1,111 136 1,247")])
        self.assertIn("64 + 0 + 39 + 83 = 186", odd[0].calculation)
        # a total that is off by the same amount, only because that row is, is not a second finding
        rows = [(t, sum(PARTS[t]) - (50 if t == "Dunmore" else 0)) for t in TOWNS]
        one = table("Town      Senior      Share", [(t, n, f"{n / 20:.1f}%") for t, n in rows + [("Seven towns", sum(n for _, n in rows))]])
        two = table("Town      A      B      C      D", [(t, *PARTS[t]) for t in TOWNS]
                    + [("Seven towns", *(sum(PARTS[t][i] for t in TOWNS) for i in range(4)))])
        self.assertEqual(texts(report(one, two)), [(1, "Dunmore 136 6.8%")])
        self.assertEqual(odd[0].where[1][0], 2)               # the other table's row, on its own page
        self.assertIn("Dunmore", odd[0].where[1][1])

    def test_a_total_that_one_column_does_not_add_up_to(self):
        rows = [(t, *PARTS[t]) for t in TOWNS]
        total = [sum(r[i] for r in rows) for i in range(1, 5)]
        good = report(table("Town      A      B      C      D", rows + [("Seven towns", *total)]))
        self.assertEqual(texts(good), [])
        total[2] += 60
        bad = report(table("Town      A      B      C      D", rows + [("Seven towns", *total)]))
        self.assertEqual(texts(bad), [(1, "Seven towns " + " ".join(map(str, total)))])

    def test_a_row_total_that_is_not_the_sum_of_its_row(self):
        rows = [[t, *PARTS[t], sum(PARTS[t])] for t in TOWNS]
        rows[4][5] = 751
        self.assertEqual(texts(report(table("Town      A      B      C      D    All", rows))), [(1, "East Lea 41 0 52 67 751")])

    def test_a_percent_change_that_the_row_does_not_give(self):
        pairs = [("Ashby", 1200, 1500), ("Brook Hill", 800, 1000), ("Carver", 2300, 2100), ("Dunmore", 640, 700),
                 ("East Lea", 910, 1210), ("Fenwick", 3000, 3330)]
        rows = [[n, f"{a:,}", f"{b:,}", f"{(b - a) / a * 100:.1f}%"] for n, a, b in pairs]
        self.assertEqual(texts(report(table("Town       2015      2025    Change", rows))), [])
        rows[2][3] = "-18.7%"
        self.assertEqual(texts(report(table("Town       2015      2025    Change", rows))), [(1, "Carver 2,300 2,100 -18.7%")])

    def test_rounded_figures_may_be_a_little_off(self):
        rows = [("Ashby", "1,120", "160"), ("Brook Hill", "650", "90"), ("Carver", "790", "430"), ("Dunmore", "480", "710"),
                ("East Lea", "345", "1,460"), ("Total", "3,380", "2,860")]
        self.assertEqual(texts(report(table("Town      Rental     Owner", rows))), [])

    def test_figures_that_are_not_meant_to_add_up(self):
        medians = [("Ashby", "$61,700", "34"), ("Brook Hill", "$58,900", "41"), ("Carver", "$72,950", "38"),
                   ("Dunmore", "$49,300", "29"), ("Total", "$60,100", "36")]
        self.assertEqual(texts(report(table("Town      Median income     Median age", medians))), [])
        levels = [("Owner homes", 700, 800), ("  One unit", 650, 730), ("  Two or more", 50, 70), ("Rental homes", 300, 350),
                  ("  One unit", 100, 120), ("  Two or more", 200, 230), ("Total homes", 1000, 1150)]
        self.assertEqual(texts(report(table("Kind        2015       2025", levels))), [])

    def test_a_row_of_medians_under_rows_that_add_up(self):
        rows = [[f"${10 * i},000 to ${10 * i + 9},999", sum(PARTS[t]), *PARTS[t]] for i, t in enumerate(TOWNS, 1)]
        rows.append(["Median income", "$58,214", "$31,907", "$57,488", "$69,326", "$84,159"])
        self.assertEqual(texts(report(table("Income   All   Under 25   25-44   45-64   65+", rows))), [])

    def test_growth_rates_written_without_a_percent_sign(self):
        years = lambda i: [1000 + 90 * i, 1100 + 70 * i, 1210 + 110 * i, 1260 + 140 * i, 1400 + 150 * i]
        rows = [(t, *years(i), 100 - 20 * i, f"{11.3 - 1.9 * i:.1f}", 50 + 30 * i, f"{4.1 + 2.3 * i:.1f}") for i, t in enumerate(TOWNS)]
        total = [sum(r[j] for r in rows) for j in range(1, 7)] + ["3.1", sum(r[8] for r in rows), "11.9"]
        self.assertEqual(texts(report(table("Town  2012  2022  2032  2042  2052  No.  Pct.  No.  Pct.", rows + [("Total", *total)]))), [])

    def test_a_row_named_like_a_figure(self):
        # "2 units" is the name of a row, not its first figure
        kinds = [("1-unit, detached", 2340, 1755, 1482, 1590, 2015), ("2 units", 83, 0, 0, 0, 0), ("3 or 4 units", 46, 0, 27, 0, 0),
                 ("5 units or more", 11, 8, 126, 343, 455)]
        rows = [("Owner homes", *(sum(k[i] for k in kinds) for i in range(1, 6)))] + kinds
        self.assertEqual(texts(report(table("Kind   Ashby  Brook Hill  Carver  Dunmore  East Lea", rows))), [])

    def test_an_average_in_a_row_of_totals(self):
        rows = [(t, 1000 + 90 * i, 1100 + 70 * i, 60 + 9 * i, 410 + 35 * i, f"${30 + 3 * i},{417 + i}") for i, t in enumerate(TOWNS)]
        rows.append(("Totals", *(sum(r[j] for r in rows) for j in range(1, 5)), "$38,920"))
        self.assertEqual(texts(report(table("Town   2015   2025   Schools   Staff   Typical pay", rows))), [])

    def test_a_change_column_is_as_loose_as_the_columns_it_comes_from(self):
        # each year's rows add up within rounding; the change column takes the rounding of both
        old = [3121, 7312, 1617, 3020, 3238, 1409, 2836, 3984]
        new = [n + d for n, d in zip(old, (181, -64, 412, 75, 110, 161, 37, 283))]
        names = TOWNS + ["Hatfield"]
        rows = [(t, a, b, b + 40, b - a) for t, a, b in zip(names, old, new)]
        total = (sum(old) - 4, sum(new) + 4, sum(new) + 320)
        rows.append(("Total", *total, total[1] - total[0]))
        self.assertEqual(texts(report(table("Town      2015      2025      2026    Change", rows))), [])

    def test_a_total_that_is_off_by_next_to_nothing(self):
        rows = [(t, 90000 + 9131 * i, 81000 + 7717 * i, 77000 + 8123 * i, 60000 + 5477 * i) for i, t in enumerate(TOWNS)]
        total = [sum(r[j] for r in rows) for j in range(1, 5)]
        total[1] += 60
        self.assertEqual(texts(report(table("Town      A      B      C      D", rows + [("Total", *total)]))), [])

    def test_columns_that_happen_to_be_equal(self):
        # 2024 is often the same as 2023, so "2025 minus the change since 2024" often gives 2023 too
        rows = [(t, 80 + 11 * i, 90 + 12 * i, 90 + 12 * i - (4 if t == "Carver" else 0), 97 + 13 * i) for i, t in enumerate(TOWNS)]
        rows = [(t, a, c, b, d, d - b) for t, a, b, c, d in rows]
        self.assertEqual(texts(report(table("Town    2015    2023    2024    2025    Change", rows))), [])

    def test_small_figures_that_add_up_by_chance(self):
        rows = [("Need in town", 25, 18, 19, 14, 25, 116), ("Need from outside", 11, 8, 4, 6, 10, 49),
                ("Homes planned", 52, 30, 47, 104, 52, 160), ("Homes wanted", 64, 37, 52, 109, 61, 251)]
        self.assertEqual(texts(report(table("Step   Ashby  Brook Hill  Carver  Dunmore  East Lea  Fenwick", rows))), [])

    def test_the_steps_of_a_calculation_are_not_parts_of_a_total(self):
        # homes to build = homes wanted - homes planned, but never less than none: the last column adds up the towns
        wanted, planned = [61, 22, 18, 34, 83, 145], [25, 0, 4, 80, 97, 31]
        build = [max(0, w - p) for w, p in zip(wanted, planned)]
        rows = [(name, *row, sum(row)) for name, row in (("Homes wanted", wanted), ("(minus) Homes planned", planned),
                                                         ("(equals) Homes to build", build))]
        self.assertEqual(texts(report(table("Step   Ashby  Brook Hill  Carver  Dunmore  East Lea  Fenwick  All", rows))), [])

    def test_a_part_that_is_left_open(self):
        # "--" is a figure the source doesn't give, not a zero
        rows = [("Total firms", 810, 826, 844, 861, 835), ("Farms", 31, 33, 36, 36, "--"), ("Shops", 69, 72, 75, 77, 79),
                ("Offices", 710, 721, 733, 748, 724)]
        self.assertEqual(texts(report(table("Kind   2021  2022  2023  2024  2025", rows))), [])
        across = [[t, *PARTS[t], sum(PARTS[t])] for t in TOWNS]
        across[5][2] = "--"
        self.assertEqual(texts(report(table("Town      A      B      C      D    All", across))), [])

    def test_a_total_that_stands_over_its_parts(self):
        rows = [("Ashby", 690, "37.5%"), ("Brook Hill", 220, "12.0%"), ("Carver", 250, "13.6%"), ("Total jobs", "1,840", "100.0%"),
                ("Under 10 miles", 870, "47.3%"), ("10 to 24 miles", 590, "32.1%"), ("25 to 50 miles", 270, "14.7%"),
                ("Over 50 miles", 110, "6.0%")]
        self.assertEqual(texts(report(table("Place     Count     Share", rows))), [])

    def test_the_rows_of_a_whole_that_leave_a_part_out(self):
        # no other column shows that the rows should add up, so this is for the AI step to decide, not for a rule
        share = [("Less than $25,000", 1100), ("$25,000 to $49,999", 1900), ("$50,000 to $99,999", 3400), ("$100,000 or more", 2300)]
        rows = [(n, f"{v:,}", f"{v / 100:.1f}%") for n, v in share] + [("Total households", "10,000", "100%")]
        odd = odd_figures(report(table("Income      Households      Share", rows)))
        self.assertEqual([" ".join(o.text.split()) for o in odd], ["Total households 10,000 100%"])
        self.assertFalse(odd[0].sure)
        self.assertIn("8,700", odd[0].calculation)

    def test_one_total_split_in_two_ways(self):
        by_income = [("Low income", "1,980 units", "1,730 units", "250 units"), ("Middle income", "1,020 units", "610 units", "410 units"),
                     ("High income", "2,000 units", "360 units", "1,640 units"), ("Total units", "5,000 units*", "2,700 units", "2,300 units")]
        by_kind = [("Houses", "2,800 units", "900 units", "1,900 units"), ("Duplexes", "300 units", "280 units", "20 units"),
                   ("Apartments", "1,900 units", "1,820 units", "80 units"), ("Total", "5,000 units*", "3,000 units", "2,000 units")]
        odd = odd_figures(report(table("Income   Total   Rental   Owner", by_income), table("Kind   Total   Rental   Owner", by_kind)))
        self.assertEqual([(o.page, " ".join(o.text.split()), o.sure) for o in odd],
                         [(2, "Total 5,000 units* 3,000 units 2,000 units", False)])

    def test_a_diagram_whose_top_box_is_not_the_sum_of_the_boxes_under_it(self):
        def boxes(top):
            return (f"               Homes needed in Ashby\n\n                         All homes\n                            {top}\n\n"
                    "            For sale                              Rental\n               356                                  56\n\n"
                    "    Houses         Apartments         Full price          Reduced           Shared\n"
                    "      301              55                 33               15                8\n")
        self.assertEqual(texts(report(boxes(412))), [])
        self.assertEqual(texts(report(boxes(340))), [(1, "All homes 340")])
        self.assertEqual(texts(report(boxes(412) + "\n" + boxes(340))), [(1, "All homes 340")])      # the second of two
        self.assertEqual(texts(report(boxes(340) + "\n" + boxes(412))), [(1, "All homes 340")])


LEFT_OUT = table("Income      Households      Share", [
    ("Less than $25,000", "1,100", "11.0%"), ("$25,000 to $49,999", "1,900", "19.0%"), ("$50,000 to $99,999", "3,400", "34.0%"),
    ("$100,000 or more", "2,300", "23.0%"), ("Total households", "10,000", "100%")])


class RightTables(unittest.TestCase):
    """Tables that are right, each in a way that looks like a mistake."""
    def left_alone(self, head, rows, above=""):
        self.assertEqual([o.finding for o in odd_figures(report(above + table(head, rows)))], [])

    def test_a_part_that_starts_in_the_last_year(self):
        parts = [("Ashby shelter", "", "", "", "", "480"), ("Food boxes", "1,210", "1,340", "1,405", "1,520", "1,610"),
                 ("Rent help", "820", "870", "905", "990", "1,015")]
        whole = ("Total", "2,030", "2,210", "2,310", "2,510", "3,105")
        head = "Program                            2019         2020         2021         2022         2023"
        self.left_alone(head, [*parts, whole])
        self.left_alone(head, [whole, *parts[1:], parts[0]])

    def test_an_average_over_two_parts(self):
        rows = [("Households", "3,600", "2,400", "6,000"), ("Residents", "9,720", "5,280", "15,000"), ("Children", "2,310", "1,190", "3,500"),
                ("Seniors", "1,450", "610", "2,060")]
        head = "                                 Owners      Renters          All"
        self.left_alone(head, [*rows, ("Household income ($)", "82,000", "41,000", "64,500")])
        self.left_alone(head, [*rows, ("Vacant (%)", "12", "18", "15")])
        self.left_alone("Town                          Homes       People     Children       Income",
                        [("Ashby", "3,600", "9,720", "2,310", "82,000"), ("Marlowe", "2,400", "5,280", "1,190", "41,000"),
                         ("Total", "6,000", "15,000", "3,500", "65,600")])

    def test_figures_times_a_small_one_that_add_up_by_chance(self):
        self.left_alone("Hours a day                 Share          Pay      For a day",
                        [("One", "0.1", "$2,500", "$25,000"), ("Two", "0.5", "$43,917", "$87,834"), ("Three", "1.0", "$87,834", "$87,834"),
                         ("Four", "1.0", "$65,000", "$65,000"), ("Five", "1.0", "$58,000", "$58,000"), ("Six", "1.0", "$52,000", "$52,000"),
                         ("Seven", "1.0", "$47,000", "$47,000"), ("Eight", "1.0", "$61,000", "$61,000")])

    def test_a_change_written_without_its_sign(self):
        rows = [("Ashby", "3,600", "2,400", "1,200"), ("Marlowe", "1,810", "1,190", "620"), ("Okafor", "950", "610", "340"),
                ("Dunmore", "2,120", "1,380", "740"), ("Tilbury", "1,020", "1,680", "660")]
        self.left_alone("Town                           2015         2020       Change", rows)
        self.left_alone("Town                           2015         2020     % change",
                        [("Ashby", "3,600", "4,400", "22%"), ("Marlowe", "1,810", "2,190", "21%"), ("Okafor", "950", "1,110", "17%"),
                         ("Dunmore", "2,120", "2,380", "12%"), ("Tilbury", "1,680", "1,020", "39%")])

    def test_people_counted_once(self):
        rows = [("Meals", "1,240", "310", "4,120", "890"), ("Beds", "560", "120", "1,210", "410"), ("Total", "1,800", "430", "5,330", "1,105")]
        self.left_alone("Service                       Visits        Nights        Hours       People", rows, "People are counted once (unduplicated).\n\n")
        self.assertEqual(len(odd_figures(report(table("Service                       Visits        Nights        Hours         Cost", rows)))), 1)

    def unsure(self, head, rows):
        """What a rule can't settle by itself is for the AI step: it is handed over, never called an error."""
        self.assertEqual([o.sure for o in odd_figures(report(table(head, rows)))], [False])

    def test_something_taken_off_that_is_nothing_elsewhere(self):
        for none in ("0", "-"):
            self.left_alone("                                2019         2020         2021         2022         2023",
                            [("Homes at the start", "400", "450", "500", "560", "610"), ("Built", "50", "50", "60", "50", "40"),
                             ("Demolished", none, none, none, none, "12"), ("Homes at the end", "450", "500", "560", "610", "638")])
            self.left_alone("Town                           Start        Built         Lost          End",
                            [("Ashby", "400", "50", none, "450"), ("Marlowe", "310", "42", none, "352"), ("Carver", "655", "31", none, "686"),
                             ("Okafor", "518", "64", none, "582"), ("Dunmore", "610", "40", "12", "638"), ("Tilbury", "207", "19", none, "226")])

    def test_a_change_in_points_under_changes_in_percent(self):
        rows = [("Homes", "3,600", "4,140", "15.0%"), ("Kitchens", "1,200", "1,320", "10.0%"), ("Cooks", "2,410", "2,530", "5.0%"),
                ("Meals", "8,000", "9,600", "20.0%"), ("Residents", "9,720", "10,206", "5.0%")]
        head = "Town                            2015         2020       Change"
        self.left_alone(head, [*rows, ("Poverty", "12.0%", "15.0%", "3.0%")])
        self.left_alone(head, [*rows, ("Homes owned by residents", "64.0%", "61.0%", "-3.0%")])

    def test_a_column_that_is_not_added_up(self):
        towns = [("Ashby", "1,210", "420", "610", "1,905"), ("Marlowe", "1,340", "515", "702", "2,110"), ("Carver", "905", "310", "480", "1,420"),
                 ("Total", "3,455", "1,245", "1,792", "5,435")]
        for name, last in (("Busiest day", ("110", "120", "95", "290")),
                           ("Capacity", ("40", "49", "30", "100"))):
            self.unsure(f"Kitchen                        Meals       Snacks       Drinks       Visits {name}", [(*r, x) for r, x in zip(towns, last)])
        self.left_alone("Kitchen                        Meals       Snacks       Drinks       Visits Unique visitors",
                        [(*r, x) for r, x in zip(towns, ("880", "930", "610", "2,050"))])

    def test_people_who_stand_in_more_than_one_column(self):
        rows = [("Meals", "1,210", "1,340", "905", "3,455"), ("Snacks", "420", "515", "310", "1,245"), ("Drinks", "610", "702", "480", "1,792"),
                ("Visits", "1,905", "2,110", "1,420", "5,435"), ("Visitors", "880", "930", "610", "2,050")]
        self.unsure("                               Ashby      Marlowe       Carver          All", rows)

    def test_two_tables_of_different_years(self):
        names = ["Ashby", "Marlowe", "Carver", "Okafor", "Dunmore", "Tilbury"]
        was = [(21, 14), (32, 11), (18, 25), (44, 13), (25, 31), (16, 17)]
        now = was[:-1] + [(28, 17)]
        for a, b, n in (("Staff in 2019", "Staff in 2024", 0), ("Staff, March 2024", "Staff, April 2024", 0), ("Staff", "Cooks and helpers", 1)):
            one, two = (title + "\n\n" + table("Town                           Cooks      Helpers        Total", [(t, x, y, x + y) for t, (x, y) in zip(names, staff)])
                        for title, staff in ((a, was), (b, now)))
            self.assertEqual(len(odd_figures(report(one, two))), n, a)

    def test_a_gap_that_is_none(self):
        rows = [("Ashby", "3,600", "2,400", "1,200"), ("Marlowe", "1,810", "1,190", "620"), ("Carver", "950", "610", "340"),
                ("Okafor", "2,120", "1,380", "740"), ("Dunmore", "1,020", "1,680", "0"), ("Tilbury", "1,500", "900", "600")]
        self.left_alone("Town                            Need       Supply          Gap", rows)

    def test_which_of_two_tables_is_wrong_is_not_for_a_rule(self):
        doc = demand(lambda t: sum(PARTS[t]) - (50 if t == "Dunmore" else 0))
        self.assertEqual([(o.page, o.sure) for o in odd_figures(doc)], [(1, False)])

    def test_rows_that_never_line_up_are_no_table(self):
        rows = ["Ashby  1  2", "Marlowe                                        3  4", "Carver                  5                                                                   6"]
        odd_figures(report("\n".join(rows)))              # nothing to compare, and no crash

    def test_a_long_table_takes_no_time(self):
        rows = [(f"Town {'abcdefghij'[i // 100]}{'abcdefghij'[i // 10 % 10]}{'abcdefghij'[i % 10]}",
                 *(f"{100 + (i * k * 37) % 900:,}" for k in range(1, 9))) for i in range(400)]
        whole = ("Total", *(f"{sum(int(r[k].replace(',', '')) for r in rows):,}" for k in range(1, 9)))
        start = time.process_time()
        self.left_alone("Town" + "".join(f"Col {k}".rjust(13) for k in range(8)), [*rows, whole])
        self.assertLess(time.process_time() - start, 4)


def off_by_some():
    """A table whose last column is the sum of the others in every row but one."""
    rows = [[t, *PARTS[t], sum(PARTS[t]) - (50 if t == "Dunmore" else 0)] for t in TOWNS]
    return table("Town      A      B      C      D    All", rows)


class InACheck(unittest.TestCase):
    def check(self, *pages, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "report.txt"
            f.write_text("\n\n".join(pages), encoding="utf-8")
            return run(str(f), [], cache=Path(tmp) / "cache", find_sources=False, **kw)[0]

    def says(self, result):
        quote = [{"source": "D", "where": "page 1", "quote": "Total households 10,000 100%"}]
        return answer(text=json.dumps({"evidence": quote, "calculation": "", "finding": "The rows leave 1,300 households out.",
                                       "result": result, "no_source_case": ""}))

    def test_a_table_that_disagrees_is_reported_without_ai(self):
        rec = self.check("The seven towns need 9,000 homes by 2050.", off_by_some())
        self.assertEqual(rec["claims"], [])                          # a note or the row's name may explain it: no result by rule
        flagged = [c for c in rec["not_checked"] if c["id"].startswith("T")]
        self.assertEqual([(c["text"], c["reason"]) for c in flagged], [("Dunmore 64 0 39 83 136", "undecided")])
        self.assertIn("add up to 186, not 136", flagged[0]["note"])
        ids = [c["id"] for c in rec["claims"] + rec["not_checked"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_tables_that_agree_add_nothing_to_a_check(self):
        rec = self.check("The seven towns need 9,000 homes by 2050.", *demand().pages)
        self.assertEqual(len(rec["claims"]) + len(rec["not_checked"]), 1)

    def test_what_a_rule_cannot_settle_is_listed_as_not_checked_without_ai(self):
        rec = self.check("A table of incomes.", LEFT_OUT)
        self.assertEqual(rec["claims"], [])
        self.assertEqual([(c["text"], c["reason"]) for c in rec["not_checked"]], [("Total households 10,000 100%", "undecided")])
        self.assertIn("8,700", rec["not_checked"][0]["note"])

    @unittest.skipIf(anthropic is None, "anthropic not installed")
    def test_the_ai_is_told_what_is_odd_and_decides(self):
        with api(self.says("doesnt_match")) as calls:
            rec = self.check("A table of incomes.", LEFT_OUT, ai="anthropic")
        self.assertEqual(len(calls), 1)
        self.assertIn("The 4 rows above add up to 8,700", str(calls.sent[0]["messages"]))
        self.assertEqual([(c["text"], c["result"], c["method"]) for c in rec["claims"]],
                         [("Total households 10,000 100%", "doesnt_match", "judged")])

    @unittest.skipIf(anthropic is None, "anthropic not installed")
    def test_a_table_row_the_ai_finds_nothing_wrong_with_is_not_listed(self):
        # a table row states no claim; it is looked at only because something seemed off
        for result in ("matches", "your_input", "undecided"):
            with api(self.says(result)):
                rec = self.check("A table of incomes.", LEFT_OUT, ai="anthropic")
            self.assertEqual((rec["claims"], rec["not_checked"]), ([], []), result)

    @unittest.skipIf(anthropic is None, "anthropic not installed")
    def test_a_table_row_the_ai_could_not_look_at_stays_listed(self):
        with api(NO_CREDIT):
            rec = self.check("A table of incomes.", LEFT_OUT, ai="anthropic")
        self.assertEqual([c["text"] for c in rec["not_checked"]], ["Total households 10,000 100%"])

    def test_only_the_pages_asked_for(self):
        for pages, found in (({1}, 1), ({2}, 0)):       # a text file has only one page, so the report is given as it is read
            with mock.patch("causiva_check.check.load", return_value=report(off_by_some(), "The end.")):
                self.assertEqual(len([c for c in self.check("", pages=pages)["not_checked"] if c["id"].startswith("T")]), found)


if __name__ == "__main__":
    unittest.main()
