"""Finding a quote word for word in a source's text."""
import time
import unittest

from causiva_check.sources import Source
from causiva_check.textmatch import find, quoted


class LineEndings(unittest.TestCase):
    def test_a_table_row_after_a_label_that_ends_in_a_hyphen(self):
        page = ("Area                 Single-family   Multi-family   Total   Share\n"
                "Northport-Carver-\n"
                "                     41,302          12,518         53,820  23.3%\n"
                "Greenfield\n")
        self.assertIsNotNone(find("41,302          12,518         53,820  23.3%", page, 0.9))

    def test_a_range_of_years_split_over_two_lines(self):
        self.assertIsNotNone(find("in 2020-2025", "Permits rose in 2020-\n2025 in every county.", 1.0))

    def test_a_word_split_over_two_lines_is_still_joined(self):
        self.assertIsNotNone(find("more apartments were built", "In 2024 more apart-\n  ments were built.", 1.0))


class EvidenceWordForWord(unittest.TestCase):
    SPENT = "The county of Ashby spent $2.4 million on its kitchens in the year 2024, the council said."
    SHARES = "Marlowe kitchens closed: 12% in the year 2023 and then 30% in the year 2024, the council said."
    FELL = "The number of meals in the schools of Ashby fell by 12% between the years 2019 and 2023."

    def test_every_figure_is_the_sources_own(self):
        for quote, source in ((self.SPENT.replace("2.4", "4.2"), self.SPENT),
                              ("In the year 2024 the kitchens of Ashby served 412 meals to the residents of Marlowe.",
                               "In the year 2024 the kitchens of Ashby served 412,030 meals to the residents of Marlowe."),
                              ("the kitchens of Ashby served 412", "In 2024 the kitchens of Ashby served 412,030 meals."),
                              (self.SPENT.replace("$2.4 million", "5.12%"), self.SPENT.replace("$2.4 million", "12.5%")),
                              (self.SHARES.replace("12%", "X").replace("30%", "12%").replace("X", "30%"), self.SHARES)):
            self.assertFalse(quoted(quote, source), quote)

    def test_a_minus_is_part_of_the_figure(self):
        source = "Ashby   -12%\nMarlowe   9%\nmeals changed by –$412 in 2019 -2023, by rule B-25"
        for quote in ("Ashby -12%", "Ashby | −12%", "Marlowe 9%", "changed by -$412 in 2019-2023", "by rule B-25"):
            self.assertTrue(quoted(quote, source), quote)
        for quote in ("Ashby 12%", "Marlowe -9%", "meals changed by $412"):
            self.assertFalse(quoted(quote, source), quote)

    def test_every_word_is_the_sources_own(self):
        for quote, source in ((self.FELL.replace("fell", "rose"), self.FELL), (self.SPENT.replace("million", "billion"), self.SPENT),
                              (self.FELL, self.FELL.replace("fell", "never fell")), (self.FELL.replace("fell", "hardly fell"), self.FELL),
                              (self.SPENT, self.SPENT.replace("spent", "plans to have spent")),
                              ("few kitchens closed", "In 2024 a few of the kitchens closed."), ("lawful closing", "the unlawful closing")):
            self.assertFalse(quoted(quote, source), quote)

    def test_a_right_quote_is_found(self):
        for quote, source in ((self.SPENT, self.SPENT), (self.SHARES, self.SHARES), (self.FELL, self.FELL),
                              (self.SPENT, self.SPENT.replace("2024,", "2024,17")), (self.SPENT, self.SPENT.replace("2024", "2024.56")),
                              (self.SPENT, self.SPENT.replace("kitchens", "kitchens12")), (self.SPENT, self.SPENT.replace(" in the year", "3 in the\nyear")),
                              (self.SPENT, self.SPENT.replace("kitchens", "kit chens")), (self.SPENT.replace("kitchens", "on-site kitchens"), self.SPENT.replace("kitchens", "onsite kitchens")),
                              ("In the year 2024 the kitchens of Ashby served 412,030 meals to the residents.",
                               "In the year 2024 the kitchens of Ashby served 412,\n030 meals to the residents.")):
            self.assertTrue(quoted(quote, source), source)

    def test_the_number_of_a_note_at_the_start_of_its_line(self):
        source = "They opened 30 kitchens.\n12Town of Ashby, Meals in the schools (2024).\n13Town of Marlowe, Cooks (2023)."
        for quote in ("Town of Ashby, Meals in the schools (2024).", "Meals in the schools (2024). Town of Marlowe", "12 Town of Ashby"):
            self.assertTrue(quoted(quote, source), quote)
        self.assertFalse(quoted("In Ashby meals were served", "In Ashby\n12meals were served."))

    def test_a_quote_that_starts_or_ends_inside_a_label(self):
        source = "5c Meals in Ashby | 30 | rule A5 | $10k"
        self.assertTrue(quoted("c. Meals in Ashby | 30", source))
        for quote in ("5 | $10k", "rule A5 | $10"):
            self.assertFalse(quoted(quote, source), quote)

    def test_the_number_of_a_note_right_after_a_figure(self):
        for quote, source in (("The kitchens served 1,412.", "The kitchens served 1,412.19\nHowever, Ashby closed 30 of them."),
                              ("It closed in 2019-20. Ashby", "It closed in 2019-20.5 Ashby opened it again."),
                              ("under rule B-7-30, which replaced it", "under rule B-7-30,34 which replaced it")):
            self.assertTrue(quoted(quote, source), quote)
        for quote, source in (("It rose by 5.", "It rose by 5.12 points in Ashby."), ("It rose by 5", "It rose by 5.12 In Ashby it fell."),
                              ("It rose by 5.", "It rose by 5.12."), ("served 412, and closed", "served 412,030 and closed")):
            self.assertFalse(quoted(quote, source), quote)

    def test_a_mark_is_told_from_a_figure(self):
        for quote, source in (("The cooks of Ashby said so", "The cooks [12] of Ashby [3, 4] said so."), ("fell by 30% in Ashby", "fell by 30%7 in Ashby"),
                              ("closed the kitchens. Ashby", "closed the kitchens.12,13 Ashby"), ("in 2024 Ashby", "in 2024.17 Ashby")):
            self.assertTrue(quoted(quote, source), quote)
        for quote, source in (("The cooks [30] of Ashby", "The cooks of Ashby"), ("in 2020 Ashby", "in 2020-25 Ashby"), ("at 10 in Ashby", "at 10:30 in Ashby"),
                              ("paid $2024 in Ashby", "paid $2024.56 in Ashby"), ("the kitchens of Ashby", "the kitchens 12 of Ashby"), ("fell by 5%", "fell by .5%"),
                              ("Ashby spent $10", "Ashby spent $10k"), ("Ashby served 412", "Ashby served 412,\n030 meals"), ("", "Ashby"), ("... %", "12%")):
            self.assertEqual(quoted(quote, source), "", quote)

    def test_a_word_split_over_two_lines_of_a_column(self):
        s = Source("S1", "file", ["The council closed 30 kit-     Meals are served until\nchens in Ashby last year.      nine on weekdays.",
                                  "The council closed 12 kitchens in Ashby."])
        s.columns = {1: "The council closed 30 kit-\nchens in Ashby last year.\nMeals are served until\nnine on weekdays.", 2: ""}
        s.saved = "kitchens.pdf"
        self.assertEqual(s.quote_at("The council closed 30 kitchens in Ashby last year."), (1, "The council closed 30 kitchens in Ashby last year"))
        self.assertIsNone(s.quote_at("The council closed 30 kitchens in Marlowe last year."))

    def test_a_sentence_with_other_text_beside_its_next_line_is_found_in_its_column(self):
        quote, left = "The kitchens of Ashby ... served 412 meals a day", "The mayor said it was a good year for the town.\nThe kitchens of Ashby, open all year for the town, and\nthose of Marlowe served 412 meals a day. And the cooks"
        a, b, c = left.split("\n")
        s = Source("S1", "file", [f"{a:<66}Bread is baked in the hall\n{b}\n{c:<66}The council could also play a part"])
        s.columns, s.saved = {1: left + "\nBread is baked in the hall\nThe council could also play a part"}, "kitchens.pdf"
        self.assertEqual(s.quote_at(quote), (1, quote))
        self.assertIsNone(s.quote_at("The kitchens of Ashby ... The council could also play a part"))

    def test_many_quotes_in_a_long_source_take_little_time(self):
        towns = [a + b + c for a in "BCDFGHM" for b in "aeiou" for c in ("rlow", "shby", "nton", "lden", "rver", "stead", "wick", "ford")]
        source = Source("S1", "file", ["\n".join(f"In {1900 + n} the kitchens of {town} served {n * p + 7},{n:03} meals and closed."
                                                 for n in range(40)) for p, town in enumerate(towns)])
        start = time.process_time()
        for p, town in enumerate(towns):
            self.assertEqual(source.quote_at(f"kitchens of {town} served")[0], p + 1)
            self.assertIsNone(source.quote_at(f"kitchens of {town} closed"))
        self.assertLess(time.process_time() - start, 15)

    def test_a_cell_and_the_label_of_its_row(self):
        row = "Town  Kitchens  Cooks  Meals\nAshby   1,412   30   412,030\nMarlowe   9,310   12   30,412"
        for quote in ("Ashby 1,412 30 412,030", "Ashby | 1,412 | 30 | 412,030", "Ashby 412,030", "Marlowe ... 30,412"):
            self.assertTrue(quoted(quote, row), quote)
        for quote in ("Ashby 412", "Ashby 1,412 kitchens", "Ashby 12"):
            self.assertFalse(quoted(quote, row), quote)

    def test_the_right_place_is_found_behind_a_similar_one(self):
        source = self.FELL.replace("Ashby", "Marlowe") + "\n" + self.FELL.replace("schools", "schools12")
        self.assertEqual(quoted(self.FELL, source), self.FELL.replace("schools", "schools12").rstrip("."))

    def test_the_parts_around_an_omission(self):
        rows = "Kitchens closed by town\nMarlowe   12%\nAshby   9%\nCarver   30%"
        for quote in ("Ashby ... 12%", "Ashby … 30%", "Carver ... Ashby"):
            self.assertFalse(quoted(quote, rows), quote)
        self.assertTrue(quoted("Ashby ... 9%", rows))
        text = "The council of Ashby spent $2.4 million on its kitchens, after a long debate, in 2024.\nIt hired 30 cooks, and it opened 412 kitchens."
        for quote in ("The council of Ashby spent $2.4 million on its kitchens ... in 2024", "It hired 30 cooks… it opened 412 kitchens"):
            self.assertTrue(quoted(quote, text), quote)
        self.assertFalse(quoted("Ashby spent $2.4 million on its kitchens… it opened 412 kitchens", text))
        for source in ("The council did not plan to close 30 kitchens.", "The council never wanted to close 30 kitchens."):
            self.assertFalse(quoted("The council ... close 30 kitchens", source), source)
        self.assertFalse(quoted("it opened 412 kitchens ... The council of Ashby spent $2.4 million", text))

    def test_an_omission_never_joins_two_statements(self):
        quote, last = "Ashby's kitchens served ... 412 meals in 2031", "412 meals in 2031"
        for between in ("300 meals in 2030; those of Marlowe served", "300 meals in 2030. Those of Marlowe served", "300 meals in 2030.\nThose of Marlowe served",
                        "300 meals in 2030.12 Those of Marlowe served", "“a warm lunch.” Those of Marlowe served", "lunch (Okafor, 2031). Marlowe served",
                        "lunch. 18 kitchens of Marlowe served", "300 meals in 2030\n\nMarlowe served", "300 meals in 2030\n• Marlowe served",
                        "300 meals in 2030\n- Marlowe served", "300 meals in 2030\n2. Marlowe served", "| 300 meals in 2030\nMarlowe served |",
                        "  300 meals\nMarlowe served  ", "the county lunch\nMarlowe   380   ", "\nMarlowe's kitchens   ",
                        "the county    In the spring of this year Marlowe counted", "a warm lunch!  Marlowe served"):
            source = f"Ashby's kitchens served {between} {last}."
            self.assertEqual(quoted(quote, source), "", source)
            self.assertTrue(quoted(quote, source + f" Ashby's kitchens served only {last}."), source)          # the right place is behind it
        for between in ("lunch and, the council said,", "lunch in the long\nhall of the town and then", "a day, at No. 5 in the U.S. town,", "\n  ",
                        "| small; old | 300 |", "  small; old   300  ", "| Closed in May. | 300 |", "lunch (see p. 12), e.g. bread,", "3.5 to"):
            source = f"Ashby's kitchens served {between} {last}."
            self.assertTrue(quoted(quote, source), source)

    def test_a_sentence_goes_on_in_the_next_line(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for source in ("12   The kitchens of Ashby, open all\n     year, LAST", "•  The kitchens of Ashby, open all\n   year, LAST", "1.   The kitchens of Ashby, open all\nyear, LAST",
                       "2.9   The kitchens of Ashby, open all year in\nthe town and in\nMarlowe, LAST", "(a)\tThe kitchens of Ashby, open all\n\tyear, LAST",
                       "   o   The kitchens of Ashby and of\n       Marlowe LAST", "3.  The kitchens of Ashby, open all year long for the cooks of\n    the towns and villages all around the lake of Carver\n    County, LAST", "13.  Lunch. The kitchens of Ashby, open all\n     year, LAST",
                       "Lunch             The kitchens of Ashby, open all year\n                  for everyone in town, LAST",
                       "The kitchens of Ashby, open all year for  everyone in town,\nLAST",
                       "The kitchens of  Ashby, open all  year for the cooks and  everyone in\nthe town and  those who visit it on  the day of the fair, LAST",
                       "The kitchens of Ashby, open all year for\neveryone in town, LAST Bread is      The cooks of Carver\nbaked there.      came in May.",
                       "The kitchens of Ashby, as J. R. Carver found, LAST", "The kitchens of Ashby, as J.\nR. Carver and T. M. Okafor found, LAST"):
            source = source.replace("LAST", last)
            self.assertTrue(quoted(quote, source), source)

    def test_a_line_with_a_gap_is_not_joined_with_another_statement(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for source in ("12   The kitchens of Ashby closed in May\n13   Those of Marlowe LAST", "•  The kitchens of Ashby closed in May\n•  those of Marlowe LAST",
                       "a)  The kitchens of Ashby closed\nb)  those of Marlowe LAST", "•  The kitchens of Ashby closed in May\n   and June\nMarlowe LAST",
                       "1.   The kitchens of Ashby\nMarlowe LAST", "1   The kitchens of Ashby served lunch\n    Marlowe LAST", "12   The kitchens of Ashby\n     Marlowe   380   LAST", "12   The kitchens of Ashby   380\n     and Marlowe LAST",
                       "Lunch   The kitchens of Ashby in May\n        Marlowe LAST", "May   The kitchens of Ashby closed in May\nand those of Marlowe LAST",
                       "•  The kitchens of Ashby closed in May\n                         those of Marlowe LAST",
                       "The kitchens of Ashby  closed\nand those of Marlowe  LAST", "The kitchens of Ashby closed for all of the winter  300\nand those of Marlowe  LAST",
                       "The kitchens of Ashby closed in the months  bread is baked in the town\nof May. Carver's hall did so in the spring  and those of Marlowe LAST",
                       "The kitchens of Ashby by\ntown   380   LAST", "The kitchens of Ashby by the\nname of the town   LAST",
                       "The kitchens of Ashby closed in the U.S. Those of Marlowe LAST", "The kitchens of Ashby closed in Hall J. Those of Marlowe LAST"):
            source = source.replace("LAST", last)
            self.assertEqual(quoted(quote, source), "", source)

    def test_an_omission_never_joins_two_rows_columns_or_points(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for source in ("Carver                             Open all year, unlike\n                                   the kitchens of Ashby\nMarlowe LAST",       # the next row under a wrapped last cell
                       "Lunch     Bread is baked for\n          the kitchens of Ashby and\n          of Carver\nthose of Marlowe LAST",
                       "May    The kitchens of Ashby closed\n       those of Marlowe LAST",                            # "those" had room in the line above
                       "The kitchens of Ashby closed\n\nthose of Marlowe LAST",
                       "The cooks are all from Ashby   Carver lent the hall\nand the kitchens of Ashby\nthose of Marlowe LAST   Carver closed",
                       "Bread is baked in the hall   The cooks came in May\nand the kitchens of Ashby\nthose of Marlowe LAST    Carver closed in the autumn",
                       "the kitchens of Ashby in May of 2031   Carver LAST\nhad more cooks than the town hall had   And it was told by the mayor of all",
                       "In  the year 2023 the kitchens of Ashby were  the cooks of Marlowe LAST\nclosed for the whole of the long winter.      a record for the town.",      # one gap is the gutter
                       "a record for the town and for all of us.      the cooks of Carver said.\nIn  the year 2023 the kitchens of Ashby were  those of Marlowe LAST",
                       "In  the year 2023 the kitchens of Ashby were  the cooks of Marlowe LAST\nin the  month of May and again in the autumn  and it was a  record for\nthe  town and for all the cooks of this  one  county of Carver, said the mayor."):
            source = source.replace("LAST", last)
            self.assertEqual(quoted(quote, source), "", source)
            self.assertEqual(quoted(quote.replace("The", "the"), source), "", source)

    def test_an_omission_never_joins_two_points_of_a_list(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for first, second in (("1. ", "2. "), ("(a) ", "(b) "), ("a) ", "b) "), ("a. ", "b. "), ("→ ", "→ "), ("✓ ", "✓ "), ("– ", "– "), ("o ", "o "), ("\uf0b7 ", "\uf0b7 "),
                              ("3.   ", "     a. "), ("3.   ", "     (i) "), ("3.   ", "     ii. 30% of "), ("i. ", "ii. 12 of "), ("•  ", "   o "), ("•  ", "   → "), ("•  ", "   2. "), ("", "1. "), ("", "(1) ")):
            source = f"{first}The kitchens of Ashby were all closed in the spring\n{second}those of Marlowe {last}"
            self.assertEqual(quoted(quote, source), "", source)
        for source in ("The kitchens of Ashby (a) opened in May, as planned, and\n(b) LAST", "The kitchens of Ashby won in the case of Okafor\nv. Carver, then LAST",
                       "The kitchens of Ashby, as the mayor said (see\np. 12 of the plan), LAST", "The kitchens of Ashby, for a cost of more than\n2.5 million, LAST",
                       "The kitchens of Ashby, which has three\n(3) halls for everyone, LAST"):
            source = source.replace("LAST", last)
            self.assertTrue(quoted(quote, source), source)

    def test_lines_that_begin_alike_are_points_of_a_list(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for first, second in (("A. ", "B. "), ("I. ", "II. "), ("IV. ", "V. "), ("H. ", "I. "), ("1.1 ", "1.2 "), ("2.1.3 ", "2.1.4 "), ("— ", "— "), ("1: ", "2: "), ("2030: ", "2031: "), ("[1] ", "[2] "),
                              ("» ", "» "), ("> ", "> "), ("+ ", "+ "), ("~ ", "~ "), ("1.", "2."), ("1)", "2)"), ("(1)", "(2)"), ("1 ", "2 "), ("1- ", "2- "), ("1/ ", "2/ "), ("-", "-"), ("–", "–"),
                              ("Q1. ", "Q2. "), ("Step 1. ", "Step 2. "), ("[ ] ", "[x] "), ("ü ", "ü "), ("[1]\u200b", "[2]\u200b"), ("»\u200b", "»\u200b"), ("", "B. "), ("", "II. ")):
            for between in ("", "\nand in all of the long and cold winter of that year"):
                source = f"{first}The kitchens of Ashby were all closed in the spring{between}\n{second}those of Marlowe {last}"
                self.assertEqual(quoted(quote, source), "", source)
        source = f"The kitchens of Ashby were all closed in the spring\nA. those of Marlowe {last}\nB. those of Carver closed"
        self.assertEqual(quoted(quote, source), "", source)
        for source in ("The kitchens of Ashby, as the mayor and J.\nR. Carver said, LAST", "The kitchens of Ashby, for a cost of\n1.2 million in all, LAST", "The kitchens of Ashby, for a cost of\n1.1 million in May and\n1.2 million in June, LAST",
                       "The kitchens of Ashby, as the audit says\n[2] and the mayor too, LAST", "The kitchens of Ashby in the north of town\n— all three of them — LAST", "The kitchens of Ashby closed from\n2030 to\n2031 and LAST",
                       "The kitchens of Ashby, run by Okafor\n& Carver, LAST", "The kitchens of Ashby, open until\n9 p.m. and on Sundays to\n11 p.m., LAST"):
            source = source.replace("LAST", last)
            self.assertTrue(quoted(quote, source), source)

    def test_the_end_of_a_bracket_or_a_numbered_place_is_no_point_of_a_list(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for source in ("(see Table\n12)", "(see Annex\nB)", "(up in May from\n30)", ", as shown in the plan (Figure\n3) and the audit,", "(listed under letter\na)", "in Hall 3 (that is, in section\nc) of the town",
                       "(see the plan of the town, Table 3 (b), and Table\n12)", "(by Okafor and Carver,\nA. and others)", "are\n(a) open all year and (b) free, and", "are\n(1) open all year, (2) warm and\n(3) free, and",
                       "are, as the audit says in section\n(c) of the plan, the best and", ", as the audit says in Table\n(3) of the plan,", ", under paragraph 4\n(b) of the rules,", "(see sections (a) and\n(b) of the plan)",
                       "are\n(a)\u200bopen all year and (b) free, and", ", as in Annex B\n(2) of the plan,"):
            source = f"The kitchens of Ashby {source} {last}"
            self.assertTrue(quoted(quote, source), source)
        for source in ("1) The kitchens of Ashby (all of them closed\n2) those of Marlowe LAST", "(a) The kitchens of Ashby closed in section\n(b) those of Marlowe LAST",
                       "(a) The kitchens of Ashby were all closed in spring\n(b) those of Marlowe, and (c) those of Carver LAST", "The kitchens of Ashby were closed (all of them):\n1) those of Marlowe LAST",
                       "The kitchens of Ashby (among them:\n• those of Marlowe LAST)", "The kitchens of Ashby, phase 2\n1. those of Marlowe LAST", "The kitchens of Ashby, Annex B\n2) those of Marlowe LAST",
                       "The kitchens of Ashby, all in the hall\n2. those of Marlowe LAST"):
            source = source.replace("LAST", last)
            self.assertEqual(quoted(quote, source), "", source)

    def test_a_text_that_ends_in_the_edge_of_a_cell(self):
        for end in (" |", "\t"):
            self.assertTrue(quoted("The kitchens of Ashby ... served 412 meals a day", "The kitchens of Ashby were all closed in the spring, and served 412 meals a day" + end))

    def test_lines_of_a_sentence_can_begin_with_numbers_that_follow_each_other(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for source in ("The kitchens of Ashby were open for\n12 weeks in spring and for\n13 weeks in autumn and LAST", "The kitchens of Ashby were open for\n12 weeks and LAST\nThe hall was full.\nThe cooks came from\n13 towns.",
                       "The kitchens of Ashby (see Marlowe,\n2030) and the halls (see Okafor,\n2031) LAST", "The kitchens of Ashby, run by\nA. Carver and by\nB. Marlowe, LAST",
                       "The kitchens of Ashby, all but the old one (group\n1) and the new one (group\n2), LAST", "The kitchens of Ashby (with 30 cooks,\n12 helpers) and the halls (with 9 cooks,\n13 helpers) LAST"):
            source = source.replace("LAST", last)
            self.assertTrue(quoted(quote, source), source)
        for source in ("1. The kitchens of Ashby closed, and\n2. those of Marlowe LAST", "1 The kitchens of Ashby closed, and\n2 those of Marlowe LAST", "a) The kitchens of Ashby closed, or\nb) those of Marlowe LAST",
                       "A. The kitchens of Ashby closed, and\nB. Those of Marlowe LAST", "1. The kitchens of Ashby closed, as we were told of\n2. those of Marlowe LAST",
                       "1 The kitchens of Ashby closed in\n2 those of Marlowe LAST", "1 Bread is baked in\nthe kitchens of Ashby in\n2 those of Marlowe LAST", "A. The kitchens of Ashby closed in\nB. Those of Marlowe LAST", "1 The kitchens of Ashby closed (all of them\n2 those of Marlowe (and of Carver) LAST",
                       "1) The kitchens of Ashby closed (all of them,\n2) those of Marlowe LAST", "(1) The kitchens of Ashby closed in\n(2) those of Marlowe LAST", "Step 1. The kitchens of Ashby closed in\nStep 2. those of Marlowe LAST"):
            source = source.replace("LAST", last)
            self.assertEqual(quoted(quote, source), "", source)

    def test_parts_right_next_to_each_other_are_no_sentence_over_two_rows(self):
        rows = "Marlowe    The cooks left the town hall\n           kitchens of Ashby\nCarver served 412 meals a day   Closed in May"
        self.assertFalse(quoted("kitchens of Ashby ... Carver served 412 meals", rows))
        self.assertFalse(quoted("closed the kitchens of Ashby. ... Carver served 412 meals", "It closed the kitchens of Ashby. Carver served 412 meals."))
        for source in ("It closed the kitchens of Ashby, ... Carver served 412 meals.", "It closed the kitchens of Ashby… Carver served 412 meals.",        # the source has the dots itself
                       "It closed the kitchens of Ashby, Carver served 412 meals.", "It closed the kitchens of Ashby and of\nCarver served 412 meals."):
            self.assertTrue(quoted("closed the kitchens of Ashby ... Carver served 412 meals", source), source)

    def test_a_title_before_initials_and_a_paragraph_of_a_law(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for source in ("The kitchens of Ashby, as Dr. J. R. Marlowe said, LAST", "The kitchens of Ashby, as we were told by Mr. J. Marlowe, LAST", "The kitchens of Ashby, as Prof. J.\nR. Marlowe and Mrs. T. Okafor say, LAST",
                       "The kitchens of Ashby, under 12 U.S.C. 1841\n(c) as the council reads it, LAST", "The kitchens of Ashby, under 30 C.F.R. § 412.5\n(c) as the council reads it, LAST"):
            source = source.replace("LAST", last)
            self.assertTrue(quoted(quote, source), source)
        for source in ("The kitchens of Ashby closed, said Dr. J. R. Marlowe. Those of Carver LAST", "The kitchens of Ashby are run by Dr. J. Those of Marlowe LAST", "The kitchens of Ashby closed in 2031\n(c) those of Marlowe LAST",
                       "(b) The kitchens of Ashby closed under 12 U.S.C. 1841\n(c) those of Marlowe LAST", "The kitchens of Ashby closed under 12 U.S.C. 1841\n2. those of Marlowe LAST"):
            source = source.replace("LAST", last)
            self.assertEqual(quoted(quote, source), "", source)

    def test_a_sentence_that_ends_in_a_letter(self):
        quote, last = "The kitchens of Ashby ... served 412 meals a day", "served 412 meals a day."
        for first in ("were given a C. A. Okafor's kitchens in Marlowe", "were given a grade of C. J. Okafor's kitchens in Marlowe", "are in zone B. A. Carver's kitchens", "are in zone B. Carver's kitchens",
                      "are in Hall A. B. Carver's cooks", "are in halls A and C. T. M. Okafor's kitchens", "went from B to C. A. Okafor's kitchens", "are in halls A, B, C. Marlowe",
                      "are in District C. J. Okafor's kitchens", "are in District C. Okafor's kitchens", "are on Street C. J. Okafor's kitchens", "are in Sector C. J. Okafor's kitchens", "are in Region E. J. Okafor's kitchens",
                      "fall under Article C. J. Okafor's kitchens", "use Method A. J. R. Okafor's kitchens", "were closed by Order B. J. Okafor's kitchens", "are in Halls A and B. J. Okafor's kitchens", "use method J. R. Okafor's kitchens", "were rated B. J. Okafor's kitchens", "were given an A. J. Okafor's kitchens"):
            self.assertEqual(quoted(quote, f"The kitchens of Ashby {first} {last}"), "", first)
        for first in ("of J. R. Carver", ", as J. R. Carver found,", "run by T. Okafor", "of Robert J. Carver", "and J. R. R. Okafor", "in the U. S. Department", "(C. A. Okafor, cook)",
                      ", run by the W. K. Carver Foundation,", "in a hall named after the A. B. Carver family", ", run by the T. Okafor Trust,", ", which are in Annex B and J. Carver Hall,", ", a J. R. Carver project,",
                      "in the district Mayor J. R. Carver knows", "in the street and the region of Robert J. Carver", ", as the mayor J. R. Carver said,", "at J. R. Carver's hall", ", like those in C. A. Okafor's hall,"):
            self.assertTrue(quoted(quote, f"The kitchens of Ashby {first} {last}"), first)
        for first, rest in (("for all of the", "W. K. Carver Foundation"), ("of the town and of", "J. R. Carver"), ("and as the mayor", "J. R. Carver said"), ("of Robert J.", "R. Carver")):      # in the next line, set in
            self.assertTrue(quoted(quote, f"12   The kitchens of Ashby, {first}\n     {rest}, {last}"), first)
        self.assertEqual(quoted(quote, f"12   The kitchens of Ashby, all in the District\n     C. J. Okafor's kitchens {last}"), "")

    def test_the_minus_of_the_first_figure_is_given_back(self):
        for quote in ("-12% in Ashby", "-$412 in Ashby"):
            self.assertEqual(Source("S1", "file", [f"Meals: {quote}."]).quote_at(quote), (1, quote))
        for quote, source in (("-12% in Ashby", "a rise of 10-12% in Ashby"), ("$412 in Ashby", "a loss of $-412 in Ashby")):
            self.assertFalse(quoted(quote, source), quote)

    def test_a_long_dash_is_no_minus(self):
        source = "Ashby spent more than the median town —15 meals more than Marlowe—\nlawful closing of kitchens."
        for quote in ("15 meals more than Marlowe", "the median town — 15 meals more", "the median town —15 meals", "lawful closing"):
            self.assertTrue(quoted(quote, source), quote)

    def test_a_figure_grouped_by_apostrophes_or_spaces_is_one_figure(self):
        for source in ("Ashby served 412'030 meals in 2024", "Ashby served 412’030 meals in 2024", "Ashby served 412 030 meals in 2024",
                       "Ashby served 1 412 030 meals in 2024", "Ashby served 412,\n030.5 meals in 2024"):
            for quote in ("Ashby served 412 meals in 2024", "Ashby served 412", "Ashby served 1 412", "030 meals", "412 meals"):
                self.assertFalse(quoted(quote, source), (quote, source))
            self.assertTrue(quoted(source, source), source)
        for sep in "', ":
            for other in "', ":
                self.assertTrue(quoted(f"served 1{sep}412{sep}030 meals", f"Ashby served 1{other}412{other}030 meals"), sep + other)
        self.assertTrue(quoted("Ashby 30 412 380", "Ashby   30   412   380"))
        self.assertTrue(quoted("Ashby | 30 | 412 | 380", "Ashby 30 412 380"))
        for row in ("Ashby   30   -412", "Ashby   30"):
            self.assertFalse(quoted("Ashby 30 412", row), row)
        self.assertFalse(quoted("Ashby 30,412", "Ashby   30   412"))
        self.assertFalse(quoted("Ashby is 5 tall", "Ashby is 5'10 tall"))

    def test_the_digits_of_a_name_are_no_note(self):
        for quote, source in (("CO emissions fell in Ashby", "CO2 emissions fell in Ashby"), ("In FY Ashby served 30", "In FY25 Ashby served 30"),
                              ("Q meals rose by 5% in Ashby", "Q3 meals rose by 5% in Ashby"), ("rule KTB in Ashby", "rule KTB30 in Ashby"),
                              ("Ashby served 2012 meals", "Ashby served 2012500 meals"), ("Ashby | 2012", "Ashby | 2012500 | 30"),
                              ("Ashby | 2012", "Ashby | 201250 | 30"), ("in 2024 Ashby", "in 202417 Ashby")):
            self.assertFalse(quoted(quote, source), quote)

    def test_a_quote_never_starts_or_ends_inside_a_word_split_over_two_lines(self):
        for quote, source in (("lawful closing of kitchens", "the un-\nlawful closing of kitchens"), ("adequate kitchens", "Ashby had in-\n  adequate kitchens"),
                              ("The cook is mean", "The cook is mean-\ningful to Ashby")):
            self.assertFalse(quoted(quote, source), quote)
        self.assertTrue(quoted("The cook is mean-", "The cook is mean-\ningful to Ashby"))       # the quote shows that it is cut

    def test_the_number_of_a_house_is_no_denial(self):
        self.assertTrue(quoted("The council ... closed 30 kitchens", "The council runs Ashby at No. 5 and closed 30 kitchens"))
        self.assertFalse(quoted("The council ... closed 30 kitchens", "The council said no, and closed 30 kitchens"))

    def test_only_figures_of_the_same_row_are_left_out(self):
        for row in ("Ashby   412   Marlowe   30", "Ashby   412\n30   9", "Ashby   412\nMarlowe   30"):
            self.assertFalse(quoted("Ashby 30", row), row)

    def test_the_parts_around_an_omission_are_near_each_other(self):
        for first, last, gap in (("Ashby", "Marlowe", " "), ("The council of Ashby met", "and closed 30 kitchens there", "\n")):
            for words, near in ((30, True), (90, False)):
                text = f"{first}{gap}{'cooks ' * words}{last}"
                self.assertEqual(bool(quoted(f"{first} ... {last}", text)), near, (first, words))

    def test_a_quote_with_many_omissions_takes_little_time(self):
        start = time.process_time()
        row = "Town   2019   2020\nAshby   " + "   ".join(["0"] * 24) + "\nMarlowe   0   8"
        self.assertFalse(quoted("Ashby ... " + "0 ... " * 12 + "8", row))
        self.assertFalse(quoted("the cooks ... " * 6 + "of Marlowe", "the cooks of Ashby " * 40))
        self.assertFalse(quoted("Ashby served 412", "Ashby served 412," + "\n" * 20000 + "380 of Marlowe"))
        self.assertLess(time.process_time() - start, 2)

    def test_many_omissions_in_a_long_table_take_little_time(self):
        quote = "The kitchens ... of ... Ashby ... were ... closed ... Marlowe served"
        for row, last in (("{}. The kitchens of Ashby were closed in May by the council", "\nMarlowe served"), ("The kitchens of Ashby   {}   were   closed   in May", "\nMarlowe served")):
            source = "\n".join(row.format(i) for i in range(3800)) + last
            quoted("Ashby", source)
            start = time.process_time()
            self.assertFalse(quoted(quote, source))
            self.assertLess(time.process_time() - start, 1.5)
            self.assertTrue(quoted(quote, source + "\n" + row.format(1) + " as Marlowe served lunch"))

    def test_a_long_indented_text_takes_little_time(self):
        def seconds(indent, lines):
            start = time.process_time()
            quoted("Ashby served many ... Marlowe closed in May", "\n".join([indent + "Ashby served many and it was. Marlowe closed in May"] * lines))
            return time.process_time() - start
        seconds("", 50)
        self.assertLess(seconds("    ", 3000), 3 * seconds("", 3000) + 0.5)

    def test_the_page_is_the_one_that_has_the_words(self):
        s = Source("S1", "file", ["To meet our second aim, across all 12 towns we asked the cooks and the owners.", "Other.", "To meet our third aim, across all 12 towns we asked the cooks and the owners."])
        self.assertEqual(s.quote_at("To meet our third aim, across all 12 towns we asked the cooks and the owners.")[0], 3)


if __name__ == "__main__":
    unittest.main()
