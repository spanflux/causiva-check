import re
import tempfile
import time
import tracemalloc
import unittest
from unittest import mock

from causiva_check import check, exact, judge, numbers
from causiva_check.exact import arithmetic, lookup, noticed
from causiva_check.extract import Claim, extract, key_figures, split_sentences
from causiva_check.numbers import find_numbers, meaningful
from causiva_check.sources import Source, Unreadable


class Numbers(unittest.TestCase):
    def test_digits_in_a_web_address_are_no_figures(self):
        text = "See https://example.org/bills/hb31-418, www.example.org/0007-6152 and (https://example.org/412/a): 45 cooks"
        self.assertEqual([n.value for n in find_numbers(text)], [45])

    def test_the_mark_of_a_note_is_no_figure(self):
        for text in ("Most kitchens (Marlowe)14 close early", "the “early kitchens”15 of the town", 'the "early kitchens"15 of the town',
                     "the kitchens [open]16 in town", "the towns’ kitchens’17 and cooks"):
            self.assertEqual(find_numbers(text), [], text)
        self.assertEqual([n.value for n in find_numbers("They opened in 2024.56 The next 412 kitchens")], [2024, 412])
        for text, value in (('He said "15 kitchens opened"', 15), ("the kitchens (15 of them)", 15), ("it used 2024.56 kWh", 2024.56),
                            ("a “15 kitchen” plan", 15)):
            self.assertEqual([n.value for n in find_numbers(text)], [value], text)

    def test_parse(self):
        n = {x.raw: x for x in find_numbers("rose 72% to $418,000 and $1.5 billion, about 3,740 people in 2025")}
        self.assertTrue(n["72%"].percent)
        self.assertEqual(n["$418,000"].value, 418000)
        self.assertEqual(n["$1.5 billion"].value, 1.5e9)
        self.assertTrue(n["3,740"].hedged)
        self.assertEqual([x.raw for x in meaningful(find_numbers("in 2025 there were 3 of 3,740"))], ["3,740"])

    def test_rounding(self):
        (a,) = find_numbers("$200,000")
        self.assertTrue(a.same_as(199640))
        self.assertFalse(a.same_as(206000))
        (b,) = find_numbers("12.1%")
        self.assertFalse(b.same_as(10.9, True))


def looked_up(claim, *pages):
    r = lookup(Claim("C1", "number", claim, 1), Source("S1", "file", list(pages)))
    return r and r["result"]


def noted(claim, *pages):
    return noticed(Claim("C1", "number", claim, 1), Source("S1", "file", list(pages)))


class ThreeFindings(unittest.TestCase):
    """A rule reports only what a reader can confirm with one look: the claim's own sentence, with the same figure or with
    another one. Every other pair goes to the AI step."""
    def test_the_same_words_mean_something_else_in_another_text(self):
        for claim, source in (("We surveyed 412 households in Ashby.", "We surveyed 390 households in Ashby."),
                              ("The margin of error is 3.1%.", "The margin of error is 4.2%."), ("The median age was 42.", "The median age was 38."),
                              ("It has 412 kitchens.", "Marlowe is a port. It has 390 kitchens."), ("There are 412 kitchens.", "There are 390 kitchens."),
                              ("The study covers 412 kitchens in Ashby.", "The study covers 390 kitchens in Ashby."),
                              ("The survey in Ashby had a response rate of 62%.", "The survey in Ashby had a response rate of 58%."),
                              ("In Ashby, 412 respondents cook at home.", "In Ashby, 390 respondents cook at home."),
                              ("The number of kitchens is 412.", "The number of kitchens is 390.")):
            self.assertIsNone(looked_up(claim, source), claim)
            self.assertIsNone(looked_up(claim, claim) if re.match("We|It|There|The (?:margin|study|survey)|In Ashby, 412 resp", claim) else None, claim)
        self.assertEqual(looked_up("Ashby has 412 kitchens.", "Ashby has 390 kitchens."), "doesnt_match")

    def test_a_count_is_no_rate_and_the_letter_a_is_no_article(self):
        for claim, source in (("The accident rate in Ashby was 42 in 2022.", "The number of accidents in Ashby was 61 in 2022."),
                              ("In Ashby, 412 people had hepatitis A in 2022.", "In Ashby, 412 people had hepatitis in 2022."),
                              ("In Ashby, 412 people had hepatitis A in 2022.", "In Ashby, 520 people had hepatitis in 2022."),
                              ("Ashby's budget is A$4.2 million.", "Ashby's budget is $4.2 million."), ("Ashby's budget is A$4.2 million.", "Ashby's budget is $3.1 million."),
                              ("Few of the 412 kitchens in Ashby are open.", "A few of the 412 kitchens in Ashby are open."),
                              ("Ashby's rate is 42%.", "Ashby's rate is \u2264 42%."), ("Ashby's rate is 42%.", "Ashby's rate is ~42%."),
                              ("Ashby has 412 kitchens.", "Ashby has 412 kitchens?"), ("Ashby's kitchens cost \u20b9412 a day.", "Ashby's kitchens cost \u20bd412 a day.")):
            self.assertIsNone(looked_up(claim, source), claim + " <- " + source)
        for claim, source in (("Ashby's wall is 7.5m high.", "Ashby's wall is 7.5 million high."), ("Last year 412 kitchens closed.", "Last year 390 kitchens closed."),
                              ("Ashby now has 412 kitchens.", "Ashby now has 390 kitchens."), ("Ashby has 400 kitchens.", "Ashby has 412 kitchens."),
                              ("Ashby has 4,000 kitchens.", "Ashby has 4,210 kitchens.")):       # a round figure may be a rounded one
            self.assertIsNone(looked_up(claim, source), claim + " <- " + source)
        self.assertEqual(looked_up("Ashby has 400 kitchens.", "Ashby has 512 kitchens."), "doesnt_match")
        self.assertEqual(looked_up("A kitchen in Ashby serves 412 meals.", "The kitchen in Ashby serves 412 meals."), "matches")

    def test_the_end_of_a_longer_sentence_is_no_sentence(self):
        claim = "Ashby has 412 kitchens."
        for pages in (["There is no evidence for the post which says that\nAshby has 412 kitchens."], ["The report says that the county of East\nAshby has 412 kitchens."],
                      ["Under the high scenario and with the new homes added\nAshby has 390 kitchens."],
                      ["There is no evidence for the post which says that\n\nAshby has 412 kitchens."],
                      ["Under the high scenario:\n\nAshby has 390 kitchens."],
                      ["Nobody believes the post which says that\n12", "Ashby has 412 kitchens."]):
            self.assertIsNone(looked_up(claim, *pages), pages)
        for pages in (["Kitchens by town\n\nAshby has 412 kitchens."], ["The ovens are old.\n12", "Ashby has 412 kitchens."], ["Ashby has\n412 kitchens."]):
            self.assertEqual(looked_up(claim, *pages), "matches", pages)
        line = Source("S1", "web", ["Kitchens by town\nAshby has 412 kitchens.\nOpening hours"], web_page=True)       # each line is a paragraph
        self.assertEqual(lookup(Claim("C1", "number", claim, 1), line)["result"], "matches")

    def test_only_the_source_a_claim_cites_speaks_against_it(self):
        def found(text, cited="", **files):
            doc = Source("D", "document", [text])
            sources = [Source(f"S{i}", "file", [t], file=f"/x/{name.replace('_', '-')}.txt") for i, (name, t) in enumerate(files.items(), 1)]
            r, _, note = check.check_claim(Claim("C1", "number", text, 1, cited=cited), doc, sources)
            return r["result"] if r else note
        off, hint = "no rule could decide; the AI step is off", "The source gives 42 here, not 48. (kitchens-2024.txt, the page: \u201cThere are 42 kitchens in Ashby.\u201d) No rule could decide; the AI step is off"
        old, new = "There are 42 kitchens in Ashby.", "Kitchens in Ashby: 48"
        claim = "There are 48 kitchens in Ashby (kitchens-2024.txt)."
        self.assertEqual(found(claim, "(kitchens-2024.txt)", kitchens_2023=old, kitchens_2024=new), off)       # last year's edition
        self.assertEqual(found(claim, "(kitchens-2024.txt)", kitchens_2023=new, kitchens_2024=old), hint)
        self.assertEqual(found(claim, "(kitchens-2024.txt)", kitchens_2023="There are 48 kitchens in Ashby.", kitchens_2024=old), hint)   # the cited one counts
        self.assertEqual(found("There are 48 kitchens in Ashby.", kitchens_2023=old, kitchens_2024=new), off)
        self.assertEqual(found("There are 48 kitchens in Ashby.", kitchens_2023=old), hint.replace("2024", "2023"))
        self.assertEqual(found("There are 48 kitchens in Ashby.", kitchens_2023=old, kitchens_2024="There are 48 kitchens in Ashby."), off)      # the claim names neither
        self.assertEqual(found(claim, "(kitchens-2024.txt)", kitchens_2023=old, kitchens_2024="There are 48 kitchens in Ashby."), "matches")

    def test_another_row_is_a_note_and_never_a_result(self):
        table = "Town Homes\nAshby 3,600\nMarlowe 2,400\nTotal 6,000"
        self.assertIsNone(looked_up("Ashby has 2,400 homes.", table))
        self.assertEqual(noted("Ashby has 2,400 homes.", table), "The source's row for Ashby doesn't show 2,400; 2,400 is on another row.")
        self.assertEqual(noted("Ashby has 3,600 homes.", table), "")
        self.assertIsNone(looked_up("Ashby has 2,400 rented homes.", "Homes by town (rented homes are in Table 4)\n\nAshby     3,600\nMarlowe   2,400\nCarver    1,900"))

    def test_what_speaks_of_something_else(self):
        for claim, source in (
                ("Ashby had 3,600 empty homes.", "Town council records show that 3,600 homes\nin Ashby were empty, up from 3,100 before."),
                ("The median household income in Ashby is $62,000.", "The median household income in Marlowe is $71,000."),
                ("Ashby has 450 vacant homes.", "Ashby vacant rental homes: 300"),
                ("The poverty rate in Ashby is 12.4%.", "The child poverty rate in Ashby is 18.1%."),
                ("Ashby's school kitchens served 4,100 breakfasts.", "Ashby's school kitchens served 5,200 lunches."),
                ("Ashby's unemployment rate was 4.2% in May 2023.", "Ashby's unemployment rate was 4.5% in June 2023."),
                ("Ashby's unemployment rate was 4.2% in May 2023.", "Ashby's unemployment rate was 4.2% in June 2023."),
                ("Ashby's kitchens served 4,100 meals in Q1.", "Ashby's kitchens served 5,200 meals in Q2."),
                ("Ashby spent $4.2 million on meals in FY23.", "Ashby spent $3.9 million on meals in FY22."),
                ("Ashby's 2020-21 budget was $4.2 million.", "Ashby's 2021-22 budget was $4.2 million."),
                ("Ashby spends 30% of its budget on meals.", "Ashby spends 12% of its budget on meals.\nIn Ashby 30% of the budget is for roads."),
                ("About 30% of Ashby cooks took a course.", "Ashby cooks: 31 took a course, 9% of them twice."),
                ("Ashby had 3,600 homes in 2020.", "Town  2015  2020\nAshby homes  3,600  4,140"),
                ("Ashby's main road is 12 miles long.", "Ashby's main road is 19.3 km long."),
                ("Ashby's kitchen budget is 4.2 million euros.", "Ashby's kitchen budget is $4.6 million."),
                ("Ashby's oven share is 12% higher than before.", "Ashby oven share: 12%"),
                ("Ashby's budget grew by 3.2%.", "Ashby budget change: -3.2%"),
                ("Ashby's budget grew by 3.2%.", "Ashby budget growth: (3.2%)")):
            self.assertNotEqual(looked_up(claim, source), "doesnt_match", claim)
            if not claim.startswith("Ashby had 3,600 empty"):
                self.assertIsNone(looked_up(claim, source), claim)

    def test_a_figure_is_confirmed_only_when_every_word_beside_it_is_the_source_s_too(self):
        for claim, source in (
                ("Carver baked 63% of the extra rye loaves that the region sold in 2031.", "Carver baked 63% of the extra oat loaves that the region sold in 2031."),
                ("Ashby has 412 empty homes.", "town=Ashby | homes=412 | kitchens=9\ntown=Carver | homes=300 | kitchens=4"),
                ("A long frost made the Marlowe kitchens lose guests in 2031 after the snow (-58 tables).", "The county let its kitchens lose tables (-58 tables) in 2031."),
                ("See Okafor, L., \"Ashby Bakes at Night\", County Times (June 19, 2031).",
                 "See Carver, T., \"Marlowe Shuts Two Ovens\", Town Post (June 19, 2031)."),
                ("since 19 June 2031.", "A cook wrote to the town on 19 June 2031."),
                ("Ashby spent 12% more on bread in 2024-28 than in 2019-20.", "Ashby spent 12% more on bread in 2024-25 than in 2019-20."),
                ("Ashby spent 12% more on bread in 2024/22.", "Ashby spent 12% more on bread in 2024/25."),
                ("Bread in the B23 towns costs $1.80 a loaf.", "Bread in the B20 towns costs $1.80 a loaf."),
                ("(37% globally).", "Globally, 37% of kitchens look for bakers."),
                ("In Marlowe queues are the main worry of the cooks, and the price of bread was at 46%.",
                 "Table 3: worries of the kitchens in Tilbury\nQueues  61%\nPrice of bread  46%"),
                ("Worldwide, queues are the main worry of the cooks, and the price of bread was at 55%.",
                 "Worries of the kitchens in Tilbury\nQueues  61%\nPrice of bread  55%")):
            self.assertIsNone(looked_up(claim, source), claim)

    def test_the_number_of_a_law_or_a_standard_confirms_nothing(self):
        for claim, source in (("No cook asked for a permit under s 914C(2) in Ashby.", "The town of Ashby gives each cook who asked a permit under s 914C(2)."),
                              ("Ashby ovens follow ISO 99812.", "The Carver ovens and the Ashby ovens don't follow ISO 99812."),
                              ("Ashby asked for S.B. 733 on bread.", "Bread: Ashby never asked for S.B. 733.")):
            self.assertIsNone(looked_up(claim, source), claim)
        self.assertEqual(looked_up("Ashby paid $412 to cooks under s 37B(4).", "In May, Ashby paid its way. Ashby paid $412 to cooks under s 37B(4)."), "matches")

    def test_the_number_of_a_submission_and_the_day_a_page_was_read_are_no_figures(self):
        for text in ("This guide is published under a Creative Commons Attribution 3.0 Scotland Licence.", "Derivatives 3.0 Scotland and Ashby Licence.", "No Derivatives 4.0 International License.", "Recipes are shared under CC BY-SA 4.0 International.",
                     "The photos come under the Open Government Licence v3.0.", "The code of the oven is free under the Apache License, Version 2.0.",
                     "The cooks (sub. 612, p. 8) proposed that it should be simpler.", "Ashby (submission no. 48) asked for more.", "Ovens cost more (Carver, zr. 14, p. 9).",
                     "Carver, The oven is cold, www.ashby.example/ovens (accessed 9 March 2031).", "Carver, Ovens, www.ashby.example/ovens (accessed 9"):
            self.assertEqual(key_figures(text), [], text)
        self.assertEqual([n.raw for n in key_figures("The town got 412 submissions, and 38 sub. teachers.")], ["412", "38"])

    def test_a_long_name_with_hyphens_is_read_at_once(self):
        start = time.time()
        extract(Source("D", "document", ["The kitchens of Ashby use Creative Commons" + "-A" * 40 + " for 412 pictures in 2031."]))
        self.assertLess(time.time() - start, 1)

    def test_a_licence_has_a_version_only_when_its_name_or_the_word_says_so(self):
        for text in ("Recipes are shared under CC BY 4.0.", "The photos (CC BY-NC-SA 3.0 IGO) show the lake.", "The plan is out under CC0 1.0 Universal.", "The list is under Creative Commons Attribution-ShareAlike 4.0 and may be copied.",
                     "The photos come under the Open Government Licence v3.0.", "The list is free under licence version 3.0.", "The code is free under the Apache License, Version 2.0, and may be copied.", "The code is under the Apache 2.0 licence.",
                     "The photos are free (CC-BY-4.0).", "The list is free under a Creative Commons licence 4.0.", "The photos come under the Open Government Licence 3.0.", "The code is under the GNU General Public License 3.0."):
            self.assertEqual(key_figures(text), [], text)
        for text, figure in (("Of the cooks with a licence 6.5% were women in 2023.", "6.5%"), ("The county paid per licence 7.5% more than in 2022.", "7.5%"), ("In Ashby a cook waits for a licence 4.5 months.", "4.5"),
                             ("Every kitchen in Ashby holds on average 2.0 licence types.", "2.0"), ("In 2023 the town issued 1.0 licence per cook.", "1.0"), ("Ashby has 3.0 Million Licence Holders.", "3.0 Million"),
                             ("The town charged $2.0 International Airport fees.", "$2.0"), ("The cost per licence 4.5 million in total was paid by the county.", "4.5 million"), ("The average mark was 4.0 International cooks gave higher ones.", "4.0"),
                             ("Ashby counts 1.0 Kitchen Licence for every 400 homes.", "1.0"), ("The fee for a licence 2.5 times higher than in Marlowe hurts cooks.", "2.5"), ("Ashby shares under CC BY 4.5 million photos.", "4.5 million"),
                             ("Creative Commons 2.5 percent of the photos came from Ashby.", "2.5 percent"), ("Cooks asked for a licence version 2.5 times as often.", "2.5"), ("Ashby shared under CC BY 4.5 GB of photos.", "4.5"),
                             ("The Ashby Kitchen Licence 2.5 was the mean of all marks.", "2.5")):
            self.assertIn(figure, [n.raw for n in key_figures(text)], text)

    def test_a_bounded_or_planned_figure_of_the_source_contradicts_nothing(self):
        for says in ("has at least 400", "has up to 600", "has 400+", "plans 600"):
            self.assertIsNone(looked_up("Ashby has 450 vacant homes.", f"Ashby {says} vacant homes."), says)

    def test_all_figures_of_a_claim_come_from_one_sentence(self):
        says = "Breakfasts cost $2.16 each, lunches cost $3.40 each and milk costs $0.40."
        self.assertEqual(looked_up(says, "The cooks keep a list. " + says), "matches")
        self.assertIsNone(looked_up("Breakfasts cost $2.16 each and milk costs $0.40.", says))             # for a reader
        self.assertIsNone(looked_up("Breakfasts cost $3.40 each and milk costs $0.40.", says))
        self.assertIsNone(looked_up("The cooks assume a 5% oven vacancy rate.", "The cooks assume a 2% oven vacancy rate and a 5% table vacancy rate."))
        self.assertIsNone(looked_up("Meals go to families with 30% to 90% of the usual income.", "Meals go to families with 30% to 50% of the usual income, "
                                                                                              "and with 50% to 90% of the usual income."))

    def test_only_the_same_sentence_confirms_a_claim(self):
        for claim, source in (
                ("Carver bakes 9.8% of the bread in the UK.", "Carver bakes 9.8% of the bread in the US."), ("Ashby has 4.2 GW of ovens.", "Ashby has 4.2 MW of ovens."),
                ("61% of Ashby cooks own an oven.", "61% of Ashby cooks with children own an oven."), ("Ashby has 412 kitchens.", "Ashby has 412 private kitchens."),
                ("Women in Ashby bake 421 loaves a year.", "In Ashby, men bake 421 loaves a year and women bake 384."),
                ("Ashby had 4,210 cooks in 2020.", "Ashby had 4,210 cooks in 2015 and 5,120 cooks in 2020."),
                ("In Ashby 42% of ovens use gas and 31% use oil.", "In Ashby 42% of ovens use oil and 31% use gas."),
                ("Burns in Ashby are 42 per 1,000 cooks.", "Burns in Ashby are 42 per 100,000 cooks."),
                ("In Ashby rye costs 12% more than oats.", "In Ashby oats cost 12% more than rye."), ("Ashby sent 412 cooks to Marlowe.", "Marlowe sent 412 cooks to Ashby."),
                ("Ashby has 412 kitchens in all.", "There is no evidence that Ashby has 412 kitchens in all."), ("Ashby has 412 kitchens in all.", "Ashby needs 412 kitchens in all."),
                ("Ashby has 2,400 owned ovens.", "Ovens owned\nAshby  3,600\nMarlowe  2,900\n\nOvens rented\nAshby  2,400\nMarlowe  1,800"),
                ("Ashby had 3,600 ovens in 2020.", "Ovens, 2015\nAshby  3,600\nMarlowe  2,900\n\nOvens, 2020\nAshby  4,140\nMarlowe  1,800"),
                ("Ashby has 412 ovens in all.", "town=Ashby | type=cold | ovens=412\ntown=Ashby | type=all | ovens=5000"),
                ("It spent $4.2 million on ovens in 2022.", "It spent $4.2 million on ovens in 2022.")):
            self.assertIsNone(looked_up(claim, source), claim + " <- " + source)
        for claim, source in (("The town of Ashby spent $4.2 million on ovens in 2022.", "Town of Ashby spent $4.2 million on ovens in 2022."),
                              ("61 percent of Ashby cooks own an oven.", "61% of Ashby cooks own an oven.")):
            self.assertEqual(looked_up(claim, source), "matches", claim)

    def test_a_row_of_another_table_contradicts_nothing(self):
        table = "Town  Ovens  Kitchens\nAshby  3,600  412\nMarlowe  2,400  318\nCarver  1,900  240"
        for claim in ("Ashby built 2,400 ovens.", "Ashby plans 2,400 ovens by 2030.", "Ashby had 2,400 ovens in 1995.", "Tilbury has 2,400 ovens, far more than Ashby."):
            self.assertIsNone(looked_up(claim, table), claim)
        self.assertTrue(noted("Ashby has 2,400 ovens.", table))
        for claim, source in (("Ashby bakes 125,000 loaves.", "Loaves ('000)   Rolls\nAshby  125  210,000\nMarlowe  340  125,000\nCarver  98  99,000"),
                              ("Ashby has 2,400 ovens.", "Town  Ovens\nEast Ashby  3,600\nMarlowe  2,400\nCarver  1,900"),
                              ("Ashby has 2,400 ovens.", "Town  Ovens\nAshby Park  3,600\nMarlowe  2,400\nCarver  1,900"),
                              ("Ashby County has 2,400 ovens.", "Town  Ovens\nAshby  3,600\nMarlowe  2,400\nCarver  1,900"),
                              ("In Ashby 21.4% of cooks are over 65.", "Cooks who own an oven\nAshby  61.0%\nMarlowe  21.4%\nCarver  44.2%"),
                              ("In Ashby 21.4% of cooks own no oven.", "Cooks who own an oven\nAshby  61.0%\nMarlowe  21.4%\nCarver  44.2%"),
                              ("Ashby baked 4,210 loaves in 2022.", "Ashby baked 4,350 loaves in 2022-23.")):
            self.assertIsNone(looked_up(claim, source), claim + " <- " + source)
            self.assertEqual(noted(claim, source), "", claim + " <- " + source)
        self.assertIsNone(looked_up("In Ashby 45.2% of ovens are rented.", "Ovens with a door\nAshby  54.8%\nMarlowe  45.2%\nCarver  60.1%"))
        self.assertIsNone(looked_up("Ashby is 612 miles from the sea.", "Distance from the sea, km\nAshby  985\nMarlowe  612\nCarver  94"))
        self.assertIsNone(looked_up("Ashby sent 412 cooks to Marlowe.", "Marlowe sent 520 cooks to Ashby."))



class WhatARuleLeavesOpen(unittest.TestCase):
    """A rule's result must be right every time. Where the same words can mean something else, the claim is left to a reader."""
    def left_open(self, *pairs):
        for claim, source in pairs:
            self.assertIsNone(looked_up(claim, source), claim + " <- " + source)
            self.assertIsNone(looked_up(source, claim), source + " <- " + claim)

    def test_percent_points_and_basis_points_are_three_units(self):
        said = "Turnout in Ashby rose 25{} in 2023."
        units = ["", "%", " percentage points", " basis points"]
        self.left_open(*((said.format(a), said.format(b)) for i, a in enumerate(units) for b in units[i + 1:]))
        self.left_open(("Turnout in Ashby rose 25 percentage points in 2023.", "Turnout in Ashby rose 32 basis points in 2023."))
        self.assertEqual(looked_up(said.format(" basis points"), said.format(" basis points")), "matches")
        self.assertEqual(looked_up(said.format(" percentage points"), said.format(" pp")), "matches")
        self.assertEqual(looked_up("Turnout in Ashby rose 25 percent in 2023.", said.format("%")), "matches")
        self.assertEqual(looked_up("Turnout in Ashby rose 32 basis points in 2023.", said.format(" basis points")), "doesnt_match")

    def test_a_letter_beside_a_figure_is_a_part_of_it(self):
        self.left_open(("Grade 3 land in Ashby covers 412 hectares.", "Grade 3a land in Ashby covers 412 hectares."), ("Grade 3b land in Ashby covers 412 hectares.", "Grade 3a land in Ashby covers 412 hectares."),
                       ("The Phase 2 trial in Ashby enrolled 412 cooks.", "The Phase 2a trial in Ashby enrolled 412 cooks."), ("The Phase 2 trial in Ashby enrolled 412 cooks.", "The Phase 2A trial in Ashby enrolled 412 cooks."),
                       ("In Ashby the lack of vitamin a fell to 412 cases.", "In Ashby the lack of vitamin fell to 412 cases."), ("Ashby's wall is 7.5m high.", "Ashby's wall is 7.5 M high."))
        self.assertEqual(looked_up("Grade 3a land in Ashby covers 412 hectares.", "Grade 3a land in Ashby covers 412 hectares."), "matches")
        self.assertEqual(looked_up("Grade 3a land in Ashby covers 412 hectares.", "Grade 3a land in Ashby covers 538 hectares."), "doesnt_match")

    def test_a_figure_in_brackets_can_be_a_loss(self):
        self.left_open(*((f"Ashby had an operating result of {a} in 2023.", f"Ashby had an operating result of {b} in 2023.") for a, b in (
            ("$412,000", "($412,000)"), ("$412,000", "$(412,000)"), ("$412,000", "( $412,000 )"), ("$412 million", "($412 million)"), ("412,000", "(412,000)"), ("$530,000", "($412,000)"), ("$530,000", "-$412,000"))))
        self.left_open(("Ashby's budget grew by 3.2%.", "Ashby's budget grew by (3.2%)."), ("Ashby's budget grew by 3.2%.", "Ashby's budget grew by (3.2)%."))
        self.assertEqual(looked_up("Ashby had a result of ($412,000) in 2023.", "Ashby had a result of ($412,000) in 2023."), "matches")
        self.assertEqual(looked_up("Ashby (412 kitchens) is a town by a lake.", "Ashby (412 kitchens) is a town by a lake."), "matches")

    def test_a_sentence_that_points_to_another_one_or_to_a_time_it_does_not_name(self):
        for claim in ("Of these, 412 live in Ashby.", "In the same year, Ashby served 412 meals.", "Since then, Ashby has served 412 meals.", "By then, Ashby had served 412 meals.", "Ashby served 412 meals last year.",
                      "In Ashby, 412 of them cook at home.", "In 2023 its kitchens in Ashby served 412 meals.", "Ashby then served 412 meals.", "Ashby served 412 meals that year.", "Ashby served 412 meals in the previous three years.",
                      "Ashby served 412 meals two years earlier.", "Ashby served 412 meals in the year before.", "Okafor says that in 2023 this kitchen in Ashby served 412 meals.", "In 2019 that kitchen in Ashby served 412 meals.",
                      "After that, Ashby served 412 meals.", "In Ashby another 412 meals were served in 2023.", "Ashby served a further 412 meals in 2023.", "Ashby served 412 more meals in 2023.", "In Ashby the others served 412 meals.",
                      "In 2023 both towns near Ashby served 412 meals.", "Ashby served 412 such meals in 2023.", "Over the past decade Ashby served 412 meals.", "In the third quarter Ashby served 412 meals.", "Ashby served 412 meals in March.",
                      "Ashby served 412 meals on Monday.", "412 were sold in Ashby in 2023.", "In Ashby, 412 were sold in 2023.", "Each served 412 meals in Ashby in 2023.", "Okafor says the town served 412 meals in 2023.",
                      "Okafor paid the council $412 in 2023.", "The measure stood at 412 points in Ashby.", "Ashby served 412 meals during the year.", "Ashby served 412 meals in the meantime.", "Ashby is where I served 412 meals in 2023.",
                      "As shown above, Ashby served 412 meals in 2023.", "The remaining 412 meals were served in Ashby in 2023.", "Ashby has served 412 meals so far.", "Ashby did so 412 times in 2023.",
                      "Ashby also served 412 meals in 2023.", "Ashby, by contrast, served 412 meals in 2023.", "In total, Ashby served 412 meals in 2023.", "Which served 412 meals in Ashby in 2023.", "The second kitchen in Ashby served 412 meals.",
                      "Ashby served 412 meals in Q3.", "Ashby served 412 meals at Christmas.", "Ashby served 412 meals in year two.", "Ashby served 412 meals within weeks.", "Ashby served 412 meals in less than a year.", "Ashby still serves 412 meals."):
            self.assertIsNone(looked_up(claim, claim), claim)
            self.assertIsNone(looked_up(claim, claim.replace("412", "538")), claim)
        for claim in ("Okafor says that Ashby served 412 meals in 2023.", "The kitchens that were open in Ashby served 412 meals.", "Ashby served 412 meals in March 2023.", "The town of Ashby served 412 meals in 2023.",
                      "In the year to March 2023 Ashby served 412 meals.", "Both Ashby and Marlowe served 412 meals in 2023.", "Ashby may serve 412 meals in 2031.", "Towns such as Ashby served 412 meals in 2023.",
                      "In the 2023 season Ashby served 412 meals.", "There were 412 kitchens in Ashby in 2023.", "The kitchen in Ashby served 412 meals in 2023.", "Ashby served more than 412 meals in 2023."):
            self.assertEqual(looked_up(claim, claim), "matches", claim)

    def test_a_percentage_that_may_be_an_average(self):
        for text in ("Rents in Ashby on average rose 4.6% from $400 in 2015 to $500 in 2020.", "Ashby saw average growth of 4.6% from 400 homes in 2015 to 500 homes in 2020.", "Rents rose at 4.6% from $400 in 2015 to $500 in 2020.",
                     "Rents rose 5% from $400 in 2015 to $500 in 2020.", "Rents grew steadily 11.8% from $400 in 2018 to $500 in 2020.", "Rents fell 29.3%, from $800 to $400.", "The mean rent rose 20% from $400 to $500.", "Rents rose 12.5%, from $400 to $500."):
            self.assertIsNone(arithmetic(Claim("C1", "number", text, 1)), text)
        for text in ("Rents rose 15%, from $400 to $500.", "Rents rose 4.6%, from $400 to $420."):
            self.assertEqual((arithmetic(Claim("C1", "number", text, 1)) or {}).get("result"), "doesnt_match" if "15%" in text else None, text)

    def test_a_change_between_figures_that_are_not_exact(self):
        for text in ("Membership in Ashby rose 20% from about 400 in 2015 to about 500 in 2020.", "Membership grew 30% from around 400 to around 500.", "Membership grew 32% from roughly 400 to 500.", "Membership grew 35% from over 400 to over 500.",
                     "Membership grew 40% from fewer than 400 to 500.", "Membership grew 35% from 400 or so to 500 or so.", "Membership fell 15% from nearly 500 to almost 400.", "Membership grew 20% from 400 to at least 500.",
                     "Membership grew 20% from 400 to 500 (rounded).", "Membership grew 20% from an estimated 400 to 500."):
            self.assertIsNone(arithmetic(Claim("C1", "number", text, 1)), text)
        self.assertEqual(arithmetic(Claim("C1", "number", "Membership grew 60% from about 400 to about 500.", 1))["result"], "doesnt_match")
        self.assertIsNone(arithmetic(Claim("C1", "number", "Membership grew 25% from about 400 to about 500.", 1)))

    def test_every_source_a_claim_cites_must_speak_against_it(self):
        claim = "Ashby served 412 meals in 2023 (kitchens.txt) (meals.txt)."
        def found(meals, cited="(kitchens.txt); (meals.txt)", text=claim, **more):
            sources = [Source("S1", "file", ["Ashby served 450 meals in 2023."], file="/x/kitchens.txt")]
            sources += [Source("S2", "file", [meals] if meals else [], file="/x/meals.txt", error="" if meals else "the file is empty")] if meals is not None else []
            r, _, note = check.check_claim(Claim("C1", "number", text, 1, cited=cited), Source("D", "document", [text]), sources)
            return r["result"] if r else "a hint" if note.startswith("The source gives 450 here, not 412.") else None
        for meals in ("The final count of meals that Ashby served in 2023 was 412, up from an estimate of 450.", "Meals by town\nAshby   412\nMarlowe   300", "", None, "Ashby served 460 meals in 2023.", "The kitchens of Ashby are old."):
            self.assertIsNone(found(meals), meals)
        self.assertEqual(found("Ashby served 450 meals in 2023."), "a hint")
        self.assertEqual(found("Ashby served 412 meals in 2023.", "(meals.txt)"), "matches")
        self.assertEqual(found("The kitchens of Ashby are old.", "(kitchens.txt)", "Ashby served 412 meals in 2023 (kitchens.txt)."), "a hint")
        for other in ("(kitchens.txt; https://ashby.example/meals)", "(kitchens.txt; Marlowe, 2023)", "(kitchens.txt) [4]", "(kitchens.txt); [3\u20135]", "(kitchens.txt; the county register)", "(kitchens.txt and the county register)",
                      "(kitchens.txt, County Register)", "(County Register) (kitchens.txt)", "(Marlowe, 2022, Okafor, 2023, kitchens.txt)", "(meals.csv, kitchens.txt)", "kitchens.txt, meals.txt", "(kitchens.txt & Okafor)"):
            self.assertIsNone(found(None, other, f"Ashby served 412 meals in 2023 {other}."), other)
        for one in ("(kitchens.txt, p. 3)", "(see kitchens.txt, accessed 3 May 2024)", "(Ashby Council, 2023, kitchens.txt)", "kitchens.txt, table 2"):
            self.assertEqual(found(None, one, "Ashby served 412 meals in 2023."), "a hint", one)

    def test_a_note_behind_a_claim_may_name_another_source(self):
        source = Source("S1", "file", ["Ashby served 450 meals in 2023."], file="/x/kitchens.txt")
        for text, result in (("The ovens are old, and few of them work. Ashby served 412 meals\nin 2023.4 The rest of them were sold.\n\nThe ovens are old.\n\n4 Marlowe, Homes of the County (2022), p. 3.\n", None), ("Ashby served 412 meals in 2023. 4 The rest of them were sold.\n", None),
                             ("Ashby served 412 meals in 2023. The rest of them were sold.\n", True), ("Ashby served 412 meals in 2023. 300 of them were sold in Marlowe.\n", None)):
            doc = Source("D", "document", [text])
            said = check.check_claim(next(c for c in extract(doc) if "412" in c.text), doc, [source])[2]
            self.assertEqual(said.startswith("The source gives 450 here, not 412."), bool(result), text)

    def test_a_note_behind_a_claim_that_is_broken_at_a_hyphen(self):
        source = Source("S1", "file", ["Ashby served 450 meals to older residents in 2023."], file="/x/kitchens.txt")
        for note, result in (("3", False), ("", True)):
            doc = Source("D", "document", [f"The ovens are old, and few of them work. Ashby served 412 meals to older resi-\ndents in 2023.{note} The rest of them were sold."])
            said = check.check_claim(next(c for c in extract(doc) if "412" in c.text), doc, [source])[2]
            self.assertEqual(said.startswith("The source gives 450 here, not 412."), result, note)

    def test_figures_that_fit_each_other_say_nothing_of_a_source(self):
        text = "Rents in Ashby rose 25% from $400 in 2015 to $500 in 2020."
        def found(*sources):
            r, _, note = check.check_claim(Claim("C1", "number", text, 1), Source("D", "document", [text]), [Source(f"S{i}", "file", [t], file=f"/x/{i}.txt") for i, t in enumerate(sources, 1)])
            return r["result"] if r else note
        worked = "no rule could decide; the AI step is off"
        self.assertEqual(found("Rents in Ashby rose 50% from $400 in 2015 to $600 in 2020."), worked)
        self.assertEqual(found("The kitchens of Ashby are old."), worked)
        self.assertEqual(found(text), "matches")
        self.assertEqual(found(), worked)

    def test_another_figure_is_a_note_and_never_a_result(self):
        for text in ("Ward {} in Ashby has old kitchens.", "The number of children aged {} in Ashby was 900 in 2023.", "Ashby Air sold {} jets in 2023.", "The kitchens of Ashby use {}% milk in every meal.",
                     "The cooks of Ashby served {} meals in 2031."):
            doc = Source("D", "document", [text.format(14)])
            r, _, note = check.check_claim(Claim("C1", "number", text.format(14), 1), doc, [Source("S1", "file", [text.format(15)], file="/x/a.txt")])
            self.assertIsNone(r, text)
            self.assertRegex(note, r"^The source gives 15%? here, not 14%?\.", text)

    def test_a_figure_that_was_changed_later_confirms_nothing(self):
        said = "The cooks of Ashby served 412 meals in 2023."
        for after in ("This was later revised to 300.", "The council later lowered that to 300.", "This overstates the number by 112.", "However, the audit counted 300.", "The audit cut it to 300.",
                      "That has since been updated.", "The council corrected the number to 300.", "It was restated as 300."):
            self.assertIsNone(looked_up(said, f"{said} {after}"), after)
        for above in ("Superseded", "Retracted", "Preliminary figures", "Provisional results", "Outdated figures", "Hoax", "Misinformation about the kitchens", "Withdrawn figures", "Old figures, since revised"):
            self.assertIsNone(looked_up(said, f"{above}\n\n{said}\n"), above)
        self.assertEqual(looked_up(said, f"{said} The ovens of Marlowe are new."), "matches")

    def test_a_source_full_of_figures_is_kept_once(self):
        rows = "\n\n".join(f"In {1900 + i % 100} Ashby counted " + ", ".join(f"{i}.{k}" for k in range(1, 13)) + " and 9 kitchens." for i in range(400))
        source = Source("S1", "file", [rows])
        looked_up("Ashby served 412 meals.", "Ashby served 412 meals.")                       # what is read only once is read before
        tracemalloc.start()
        lookup(Claim("C1", "number", "Ashby served 412 meals.", 1), source)
        kept = sum(s.size for s in tracemalloc.take_snapshot().filter_traces([tracemalloc.Filter(True, exact.__file__)]).statistics("filename"))
        tracemalloc.stop()
        self.assertLess(kept, 12 * len(rows))


class TheRowThatContradicts(unittest.TestCase):
    """A rule says "doesn't match" only when the source's row speaks of the same thing as the claim."""
    def test_another_year_period_or_measure_is_left_alone(self):
        for claim, row in (("Ashby had 4,210 vacant homes in 2022.", "Vacant homes in Ashby, 2018: 3,900"),
                           ("Ashby had 4,210 vacant homes in 2022.", "Vacant homes in Ashby: 3,900"),             # of which year?
                           ("Ashby had 4,210 vacant homes in 2022.", "Vacant homes, 2022\nVacant homes in Ashby: 3,900"),
                           ("The population of Ashby grew by 12%.", "Ashby population growth: 14%"),        # not the same words
                           ("The population of Ashby grew by 1,250 people over the decade.", "Population of Ashby, people: 1,830"),
                           ("The average rent in Ashby is $1,250 a month.", "The average rent in Ashby is $2,000 a year."),
                           ("One-bedroom rent in Ashby averages $1,250.", "Two-bedroom rent in Ashby averages $1,650."),
                           ("2-bedroom rent in Ashby averages $1,250.", "Three-bedroom rent in Ashby averages $1,650."),
                           ("Ashby has a population of 48,300.", "Population in thousands\nAshby population 48.3"),
                           ("Ashby has 4,210 vacant homes.", "Ashby vacant homes: 39,000"),
                           ("The share of owners in Ashby who cook is 41%.", "The share of renters in Ashby who cook is 52%."),
                           ("Ashby has 4,210 vacant homes.", "Ashby spent the spring on plans for a new hall, a school kitchen, a library and 3,900 homes, "
                                                             "many of them vacant since the mill closed its doors.")):
            self.assertIsNone(looked_up(claim, row), claim)

    def test_the_same_thing_with_another_figure_is_an_error(self):
        for claim, row in (("Ashby had 4,210 vacant homes in 2022.", "In the survey, Ashby had 3,900 vacant homes."),
                           ("Rental vacancy in Ashby fell to 2.1%.", "Ashby, rental vacancy rate: 3.4%")):
            self.assertIsNone(looked_up(claim, row), claim)             # another wording is for a reader
        for claim, row in (("Ashby had 4,210 vacant homes in 2022.", "Ashby had 3,900 vacant homes in 2022."),
                           ("The average rent in Ashby is $1,250 a month.", "The average rent in Ashby is $1,500 a month.")):
            self.assertEqual(looked_up(claim, row), "doesnt_match", claim)

    def test_the_same_figure_for_something_else_is_no_match(self):
        for claim, row in (("Ashby had 3,900 vacant homes in 2022.", "Vacant homes in Ashby, 2018: 3,900"),
                           ("In Ashby 61% of parents support the plan.", "In Ashby 61% of parents oppose the plan."),
                           ("Rents in Ashby rose 12%.", "Rents in Ashby fell 12%."),
                           ("In Ashby 61% of parents back the plan.", "In Ashby 61% of parents do not back the plan."),
                           ("Rents in Ashby are $1,250 a month.", "Rents in Ashby are $1,250 a year.")):
            self.assertIsNone(looked_up(claim, row), claim)

    def test_a_figure_for_two_names_or_a_total_is_not_on_the_wrong_row(self):
        self.assertEqual("", noted("Ashby and Marlowe together have 6,000 homes.", "Town Homes\nAshby 3,600\nMarlowe 2,400\nTotal 6,000"))
        self.assertEqual("", noted("Ashby has 1,200 more homes than Marlowe.", "Ashby homes 3,600\nMarlowe homes 2,400\nOkafor homes 1,200"))
        self.assertEqual("", noted("Homes in Ashby and nearby come to 6,000.", "Town Homes\nAshby 3,600\nMarlowe 2,400\nTotal 6,000"))

    def test_only_the_figures_the_claim_states_are_looked_up(self):
        for claim in ("As Figure 12 shows, Ashby has 412 kitchens.", "Ashby has 412 K-12 kitchens.", "Ashby has 412 kitchens (Marlowe, 2023, p. 45)."):
            said = claim.replace(" (Marlowe, 2023, p. 45)", "")
            self.assertEqual(looked_up(claim, f"Ashby has 318 ovens. {said} Carver has 240 halls."), "matches", claim)
            self.assertIsNone(looked_up(claim, "Kitchens by town\nAshby | 412"), claim)                 # which kitchens, and when?


class Bounds(unittest.TestCase):
    def test_a_bound_that_holds_is_no_error(self):
        for said in ("more than 300", "at least 300", "over 300", "no fewer than 300", "upwards of 300", "as few as 300"):
            self.assertIsNone(looked_up(f"Ashby has {said} vacant homes.", "Ashby vacant homes: 450"), said)
        for said in ("fewer than 300", "under 300", "at most 300", "no more than 300", "up to 300", "as many as 300"):
            self.assertIsNone(looked_up(f"Ashby has {said} vacant homes.", "Ashby vacant homes: 180"), said)
        for said in ("between 200 and 300", "200 to 300", "200\u2013300", "from 200 to 300"):
            self.assertIsNone(looked_up(f"Ashby has {said} vacant homes.", "Ashby vacant homes: 250"), said)

    def test_a_bound_written_after_the_figure_or_turned_around(self):
        for said in ("300 or more", "300+", "300-plus", "at least some 300"):
            self.assertIsNone(looked_up(f"Ashby has {said} vacant homes.", "Ashby vacant homes: 450"), said)
        for said in ("top 300", "passed 300"):
            self.assertIsNone(looked_up(f"Ashby's vacant homes {said}.", "Ashby vacant homes: 450"), said)
        self.assertIsNone(looked_up("Ashby failed to exceed 450 vacant homes.", "Ashby vacant homes: 380"))
        for said, way in (("not more than 300", -1), ("without exceeding 300", -1), ("no fewer than 300", 1), ("300 or fewer", -1)):
            self.assertEqual(find_numbers(said)[0].bound, way, said)

    def test_a_bound_that_is_broken_is_no_match(self):
        for claim, row in (("More than 500 families in Ashby asked for help.", "Ashby families who asked for help: 480"),
                           ("Ashby has over 1,000,000 books.", "Ashby books: 960,000"),
                           ("Less than 20% of homes in Ashby are vacant.", "Ashby homes, vacant: 20.8%"),
                           ("No more than 300 homes in Ashby are vacant.", "Ashby homes, vacant: 310")):
            self.assertIsNone(looked_up(claim, row), claim)                       # a near miss is left to a reader
        self.assertIsNone(looked_up("Ashby has more than 500 vacant homes.", "Ashby vacant homes: 390"))

    def test_a_change(self):
        def change(text):
            r = arithmetic(Claim("C1", "number", text, 1))
            return r and r["result"]
        self.assertIsNone(change("Rents rose more than 50% from $200 to $298."))
        self.assertIsNone(change("Rents rose more than 50% from $200 to $302."))
        self.assertEqual(change("Rents rose more than 50% from $200 to $230."), "doesnt_match")


class ShortScales(unittest.TestCase):
    def test_a_hyphen_before_the_scale(self):
        self.assertEqual(find_numbers("a $3-billion plan")[0].value, 3e9)
        self.assertEqual([n.value for n in find_numbers("sold in 12-m lengths")], [12])

    def test_an_m_or_a_k_may_be_a_scale(self):
        for claim, row in (("Ashby welcomed 7.5m visitors.", "Ashby welcomed 7.5 million visitors."),
                           ("Ashby spent 3.4m on roads.", "Ashby spent 3,400,000 on roads."),
                           ("Ashby welcomed 100k visitors.", "Ashby welcomed 100,000 visitors.")):
            self.assertIsNone(looked_up(claim, row), claim)                 # million or metres: a reader can tell
        self.assertEqual(looked_up("Ashby welcomed 7.5m visitors in 2023.", "Ashby welcomed 7.5m visitors in 2023."), "matches")
        self.assertIsNone(looked_up("Ashby welcomed 7.5m visitors.", "Ashby welcomed 7.9 visitors."))
        self.assertEqual(len(meaningful(find_numbers("Ashby welcomed 5m visitors."))), 1)


class PercentagePoints(unittest.TestCase):
    def test_a_small_one_is_a_figure(self):
        for text in ("Visits fell by 3 percentage points.", "Visits saw a 3ppt drop.", "Visits fell by 3ppts.", "Visits fell 3 pp in Ashby.", "Rates rose 5 basis points."):
            self.assertEqual(len(meaningful(find_numbers(text))), 1, text)
        self.assertEqual(meaningful(find_numbers("Page 3 points to the kitchens.")), [])

    def test_it_is_no_percentage_change(self):
        self.assertFalse(find_numbers("fell by 3 percentage points")[0].percent)
        self.assertIsNone(arithmetic(Claim("C1", "number", "The share rose by 5 percentage points from 20 to 25.", 1)))

    def test_it_is_compared_only_with_points(self):
        claim = Claim("C1", "number", "In Ashby the share of readers rose by 12 percentage points.", 1)
        self.assertIsNone(lookup(claim, Source("S1", "file", ["Town | Share of readers\nAshby | 12 schools\nMarlowe | 9 schools"])))
        said = lookup(claim, Source("S1", "file", ["Readers by town. In Ashby the share of readers rose by 12 percentage points."]))
        self.assertEqual(said["result"], "matches")


class Arithmetic(unittest.TestCase):
    def test_only_a_change_that_is_certain_is_decided(self):
        for text in ("Prices of ovens rose from $1,000 in 2015 to $1,500 in 2020, up 8% from a year earlier.", "Prices of ovens rose from $1,000 in 2015 to $1,500 in 2020, up 8% from 2019.",
                     "Loaves grew from 4,210 in 2015 to 6,120 in 2023, an increase of 9% over the last year.", "Loaves grew from 4,210 in 2015 to 6,120 in 2023, a 9% increase from 2022.",
                     "Prices of ovens rose from $1,000 in 2015 to $1,500 in 2020, a 12% increase in 2020 dollars.", "Bread prices rose 8% last year, from $1,000 in 2015 to $1,500.",
                     "The risk of a burn fell 37.5%, from 1 in 50 to 1 in 80.", "Oven power fell 20%, from 1,500 MW to 1.2 GW.", "The dose of yeast fell 20%, from 1,500 mg to 1.2 g.",
                     "Burns fell 30%, from 400 per 100,000 to 28 per 10,000.", "Rent of the kitchen rose 4%, from $500 a week to $2,253 a month.",
                     "Burns fell 25%, from 400 to 500, while reports rose.", "Prices rose 25%, from $400 to $300, while wages fell.", "Loaves rose from 400 to 320, a 20% decrease."):
            self.assertIsNone(arithmetic(Claim("C1", "number", text, 1)), text)
        for text in ("Rents in Ashby rose 8% on average, from $1,000 in 2015 to $1,500 in 2020.", "Each year between 2015 and 2020 rents in Ashby rose 8%, from $1,000 to $1,469.",
                     "Rents rose from $1,000 in 2015 to $1,500 in 2020, up 8%, or $110, from 2019.", "Loaves grew from 4,210 in 2015 to 6,120 in 2023, up 9% and 500 loaves from 2022.",
                     "At constant exchange rates, sales rose 8%, from $400 million to $412 million.", "Organic sales rose 5%, from $400 million to $480 million.",
                     "In today's money, rents rose 5%, from $1,000 to $1,200.", "Rents rose 8% over the year from $1,000 in 2015 to $1,500 in 2020.",
                     "The pass rate rose 14%, from 400 of 2,000 pupils to 500 of 2,200.", "Burns fell 40%, from 30 of 100 cooks to 27 of 150 cooks.",
                     "Waiting times fell 20%, from 1h 30m to 1h 12m.", "Class sizes fell 20%, from 300 pupils in 10 classes to 288 pupils in 12 classes.",
                     "Meals served rose 12% from 400 in 2015 thanks to 500 volunteers.", "Meals rose 12% from 4,000 in 2015 due to 5,000 new arrivals.",
                     "Meals rose 12% from 4,000, compared to 5,000 in Marlowe.", "Meals rose 12% from 4,000 in 2022 and will rise to 5,000 by 2030.",
                     "Rents rose 12% from $400 in Ashby to $500 in Marlowe.", "Rents rose 30%, from $500 a week to $600 a week.",
                     "Rents rose 8% between 2019 and 2020, from $1,000 in 2015 to $1,500 in 2020.",
                     "Rents rose 8%, from $1,000 in 2015 to $1,500 in 2020, according to the yearly index.",
                     "Same-store sales rose 5%, from $400 million to $480 million.", "Sales fell 20%, from $1.5 million to $1.2.",
                     "The age-standardised death rate fell 30%, from 400 deaths to 380 deaths.", "Support grew 8%, from 41 to 49 points.",
                     "Kitchens rose from 400 to 500, up 12%, in the north.", "Kitchens rose 12% (from 400 to 500 in the north).",
                     "Rents never rose 25%, from $400 to $500.", "Rents did not rise 25%, from $400 to $500."):
            self.assertIsNone(arithmetic(Claim("C1", "number", text, 1)), text)
        for text in ("Rent in Ashby rose 40% from $400 in 2015 to $500 in 2020 (real).", "Rent rose 80% from $400 to $500 deflated."):
            self.assertIsNone(arithmetic(Claim("C1", "number", text, 1)), text)
        for text, result in (("Rents rose 30% from $500 to $600, according to the council.", "doesnt_match"), ("Oven power rose 30%, from 1,500 MW to 1,800 MW.", "doesnt_match"), ("Rents rose 30%, from $500 to $600.", "doesnt_match"),
                             ("Loaves grew from 4,000 in 2015 to 6,000 in 2023, an increase of 60%.", "doesnt_match"),
                             ("Loaves grew 60% between 2015 and 2023, from 4,000 to 6,000.", "doesnt_match")):
            self.assertEqual(arithmetic(Claim("C1", "number", text, 1))["result"], result, text)

    def test_change_wrong(self):
        c = Claim("C1", "number", "the price of an oven increased by 60% from $2,000 in 2016 to $3,000 in 2024", 1)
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

    def test_a_change_that_fits_exactly(self):
        for text in ("Sales rose from 120 to 150, an increase of 25%.",
                     "Sales rose from 100 to 200, an increase of 100%.",
                     "Sales fell from 200 to 150, a decrease of 25%.",
                     "Revenue grew 25% from $1.2 million to $1.5 million.",
                     "Staff grew from 1,234 to 1,543, up 25%.",
                     "This increases the budget by 25% from 120 to 150.",
                     "The fee declines 25% from 200 to 150."):
            self.assertIsNone(self.change(text), text)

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

    def test_a_percentage_of_something_else_in_the_same_sentence(self):
        for text in ("Membership grew from 400 to 500 (62.5% women).", "Membership grew from 400 to 500 (80% retention).", "Membership grew from 400 to 500 (125%).",
                     "Revenue rose from $400 to $500 (a 10% increase in volume).", "Rents rose from $800 to $1,000, up 15% in Marlowe.",
                     "Meals rose from 400 to 500, a 10% increase per cook.", "Homes rose from 1 500 to 1 800, an increase of 20%.",
                     "The time fell from 1 hour and 20 minutes to 1 hour, a 25% drop.", "Counts were -4, 2 and 8, averaging 4.7."):
            self.assertIsNone(self.change(text), text)
        self.assertIsNone(self.change("Membership grew from 400 to 500, an increase of 35% in 2020."))        # of that year only?
        self.assertEqual(self.change("Membership grew from 400 to 500, an increase of 35%."), "doesnt_match")

    def test_ways_to_state_a_change(self):
        for text in ("Orders increased by 111 (22%) from 505 to 616.",
                     "Membership went from 1,234 to 3,021, a 144.8% increase.",
                     "Visits rose by roughly 9% from 8,111 to 8,841.",
                     "Sales went up from 120 to 150, 25% more than before."):
            self.assertIsNone(self.change(text), text)

    def test_change_calculation_shows_the_true_sign(self):
        r = arithmetic(Claim("C1", "number", "Sales fell from 200 to 150, a decrease of 45%.", 1))
        self.assertIn("= -25.0%", r["calculation"])

    def test_a_rounded_figure_can_turn_the_change_around(self):
        # $1 billion can be anything from $0.5 to $1.5 billion
        for text in ("Revenue fell 20% from $1.2 billion to $1 billion.", "Spending rose 12% from $2 million to $2.2 million.", "Spending rose 5% from $1 million to $1.1 million.", "Sales fell 3% from $2 billion to $1.9 billion."):
            self.assertIsNone(self.change(text), text)
        self.assertEqual(self.change("Rents rose 20% from $400 to $500."), "doesnt_match")

    def test_a_change_for_each_year_is_not_the_whole_change(self):
        for text in ("Ashby saw average annual growth of 25%, from 400 meals in 2010 to 500 meals in 2020.", "Meals rose 25% a year, from 400 in 2010 to 500 in 2020.", "Adjusted for inflation, rents rose 25%, from $400 to $500."):
            self.assertIsNone(self.change(text), text)

    def test_a_change_that_fits_is_no_result(self):
        self.assertIsNone(self.change("the price of an oven increased by 50% from $2,000 in 2016 to $3,000 in 2024"))      # the sources can still say otherwise

    def test_ranks_not_amounts(self):
        c = Claim("C1", "number", "Bellmont showed a gain of 4.8%, moving up the list from 25th to 18th.", 1)
        self.assertIsNone(arithmetic(c))


class Lookup(unittest.TestCase):
    table = Source("S1", "web", ["School lunch rate per 1,000 pupils\nCounty    2019-2023\nBellmont  21.4\nAda       12.6\nState     15.1\n"])

    def test_wrong_row(self):
        c = Claim("C1", "number", "The school lunch rate in Ada County is 21.4 per 1,000 pupils", 1)
        self.assertIsNone(lookup(c, self.table))
        self.assertIn("is on another row", noticed(c, self.table))

    def test_wrong_row_in_a_comparison_with_a_name_outside_the_table(self):
        c = Claim("C1", "number", "The school lunch rate for Ada County is far above Dunmore's, 47.6 lunches in Ada County", 1)
        rows = "School lunch rate\nCounty     Lunches    Rate\nBellmont   910        47.6\nAda        180        58.2\nCarver     100        51.9\n"
        self.assertIsNone(lookup(c, Source("S1", "web", [rows])))            # it speaks of a town the table doesn't have: for a reader

    def test_match(self):
        c = Claim("C1", "number", "The school lunch rate in Ada County is 12.6 per 1,000 pupils", 1)
        self.assertIsNone(lookup(c, self.table))                              # a row of a table confirms nothing by rule
        self.assertEqual(lookup(c, Source("S1", "web", ["The school lunch rate in Ada County is 12.6 per 1,000 pupils."]))["result"], "matches")


class Extract(unittest.TestCase):
    def test_prose_not_tables(self):
        page = ("Home values in the county rose 12% over the last five years, according to Zillow (Smith, 2024).\n"
                "County        2019      2024\nAda           100       112\n")
        doc = Source("D", "document", [page])
        kinds = [c.kind for c in extract(doc)]
        self.assertEqual(kinds, ["number"])
        self.assertIn("Smith, 2024", extract(doc)[0].cited)



class FiguresThatDontBelongTogether(unittest.TestCase):
    """A rule may only compare figures that the sentence itself puts together. All of these are right as written."""
    def check(self, text):
        r = arithmetic(Claim("C1", "number", text, 1))
        return r and r["result"]

    def left_alone(self, *texts):
        for text in texts:
            self.assertIsNone(self.check(text), text)

    def test_figures_before_an_average_that_are_no_list(self):
        self.left_alone("In 2023-24, dinners in the towns cost from $3.10 to $5.85, or an average of $4.20.",
                        "Together, the 12 kitchens paid $3.9 million for 54.6 cooks, averaging $71,429 per cook.",
                        "Just 9 of the 21 towns were counted in 2021. 12 Ashby had an average of 540 visits a month.",
                        "Opening hours ........ 21 Changes since 2019 ........ 24 Meals ........ 28 Visits average of 12")

    def test_the_average_of_something_else(self):
        self.left_alone("Use was highest in Ashby (6,120 kWh), Carver (5,480 kWh) and Dunmore (5,035 kWh), each over three "
                        "times the county average of 1,190 kWh.",
                        "The towns used 6,120, 5,480 and 5,035 kWh, four times the county average of more than 1,190 kWh.")

    def test_an_average_is_never_decided(self):
        self.left_alone("Rents were $900, $1,000 and $1,100, averaging $1,000.", "Ashby served 410, 520 and 600 meals while Marlowe averaged 510.")

    def test_an_average_can_be_weighted_so_it_is_never_called_wrong(self):
        self.left_alone("Rents in the three towns were $900, $1,000 and $1,100, an average of $1,060.")

    def test_the_percentage_of_another_clause(self):
        self.left_alone("Deliveries to Ashby rose 85% to 412 tonnes, and deliveries to Carver grew more than ninefold, "
                        "from 30 tonnes to 285 tonnes.",
                        "Deliveries rose 20%, and visits grew from 100 to 150.",
                        "Visits grew from 100 to 150, while deliveries rose 20%.",
                        "Visits grew from 100 to 150 people. Deliveries rose 20%.",
                        "Visits grew from 100 to 150 thanks to a 20% increase in staff.")

    def test_a_percentage_of_or_against_something_else(self):
        self.left_alone("Membership grew from 400 to 500, 10% more than expected.", "Enrollment rose from 200 to 300 students, 20% more than in Ashby.",
                        "Membership grew from 400 to 500 (10% higher than planned).", "Enrollment rose from 600 to 800 students (25% of capacity).",
                        "The time rose from 1 hour to 90 minutes, an increase of 50%.", "The rate fell from 1 in 4 to 1 in 5, a 20% decrease.",
                        "The rate fell from 1 out of every 4 to 1 out of every 5, a 20% decrease.")

    def test_from_and_to_that_are_no_amounts(self):
        self.left_alone("Prices rose 3% from January 1 to December 31.", "Prices rose 3% from 1 January to 31 December.",
                        "Visits rose 10% from 5 a.m. to 9 a.m.", "Revenue rose 3% from 1Q24 to 2Q24.",
                        "Enrollment rose 3% among children from 5 to 12.", "Visits rose 4% from week 3 to week 8.",
                        "Rents for homes from 500 to 1,000 square feet rose 10%.")

    def test_a_span_of_years_is_no_amount(self):
        self.left_alone("Costs rose 6 per cent from 2016-17 to 2021-22.", "Spending grew by 40% from 2015\u201316 to 2020\u201321.",
                        "Visits increased 8% from 2017/18 to 2021/22.", "Visits increased 8% from 2022/3 to 2023/4.",
                        "Visits increased 8% from FY19-20 to FY23-24.")
        self.assertEqual([n.raw for n in meaningful(find_numbers("In 2023-24 and 2024\u201325, the towns opened 24 kitchens."))], ["24"])
        self.assertEqual([n.raw for n in find_numbers("between 2015-16% and 2020-$25")], ["2015", "16%", "2020", "$25"])

    def test_a_figure_with_a_fraction_is_left_alone(self):
        self.left_alone("Spending has increased by 60% from \u00a321\u20442 billion in 2016 to \u00a34 billion in 2025.",
                        "Spending grew 40% from \u00a37\u00bd million to \u00a39 million.")

    def test_a_percentage_worked_out_another_way_is_not_called_wrong(self):
        self.left_alone("Sales grew from 100 in 2015 to 150 in 2020, an 8% increase per year.",
                        "Sales grew 8% a year, from 100 in 2015 to 150 in 2020.",
                        "Sales grew from 100 in 2015 to 150 in 2020, an annual increase of 8%.",
                        "After inflation, spending grew 12% from $100 million to $150 million.")

    def test_the_unit_said_once_goes_for_both(self):
        self.assertIsNone(self.check("Revenue grew 25% from $1.2 to $1.5 million."))
        self.assertIsNone(self.check("Visits rose from 900,000 to 1.2 million, an increase of 33%."))
        self.assertEqual(self.check("Revenue grew 75% from $1.2 to $1.5 million."), "doesnt_match")

    def test_said_together_with_a_time_between(self):
        for text in ("Visits grew 25% between 2015 and 2020, from 120 to 150.",
                     "Rents rose by 25% on average over that period, from $1,200 per month in 2010 to $1,500 per month in 2022.",
                     "Visits grew by 25% since 2020 from 1,200 to 1,500 persons.", "Visits rose by 25% (from 1,200 to 1,500).",
                     "Visits are projected to grow from 1,200 in 2024 to 1,500 in 2030, representing a 25% increase."):
            self.assertIsNone(self.check(text), text)
            self.assertEqual(self.check(text.replace("25%", "65%")), None if "since" in text or "average" in text else "doesnt_match", text)


class ChangeOverASeries(unittest.TestCase):
    def check(self, text):
        return arithmetic(Claim("C1", "number", text, 1))

    def test_the_change_can_be_to_a_later_figure(self):
        for end in ("representing an 81% increase from 2019 to 2025.", "a 56% increase by 2022."):
            self.assertIsNone(self.check(f"Meals served grew from 5.2 million in 2019 to 8.1 million in 2022 and 9.4 million in 2025, {end}"), end)

    def test_when_no_figure_of_the_series_gives_it_a_rule_cannot_tell_which_is_meant(self):
        self.assertIsNone(self.check("Meals served grew from 5.2 million in 2019 to 8.1 million in 2022 and 9.4 million in 2025, "
                                     "representing a 95% increase from 2019 to 2025."))

    def test_a_figure_of_another_kind_is_not_part_of_the_series(self):
        self.assertIsNone(self.check("Grants rose 25% from $240,000 in 2015 to $300,000 for 45 kitchens."))


class WhatIsNoClaim(unittest.TestCase):
    """Lines with a figure in them that state nothing: they were listed as claims that couldn't be checked."""
    def claims(self, *pages):
        return [(c.kind, c.text) for c in extract(Source("D", "document", list(pages)))]

    def none(self, *texts):
        for text in texts:
            self.assertEqual(self.claims(text + "\n"), [], text)

    def stays(self, *texts):
        for text in texts:
            self.assertEqual([t for _, t in self.claims(text + "\n")], [text])

    def test_a_table_of_contents(self):
        self.none("Opening hours of the town kitchens ........................ 12 Meals served in the county ............ 18",
                  "Opening hours of the kitchens in every town . . . . . . . . . . . . 12")

    def test_a_place_in_the_document(self):
        self.none("The method is described in Section 3.4.1.", "The kitchens close early (see Sections 2.1 and 3.4).",
                  "Figure 12 shows the towns with a kitchen.", "More on the kitchens is available on pages 61-64.",
                  "Tables 11, 12 and 14 show the towns with a kitchen.", "Figure VI-23 shows the towns with a kitchen.",
                  "Exhibit 53: Towns by Kitchen")

    def test_a_figure_beside_such_a_place_is_one(self):
        self.stays("Figure 12 shows that 412 kitchens opened.", "In Table 12, 45 kitchens are listed by town.",
                   "Tables 11 and 12 list 45 kitchens by town.", "Section 3.4 covers 12 of the towns.")

    def test_a_place_in_another_work_is_one(self):
        self.stays("Section 12 of the Kitchens Act allows early closing.", "Section 1204 allows early closing in every town.",
                   "Executive Order 14321 allows early closing in every town.",
                   "Marlowe, Kitchens of the County, Ashby Institute, 2021, Table 12.", "Ashby Institute, Kitchens and Cooks of the County, AI-25-104321, 2021.")

    def test_a_number_in_a_name(self):
        self.none("Pupils of every K-12 school in town eat there.", "The Covid-19 pandemic closed the kitchens of the town.",
                  "The kitchens beside the I-35 were closed for good.")
        self.stays("The Covid-19 pandemic closed 45 kitchens in town.", "One-in-10 pupils in town eats there every day.")

    def test_an_age_in_a_name_is_a_figure(self):
        self.stays("Many cooks stay until their mid-80s.", "The kitchens serve under-18s before noon.", "The over-65s of the town eat there at noon.")

    def test_a_figure_in_words(self):
        self.stays("One in four pupils eats there every day.", "Approximately 1 in 7 kitchens has more than one cook.", "Three out of five kitchens close early.",
                   "Two-thirds of the kitchens close early.", "A third of cooks said they wanted more help.", "Nearly three quarters of the kitchens close early.",
                   "More than half of the kitchens close early.", "Visits to the kitchens more than doubled.", "The number of kitchens has halved since 2020.",
                   "The kitchens are twice as busy as before.", "A cook there serves three times as many pupils.", "The county saw a fourfold increase in visits.")

    def test_words_that_only_look_like_one(self):
        self.none("The kitchens open in the first half of the year.", "The county doubled down on its kitchens.", "The kitchens serve doubled-up families.",
                  "The kitchens open three times a week.", "The plan covers the first three quarters of the year.", "One of the towns has no kitchen.",
                  "The kitchens open at half past six.", "Step 1 in the plan is a new kitchen.")

    def test_a_page_of_a_cited_work_is_no_figure(self):
        for cited in ("(Marlowe, 2023, p. 45)", "(Ashby Institute 2023, para. 55)", "(Marlowe 2023, pp. 14\u201316; Okafor 2021, s. 36)"):
            doc = Source("D", "document", [f"The kitchens of the town are open to every pupil {cited}.\n"])
            self.assertEqual([(c.kind, c.numbers) for c in extract(doc)], [("citation", [])], cited)
        doc = Source("D", "document", ["The kitchens served 412 meals a day (Marlowe, 2023, p. 45).\n"])
        self.assertEqual([n.raw for n in extract(doc)[0].numbers], ["412"])

    def test_letters_that_could_not_be_read(self):
        self.none("(cid:61)(cid:57)(cid:22)(cid:64)(cid:72)(cid:22)(cid:58) (cid:31)(cid:49) (cid:12)(cid:22) (cid:31) (cid:53)(cid:35).",
                  "(cid:190) The kitchens of the town are open to every pupil.")
        self.stays("(cid:190) The kitchens of the town served 412 meals a day.")          # a bullet

    def test_a_few_unreadable_letters_in_a_sentence(self):
        self.stays("The ministry (cid:61)(cid:57)(cid:22)(cid:64) paid for 412 kitchens in the county of Ashby.")

    def test_a_question_of_a_survey(self):
        self.assertEqual(self.claims("17.Are you a cook in the county of Ashby or in one of its towns?\n"), [])

    def test_a_quote_needs_three_words(self):
        self.none("The kitchens file it under \u201cSoup & breads\u201d on the list.")

    def test_a_heading_of_the_report_in_quotes(self):
        page = "Why do the kitchens close early?\n\nMost of the kitchens have one cook, who goes home when the last pupil has left.\n"
        see = "For the reasons, see \u201cWhy do the kitchens close early?\u201d further on.\n"
        self.assertEqual(self.claims(see, page), [])
        asks = "Marlowe\u2019s study asks \u201cWhy do the kitchens close early?\u201d and gives no answer (Marlowe, 2023).\n"
        self.assertEqual([k for k, _ in self.claims(asks, page)], ["quote", "citation"])
        alone = "\u201cMost of the kitchens have one cook and no help.\u201d\n"
        self.assertEqual(self.claims("What cooks say\n\n" + alone), [("quote", alone.strip())])      # a quote on its own

    def test_an_entry_of_a_reference_list(self):
        self.none("Marlowe, J. R. (2020, December 16). Kitchens of the county and their cooks. Ashby Institute.")


class ParagraphsOfAText(unittest.TestCase):
    """A document without text boxes (plain text, Markdown, a web page): a paragraph or bullet without a full stop ends there."""

    def claims(self, text):
        return [c.text for c in extract(Source("D", "document", [text]))]

    def test_paragraphs_without_a_full_stop(self):
        parts = ["The towns of the county served 412 meals a day in the spring of last year",
                 "Cooks of the kitchens earn $22 an hour in every town of the county"]
        self.assertEqual(self.claims("\n\n".join(parts) + "\n"), parts)

    def test_bullets_without_a_full_stop(self):
        for mark in "-*•":
            text = f"The year in numbers:\n\n{mark} Visits to the kitchens grew 40% in 2025\n{mark} Costs of the kitchens fell 12% in the same year\n"
            self.assertEqual([re.sub(r"^\W+", "", t) for t in self.claims(text)],
                             ["Visits to the kitchens grew 40% in 2025", "Costs of the kitchens fell 12% in the same year"], mark)

    def test_bullets_of_one_text_box(self):
        first, second = "Visits to the kitchens grew 40% in 2025", "Costs of the kitchens fell 12% in the same year"
        def claims(*boxes):
            d = Source("D", "document", ["\n".join(boxes)])
            d.blocks = [list(boxes)]
            return [c.text for c in extract(d)]
        for sign in ("●", "\uf0b7", "▪", "(cid:120)", "o", "-", "–", "➢"):
            self.assertEqual(claims(f"{sign} {first}\n{sign} {second}"), [first, second], sign)
        for text in ("The towns of the county served 412 meals a day\n– Ashby had most of them – in the spring of last year.",
                     "The mayor of the town spoke with the Ashby council and\no Governo about the 412 kitchens of the county."):
            self.assertEqual(claims(text), [re.sub(r"\s+", " ", text)])

    def test_a_sentence_that_goes_on_after_an_empty_line(self):
        for text in ("Every kitchen in the county of Ashby and its towns served\n\nmore than 412 meals a day in the spring of last year.\n",
                     "The meals of last spring were cooked and served by all of the\n\nAshby kitchens, which had 412 cooks in the spring of last year.\n"):
            self.assertEqual(self.claims(text), [re.sub(r"\s+", " ", text).strip()])


class SentencesStayWhole(unittest.TestCase):
    def claims(self, text):
        return [(c.text, c.cited) for c in extract(Source("D", "document", [text + "\n"]))]

    def test_an_author_keeps_the_year(self):
        for cited in ("Marlowe et al. (2023)", "Marlowe, J. (2023)"):
            text = f"{cited} found that 45% of the kitchens open before seven."
            self.assertEqual([t for t, _ in self.claims(text)], [text])
        self.assertEqual(self.claims("Marlowe et al. (2023) found that 45% of the kitchens open before seven.")[0][1], "Marlowe et al. (2023)")

    def test_an_abbreviation_does_not_end_a_sentence(self):
        for text in ("A count by the U.S. Department of Meals has 45% of the kitchens open before seven.",
                     "Dr. Okafor counted 412 meals a day.", "The count by J. R. Marlowe found 412 meals a day.",
                     "The grant rests on Pub. L. No. 118-412, which pays for 45 kitchens.",
                     "The kitchens in St. Ashby served 412 meals a day.", "Ashby Foods Inc. (Carver) served 412 meals a day."):
            self.assertEqual([t for t, _ in self.claims(text)], [text])

    def test_the_number_of_a_note_ends_a_sentence(self):
        first, second = "In 2024, the towns served 412 meals a day", "Cooks earn $22 an hour there."
        for end in (".", ".12", "!3", ".12,13", ".”14", "”.15", ". [12]", ".[12]", ".[12, 14]"):
            got = [t for t, _ in self.claims(f"{first}{end} {second}")]
            self.assertEqual((len(got), got[0][:len(first)], got[-1]), (2, first, second), end)
            self.assertNotRegex(got[0], r"\d$", end)
        self.assertEqual([t for t, _ in self.claims("The towns had 412 cooks in 2024.56 Pay rose by 12% in 2025.57")],
                         ["The towns had 412 cooks in 2024.", "Pay rose by 12% in 2025."])
        self.assertEqual(split_sentences("The halls work under Rule C-31-47.58 By the end of March 2031, they had 412 tables."),
                         ["The halls work under Rule C-31-47.", "By the end of March 2031, they had 412 tables."])
        for text in ("The price rose from 3.4 Ashby dollars to 412.", "The kitchen at No.5 Kitchen Street served 412 meals.",
                     "Kitchens that use version 2.12 Plus served 412 meals."):
            self.assertEqual([t for t, _ in self.claims(text)], [text])

    def test_a_quotation_of_two_sentences_is_one_quote(self):
        for a, b in ("“”", '""'):
            quote = f"{a}Most kitchens close early. The last pupils get no lunch.{b}"
            self.assertEqual([t for t, _ in self.claims(f"Marlowe told the council: {quote} Cooks earn $22 an hour there.")],
                             [quote, "Cooks earn $22 an hour there."])

    def test_the_words_between_two_quotations_are_no_quote(self):
        self.assertEqual(self.claims('Ashby has an "early" kitchen, which the rules of the county describe as "late" since May.'), [])
        self.assertEqual([t for t, _ in self.claims('An "early" kitchen is described by the county as "a kitchen that opens by seven" there.')],
                         ['"a kitchen that opens by seven"'])

    def test_a_quotation_mark_can_end_a_sentence(self):
        self.assertEqual([t for t, _ in self.claims("The towns call this a “kitchen shortage.” Cooks earn $22 an hour there.")],
                         ["Cooks earn $22 an hour there."])
        asked = "“How many kitchens are open today?” Marlowe asked the 412 cooks."
        self.assertIn(asked, [t for t, _ in self.claims(asked)])

    def test_a_citation_after_the_full_stop_stays_with_its_sentence(self):
        text = "Most kitchens serve 412 meals a day. (Marlowe 2023, p. 5) Cooks earn $22 an hour there."
        self.assertEqual(self.claims(text), [("Most kitchens serve 412 meals a day. (Marlowe 2023, p. 5)", "(Marlowe 2023, p. 5)"),
                                             ("Cooks earn $22 an hour there.", "")])

    def test_a_table_heading_is_no_short_form(self):
        self.assertEqual(split_sentences("Kitchens by size, share and No. Owner kitchens served 412 meals a day."),
                         ["Kitchens by size, share and No.", "Owner kitchens served 412 meals a day."])

    def test_a_sentence_can_end_with_one(self):
        for text in ("Visits fell in the U.S. The towns served 412 meals a day.", "The kitchens moved to Main St. In 2021 they served 412 meals.",
                     "Most pupils chose plan B. Visits rose by 12% a year."):
            self.assertEqual([t for t, _ in self.claims(text)], [re.split(r"(?<=St\.|.S\.|.B\.) ", text)[1]])


class NotesUnderThePage(unittest.TestCase):
    """A footnote that only names a publication is no claim, like an entry of a reference list. One that says something is."""

    def claims(self, *pages):
        return [(c.kind, c.text) for c in extract(Source("D", "document", list(pages)))]

    def test_one_that_only_names_a_publication(self):
        for text in ("J. R. Marlowe, “How Many Kitchens Are Open?,” Ashby Institute, May 12, 2024, https://example.org/open.pdf.",
                     "See Ashby Institute, “Kitchens of the County and Their Cooks,” March 3, 2021, p. 114.",
                     "Carver Foods, Annual Report on the Kitchens, 19 June 2024, p. 33, https://example.org/carver-report.",
                     "“Kitchens Close in Three Towns,” Ashby News, June 13, 2024; Lena Okafor, “Two More Close,” Ashby News, August 19, 2024.",
                     "Marlowe J, ‘Kitchens of the county’, blog, Ashby Institute, 15 August 2023, www.example.org/kitchens (accessed 22 February 2024).",
                     "Source: Ashby Institute staffing files (AI 602)."):
            self.assertEqual(self.claims(text + "\n"), [], text)

    def test_one_that_says_something(self):
        for text in ("Marlowe counted 412 kitchens in “Kitchens of the County and Their Cooks,” Ashby Institute, March 3, 2021.",
                     "Ashby Institute, “Kitchens of the County and Their Cooks,” March 3, 2021 (45% of the kitchens open before seven).",
                     "They call this “soup day at the school,” for the 412 pupils of 2024.",
                     "Kitchens in the county of Ashby by size: 412 small ones, 45 large ones (https://example.org/open.pdf).",
                     "Source: a survey of 412 cooks who were asked by telephone in 2024."):
            self.assertIn(text, [t for _, t in self.claims(text + "\n")])
        said = "Okafor wrote that “most kitchens close before the last pupil has eaten,” Ashby News, June 13, 2024."
        self.assertEqual(self.claims(said + "\n")[0], ("quote", "“most kitchens close before the last pupil has eaten,”"))

    def test_a_statement_with_a_source_beside_it_is_a_claim(self):
        for text in ("Ashby published 412 recipes in 2024 (https://example.org/recipes).",
                     "Ashby Town Council serves 412 meals (https://example.org/meals).",
                     "Ashby Town Council runs 412 kitchens, https://example.org/kitchens.",
                     "Source: Marlowe Town Council, Okafor Surveys Most guests of the halls came by bus from 96 villages in 2031."):
            self.assertEqual([t for _, t in self.claims(text + "\n")], [text])
        for text in ("12 The Ashby Institute defines a kitchen as “any place that cooks meals for pupils, but no café or canteen.”",
                     "Better Halls 2040 describes a good table as “a quiet corner of the hall to give each guest the best possible rest.”",
                     "“Late tables are the ones that nobody in the hall has booked by noon.” https://example.org/late-tables",
                     "According to Okafor, “Most kitchens close before the last pupil has eaten,” Ashby News, June 13, 2024."):
            self.assertEqual([k for k, _ in self.claims(text + "\n")][:1], ["quote"], text)

    def test_notes_without_a_link(self):
        for text in ("31 Okafor T, Tilbury M, Carver A and others, Soup Survey 2031, Society of Cooks, 24 August 2031,",
                     "63TKB, Ovens and Tables: Notes for the Halls, TKB-31-208415 (Washington, D.C.: May 6, 2031). 64TKB, Bread for "
                     "412 Halls, TKB-30-9 (Washington, D.C.: Jan. 14, 2030).",
                     "Okafor, “We Counted the Kitchens. Here Is What We Found,” Ashby News, May 20, 2025.",
                     "Source: Calculations by the author based on Ashby 340 files."):
            self.assertEqual(self.claims(text + "\n"), [], text)

    def test_its_own_number_is_no_figure(self):
        for text in ("34 National Coalition of Town Kitchens.", "26 These towns may close their kitchens early.",
                     "17 In this report, a kitchen is a place that cooks for pupils."):
            self.assertEqual(self.claims(text + "\n"), [], text)
        # the page's own text holds the marks of notes 22 and 23, so the lines that start with them are these notes
        page = ("The county asked the cooks of every town about their work.22 Most of them answered.23\n\n"
                "22 TASTE brings cooks together with teachers.\n\n23 Marlowe did not.\n")
        self.assertEqual(self.claims(page), [])
        self.assertEqual(self.claims(page.replace("teachers", "412 teachers")), [("number", "TASTE brings cooks together with 412 teachers.")])

    def test_a_count_that_starts_a_sentence_is_one(self):
        for text in ("25 Ashby kitchens reported a shortage of cooks.", "45 kitchens in the county closed early last year."):
            self.assertEqual([t for _, t in self.claims(text + "\n")], [text])

    def test_several_in_one_text_box(self):
        says = "These towns have 412 kitchens."
        for box in ("8 Ashby Institute, “Kitchens of the County,” press release, August 2, 2031, https://example.org/press-releases/ 2031/kitchens. "
                    "9 Lena Okafor, “Bread Before Soup,” Carver Center, October 12, 2031, https://example.org/soup. 10 ",
                    "52 Okafor L, ‘Halls get new tables’, Ashby News, 14 April 2031, www. example.org/news/halls-get-new-tables 53 Ashby "
                    "Council, Halls of the towns: guests and prices, 21 May 2031, example.org/prices, accessed 3 June 2031. 54 ",
                    "15 Prices of soup come from the Ashby Office. To see them all, visit https://data.example.org/soup/list.html. "
                    "16 https://www.example.org/prices/soup/2031. 17 ",
                    "41 Marlowe, “Fixing the Kitchens,” Ashby News, April 30, 2031. 42 Marlowe, “Fixing the Kitchens.” 43 Ibid. 44 "):
            self.assertEqual([t for _, t in self.claims(box + says + "\n")], [says], box)

    def test_two_counts_in_one_text_box_are_no_notes(self):
        text = "In 2024, 12 Ashby kitchens and 13 Carver kitchens closed early."
        self.assertEqual([t for _, t in self.claims(text + "\n")], [text])

    def test_a_link_broken_by_a_space(self):
        self.assertEqual(self.claims("10 Ashby Council, ‘Opening hours of the halls in winter’, Notice, 18 March 2031, www.example.org/ council/"
                                     "notices/the-winter-hours-of-the-town-halls/winter-hours-of-halls\n"), [])
        for text in ("Ashby Council, Halls and Tables: A Handbook, June 2031, https://example.org/2031/06/14/ A4%20Halls%20Tables.pdf.",
                     "Ashby Standards, “Words for Halls,” https://www.example.org/read/en/ #hall:78:ed-2:text=4.5.16-,comfort,-of%20the.",
                     "Table Lab, “Bread Map,” updated March 16, 2031, https://example.org/maps/bread-map.",
                     "118 Okafor O and Carver R, Where to put the second oven, Society of Cooks, 2031, www.example.org/where-to-put-ovens"):
            self.assertEqual(self.claims(text + "\n"), [], text)
        self.assertEqual(self.claims("70 Marlowe K, ‘Words for the cooks: 16 May 2031’, speech at Carver, GOV. UK, 16 May 2031, "
                                     "www.example.org/speeches/words-for-the-cooks\n"), [])

    def test_it_is_not_joined_to_the_sentence_above_it(self):
        from causiva_check.extract import box_stream
        above = "By the end of May 2031, the halls had nearly 1,830 tables set and"
        self.assertNotIn("set and 8412", box_stream([above, "8412, June 25, 2031, https://example.org/documents/2031/06/25/kitchens."]))
        self.assertNotIn("set and 8412", box_stream([above, "8412, June 25, 2031, https://example.org/documents/2031/06/25/kitchens. "
                                                             "51 Rule 12 of May 3, 2020, “Kitchens of the Towns,” was replaced."]))
        self.assertIn("set and 412 stored", box_stream([above, "412 stored tables in the cellars."]))
        above = "Even so, late dinners can be bad for the halls of a town, such as those with cold soup,"
        self.assertNotIn("soup, 4 Ashby", box_stream([above, "4 Ashby Institute, “Kitchens of the County,” May 3, 2024, https://example.org/a. "
                                                              "5 These towns have 412 kitchens."]))
        self.assertIn("soup, 12 Ashby", box_stream([above, "12 Ashby kitchens without a cook, and 45 towns without a kitchen."]))


class WhatIsACitation(unittest.TestCase):
    def cited(self, text):
        return [(c.kind, c.cited) for c in extract(Source("D", "document", [text + "\n"]))]

    def test_a_date_in_brackets_is_not_a_citation(self):
        for date in ("March 2023", "Sept. 2023", "Spring 2023", "May, 2023", "Early 2023", "Fiscal 2023"):
            self.assertEqual(self.cited(f"The kitchens of Brook Hill opened to every pupil in town ({date})."), [], date)
        self.assertIn(("quote", ""), self.cited("Marlowe called it \u201ca quiet change in the way children eat\u201d in the newsletter, vol. 52 (March 2023)."))

    def test_an_author_and_a_year_is(self):
        for cited in ("(Marlowe, 2023)", "(May & Okafor, 2023)", "(March et al., 2023)"):
            self.assertEqual(self.cited(f"The kitchens of Brook Hill opened to every pupil in town {cited}."), [("citation", cited)], cited)

    def test_an_organisation_and_a_year_is(self):
        for cited in ("(Ashby Institute 2023)", "(Office for Town Kitchens 2023)", "(Institute of Kitchens, 2023, p. 12)", "(AKB 2021, 2023a)",
                      "(U.S. Kitchen Board, 2023)", "(Ashby Institute, n.d.)", "(eKitchen Commissioner 2023)", "[Okafor 2023]"):
            self.assertEqual(self.cited(f"The kitchens of Brook Hill opened to every pupil in town {cited}."), [("citation", cited)], cited)

    def test_several_authors_and_several_works_are_one_citation(self):
        for cited in ("(Marlowe, Okafor, & Carver, 2023)", "(see also Marlowe et al., 2023)", "(e.g. Marlowe 2023; Ashby Institute 2021)", "(van der Hill, 2023)",
                      "(Nu\u00f1ez & \u0160koda 2023)", "(for a review, see Marlowe 2023)",
                      "(Marlowe et al., 1982; Okafor, 1998; Carver & Hill, 2017; Brook, 2009; Marlowe & Okafor, 2021; Ashby, 1998; Hill & Brook, 1993)"):
            self.assertEqual(self.cited(f"The kitchens of Brook Hill opened to every pupil in town {cited}."), [("citation", cited)], cited)

    def test_a_work_named_in_the_sentence_is(self):
        for cited in ("Marlowe et al.\u2019s (2023)", "Marlowe et al., 2023", "Ashby Institute (2023)", "Marlowe and Okafor (2023, p. 4)",
                      "Institute for Town Kitchens (2023)", "Kitchens.example (2023)"):
            for start in ("", "However, ", "As "):
                self.assertEqual(self.cited(f"{start}{cited} found the same in the kitchens of other towns."), [("citation", cited)], start + cited)

    def test_a_title_with_a_year_states_nothing(self):
        for text in ("Meals Served by Age Group or Equivalent (2010)", "Ashby Community Profile (2024)", "Data Source: Ashby Community Profile (2024).",
                     "Share of Kitchens by Income (2024)", "Ashby Kitchens and Town Life: Evidence from School Meals (2024)",
                     "Tilbury, Ann, Ashby Halls: Where They Stand, Notes on Filling Them Every Evening (Carver Press, 2019)",
                     "Okafor, T. (2019) Evening Prices of Dinners Offered by Halls in Carver.",
                     "Marlowe et al., 2031 Carver Hall Bread Price Survey (Carver survey), p. 7."):
            doc = Source("D", "document", [text + "\n"]); doc.blocks = [[text]]
            self.assertEqual([c.text for c in extract(doc)], [], text)

    def test_a_short_sentence_with_a_work_states_something(self):
        for text in ("The plan takes the price suggested by Okafor (2011).", "The town updated its list in 2022 (Marlowe, 2022).",
                     "In August 2031, the Carver Society printed the 2031 Carver Hall Bread Price Survey (Marlowe et al., 2031).",
                     "Near Carver, Ashby Breads has ovens serving Okafor, Dunmore, and Marlowe (TKB 2031).",
                     "the current duty to hand in the menu on paper (Marlowe 2025b)"):
            doc = Source("D", "document", [text + "\n"]); doc.blocks = [[text]]
            self.assertEqual([(c.kind, c.text) for c in extract(doc)], [("citation", text)], text)

    def test_a_date_a_period_or_a_court_is_not(self):
        for other in ("(Position Paper, January 2023)", "(FY 2023)", "(Q3 2023)", "(Released April 17, 2019)", "(Ashby, 12 March 2023)", "(Wyo. 1995)",
                      "(Ashby Ct. App. 2010)", "(412 meals in 2023)", "(2019 to 2023)"):
            self.assertEqual([k for k, c in self.cited(f"The kitchens of Brook Hill opened to every pupil in town {other}.") if c], [], other)


class TheSameReport(unittest.TestCase):
    """"The same report stressed …" names no source of its own: it speaks of the work cited just before it."""
    CITED = ("A 2023 brief from the Ashby Institute found that free lunches help pupils settle in (Marlowe, 2023). Teachers saw "
             "calmer mornings and fewer late arrivals.\n\n")

    def claims(self, *pages):
        return [(c.kind, c.text[:24], c.cited) for c in extract(Source("D", "document", list(pages)))]

    def test_it_takes_the_citation_of_the_work_before_it(self):
        said = "The same report stressed that a lunch at school eases the evening for parents.\n"
        self.assertEqual(self.claims(self.CITED + said)[-1], ("citation", "The same report stressed", "(Marlowe, 2023)"))
        self.assertEqual(self.claims(self.CITED + "b. " + said)[-1][::2], ("citation", "(Marlowe, 2023)"))
        self.assertEqual(self.claims(self.CITED, said)[-1][::2], ("citation", "(Marlowe, 2023)"))         # over a page break

    def test_a_figure_from_it_is_looked_up_there(self):
        self.assertEqual(self.claims(self.CITED + "The same study found that 41% of parents cook less.\n")[-1],
                         ("number", "The same study found tha", "(Marlowe, 2023)"))

    def test_a_citation_of_its_own_comes_first(self):
        self.assertEqual(self.claims(self.CITED + "The same survey found that 41% of parents cook less (Okafor, 2021).\n")[-1][2],
                         "(Okafor, 2021)")

    def test_without_a_work_before_it_nothing_is_made_up(self):
        self.assertEqual(self.claims("The same report stressed that a lunch at school eases the evening for parents.\n"), [])
        far = "".join(f"Pupils in class {i} like the new kitchen and its long tables very much.\n\n" for i in "ABCDEFGH")
        self.assertEqual(len(self.claims(self.CITED + far + "The same report stressed that lunch eases the evening.\n")), 1)

    def test_this_report_is_the_document_itself(self):
        self.assertEqual(len(self.claims(self.CITED + "This report stresses that a lunch at school eases the evening.\n")), 1)


class SourcesAreReadOnce(unittest.TestCase):
    """A report can link to files of hundreds of pages. Their figures are read once and kept for the check, not read
    again for every claim: on one report that took longer than the AI step."""
    def test_a_second_claim_does_not_read_the_source_again(self):
        source = Source("S1", "web", ["\n".join(f"Row {i} of the table of homes: {i * 37 + p:,} units" for i in range(400))
                                      for p in range(6)])
        doc = Source("D", "document", ["A short report."])
        read = [0]
        pattern = numbers._NUM

        class Counting:
            def finditer(self, text):
                read[0] += len(text)
                return pattern.finditer(text)
        used = []
        with mock.patch.object(numbers, "_NUM", Counting()):
            for figure in ("71,003", "82,003", "93,003"):
                before = read[0]
                claim = Claim("c1", "number", f"The county counted {figure} homes in the table.", 1)
                exact.lookup(claim, source)
                judge.passages(claim, doc, [doc, source])
                used.append(read[0] - before)
        self.assertGreater(used[0], len(source.pages[0]) * 6)        # the first claim reads it all
        self.assertLess(max(used[1:]), 5_000)                        # the next ones read little more than the claim


class OnlyTheCitedPageContradicts(unittest.TestCase):
    """A page found in the report that the claim doesn't cite never makes it wrong, also when its link begins the same way."""
    def run_on(self, text, web, pages=None):
        def fake(spec, sid, cache, kind=None, timeout=90):
            if spec not in web:
                return Source(sid, kind or "document", [text] if isinstance(text, str) else text, file=spec)
            title, page = web[spec] or ("", "")
            return Source(sid, "web", [page] if page else [], url=spec, title=title, error="" if page else "HTTP Error 404: Not Found")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check, "load", fake):
            return check.run("report.txt", [], cache=tmp, pages=pages)[0]

    def test_the_dead_link_is_named_and_the_other_page_is_not_used(self):
        other = ("Visits", "The Ashby library had 41,900 visits. " + "It opened at noon. " * 20)
        for url in ("https://ashby.example/visits", "https://ashby.example"):
            rec = self.run_on(f"The Ashby library had 48,300 visits (https://ashby.example/visits-2025).\n\nSee also the archive at {url} for more.",
                              {"https://ashby.example/visits-2025": None, url: other})
            self.assertEqual(rec["claims"], [])
            self.assertEqual([(c["reason"], "visits-2025" in c["note"]) for c in rec["not_checked"]], [("source_unavailable", True)])

    def test_the_cited_page_itself_still_says_so(self):
        rec = self.run_on("The Ashby library had 48,300 visits (https://ashby.example/visits).",
                          {"https://ashby.example/visits": ("Visits", "The Ashby library had 41,900 visits.")})
        self.assertIn("The source gives 41,900 here, not 48,300.", rec["not_checked"][0]["note"])

    def test_pages_that_do_not_exist_are_not_covered(self):
        report = ["Ashby has 41 kitchens.", "Marlowe has 12 kitchens."]
        self.assertEqual(self.run_on(report, {}, {2, 3, 50})["coverage"]["pages"], "2")
        for pages, said in ((["One page."], "1 page"), (report, "2 pages")):
            with self.assertRaises(Unreadable) as e:
                self.run_on(pages, {}, {50, 51})
            self.assertEqual(str(e.exception), f"None of the pages asked for is in the report: it has {said}.")

    def test_the_note_on_an_odd_table_row(self):
        row = Claim("T001", "number", "Total | 90", 1, odd=mock.Mock(sure=False, finding="The rows add up to 80, not 90."))
        note = check.check_claim(row, Source("D", "document", ["Total | 90"]), [])[2]
        self.assertEqual(note, "The rows add up to 80, not 90. No rule could decide; the AI step is off")


if __name__ == "__main__":
    unittest.main()
