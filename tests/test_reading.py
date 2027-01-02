"""How a report's text is read: text boxes, numbered points, notes, reference lists, places in the document, and where one
sentence ends. Every sentence that states something is listed once, as the report writes it."""
import time
import unittest

from causiva_check.extract import extract, report_text
from causiva_check.sources import Source


def in_boxes(*pages):
    """The claims of a report whose pages are text boxes, as in a PDF."""
    doc = Source("D", "document", ["\n".join(boxes) for boxes in pages])
    doc.blocks = [list(boxes) for boxes in pages]
    return extract(doc)


def in_lines(*pages):
    """The claims of a report read line by line, as in a text file or a web page."""
    return extract(Source("D", "document", list(pages)))


def texts(claims):
    return [c.text for c in claims]


def figures(claim):
    return [n.raw for n in claim.numbers]


class ShortBoxes(unittest.TestCase):
    def test_one_that_ends_on_the_mark_of_a_note(self):
        for text, claim in (("Ashby served 412 meals in its first year.5", "Ashby served 412 meals in its first year."),
                            ("The county opened 12 kitchens in Marlowe and Okafor during 2024.17",
                             "The county opened 12 kitchens in Marlowe and Okafor during 2024."),
                            ("“Ashby served 412 meals that year.”12", "“Ashby served 412 meals that year.”"),
                            ("Ashby hired 412 cooks during the harvest season [12]", "Ashby hired 412 cooks during the harvest season [12]")):
            self.assertIn(claim, texts(in_boxes([text])), text)
        self.assertEqual(texts(in_boxes(["Ashby served 412 meals.5 The town of Marlowe served 30.6"])),
                         ["Ashby served 412 meals.", "The town of Marlowe served 30.6"])

    def test_bullets_without_a_full_stop(self):
        self.assertEqual(texts(in_boxes(["• Opened 12 kitchens across Ashby County\n• Served 412 meals to older residents"])),
                         ["Opened 12 kitchens across Ashby County", "Served 412 meals to older residents"])

    def test_a_sentence_over_two_boxes(self):
        self.assertEqual(texts(in_boxes(["The 30 ovens that the council of Carver buys in a normal month, and its longer",
                                         "opening hours, now bring in 412 guests."])),
                         ["The 30 ovens that the council of Carver buys in a normal month, and its longer opening hours, now bring in 412 guests."])

    def test_a_bullet_over_two_boxes(self):
        self.assertEqual(texts(in_boxes(["Guests who come alone are:", "• More often seen in the halls of Ashby than guests who pay 45%", "ARP or less;",
                                         "• Seldom there for more than 45% of the evenings in", "winter and spring; and",
                                         "• Moving most of the old tables from the halls of Ashby to Carver (75", "tables by 2031); and"])),
                         ["More often seen in the halls of Ashby than guests who pay 45% ARP or less;",
                          "Seldom there for more than 45% of the evenings in winter and spring; and",
                          "Moving most of the old tables from the halls of Ashby to Carver (75 tables by 2031); and"])
        self.assertEqual(texts(in_boxes(["The count of guests in the halls of Ashby took in nearly 8,300 children from", "16 schools. They were asked what they eat, and",
                                         "when."]))[0], "The count of guests in the halls of Ashby took in nearly 8,300 children from 16 schools.")
        self.assertEqual(texts(in_boxes(["• Served 412 meals to older residents", "Ashby has 30 kitchens, and they are open to all."])),
                         ["Served 412 meals to older residents", "Ashby has 30 kitchens, and they are open to all."])

    def test_a_page_whose_every_line_is_a_box(self):
        self.assertEqual(texts(in_boxes(["The council of Carver hopes to draw more guests to its halls by moving", "Halls and Guests",
                                         "the tables to the windows of each hall. To see how this works, the cooks served 45 sit-",
                                         "down dinners for guests, waiters and families from every part of town", "(Okafor, 2023). The council wrote down what it saw at",
                                         "these dinners, where all guests sit together, to set the tables."]))[0],
                         "To see how this works, the cooks served 45 sit-down dinners for guests, waiters and families from every part of town (Okafor, 2023).")

    def test_a_sentence_over_three_boxes(self):
        self.assertEqual(texts(in_boxes(["The halls of Carver took on 412 waiters for the winter, which with better", "meals for the guests has brought the number of empty tables down to",
                                         "35. The council of Carver will count them again in the spring."])),
                         ["The halls of Carver took on 412 waiters for the winter, which with better meals for the guests has brought the number of empty tables down to 35."])

    def test_a_bullet_over_three_boxes(self):
        self.assertEqual(texts(in_boxes(["• Meals for the 412 older guests who come to the halls of", "towns around the county", "in winter;"])),
                         ["Meals for the 412 older guests who come to the halls of towns around the county in winter;"])

    def test_two_bullets_that_start_with_an_o(self):
        for c in in_boxes(["o Hires 12 more cooks for the small halls and 30 for the large", "o Especially at noon, the 45 cooks of Ashby asked for help."]):
            self.assertNotIn("large o", c.text)

    def test_a_citation_in_a_box_of_its_own(self):
        found = in_boxes(["In those winters, the share of guests who came back to the halls of Carver for a second meal went up from 31% to 46%",
                          "(Marlowe & Okafor, 2024).", "menus of the smaller halls are kept in another book."])
        self.assertEqual([(c.text[-49:], c.cited) for c in found], [("went up from 31% to 46% (Marlowe & Okafor, 2024).", "(Marlowe & Okafor, 2024)")])

    def test_the_sign_of_a_bullet_in_a_box_of_its_own(self):
        self.assertEqual(texts(in_boxes(["\uf0b7 The price of soup in Carver has come down slowly, and by only 3 percent a season between", "\uf0b7",
                                         "2014/15 and 2019/20.\nThe price of bread then went up by 12 percent over three seasons."])),
                         ["The price of soup in Carver has come down slowly, and by only 3 percent a season between 2014/15 and 2019/20.",
                          "The price of bread then went up by 12 percent over three seasons."])

    def test_labels_of_tables_and_charts_stay_out(self):
        for label in ("Bread priced at $2.35", "Homes sold 1,240", "• Homes sold 1,240", "Kitchens opened by 2030", "Cooks hired 412 30%"):
            self.assertEqual(texts(in_boxes([label])), [], label)


    def test_a_long_box_of_labels_stays_out(self):
        for label in ("School Kitchens Ashby Hall 412 Marlowe Hall 30 Carver Hall 50 Okafor Hall 70 Ashby Court 90 Marlowe Court 110 Carver Court 130 Okafor Court 150",
                      "kitchens with soup all day 412 30 50 70 halls with a cook 90 110 130 150 towns with no kitchen 12 14 16 18 rents 20 22 24 26 tables and chairs 28 32 34"):
            self.assertEqual(texts(in_boxes([label])), [], label)
        for text in ("More soup for the older guests of Ashby and Marlowe in the cold months of the year, with 412 tables in 30 halls and a second cook for each one",
                     "Ashby Hall, Marlowe Hall and Carver Hall serve Okafor Court, Ashby Court and Marlowe Court with 412 meals on Mondays, Tuesdays and Fridays"):
            self.assertEqual(texts(in_boxes([text])), [text])


class NumberedPoints(unittest.TestCase):
    POINTS = "9. Ashby has 412 kitchens open to all\n10. Marlowe has 50 kitchens open to all\n11. Okafor has 70 kitchens open to all"

    def test_the_number_of_the_next_point_is_not_part_of_the_claim(self):
        for read in (in_boxes([self.POINTS]), in_boxes([self.POINTS.replace(". ", ") ")]), in_lines(self.POINTS)):
            self.assertEqual([(c.text.split(". ")[-1].split(") ")[-1], figures(c)) for c in read],
                             [("Ashby has 412 kitchens open to all", ["412"]), ("Marlowe has 50 kitchens open to all", ["50"]),
                              ("Okafor has 70 kitchens open to all", ["70"])])

    def test_each_point_in_a_box_of_its_own(self):
        found = in_boxes(self.POINTS.split("\n"))
        self.assertEqual([figures(c) for c in found], [["412"], ["50"], ["70"]])
        self.assertFalse([c.text for c in found if c.text.endswith("0.") or c.text.endswith("1.")])

    def test_with_full_stops(self):
        found = in_boxes(["1. Open 412 kitchens by 2030.\n2. Hire 50 cooks in each of the towns."])
        self.assertEqual([figures(c) for c in found], [["412"], ["50"]])
        self.assertFalse([c.text for c in found if c.text.endswith(" 2.")])

    def test_a_point_after_a_bracket(self):
        found = in_boxes(["The cooks were asked why they stay. They like the pay (17.4 percent) 12. They like the hours (6.5 percent)"])
        self.assertEqual([figures(c) for c in found], [["17.4 percent"], ["6.5 percent"]])

    def test_lines_that_only_start_with_a_figure(self):
        self.assertEqual(texts(in_boxes(["The halls of Ashby now have tables for groups of\n18. Marlowe has tables for 24 in every hall of the town."]))[-1],
                         "Marlowe has tables for 24 in every hall of the town.")
        self.assertEqual(len(in_boxes(["Ashby served meals to people in\n12 towns and hired cooks from\n30 more."])), 1)


class WorksNamedInASentence(unittest.TestCase):
    def test_a_sentence_that_gives_a_count_is_a_claim_whatever_its_verb(self):
        for text in ("In its 2024 report, “Ashby at Work,” the Marlowe Institute ranks Ashby 12 of 412 towns.",
                     "The Okafor Foundation's 2023 survey, “How Ashby Eats,” estimates 412 kitchens in Marlowe County.",
                     "In his 2024 book, “The Ashby Kitchens,” Okafor lists 412 kitchens in Marlowe.",
                     "The Ashby Kitchen Act (Washington, D.C.: May 3, 2020) funds 412 kitchens.",
                     "The 2024 Okafor survey, “Who Cooks for Ashby,” puts 412 cooks in Marlowe County kitchens."):
            self.assertEqual([c.text for c in in_boxes([text]) if c.kind == "number"], [text])

    def test_a_note_that_only_names_a_work_stays_out(self):
        for text in ("12 Marlowe Institute, “Ashby at Work,” Report 412, May 3, 2024, pp. 12-14, para. 30.",
                     "Okafor, “How Ashby Eats,” Journal of Kitchens, vol. 12, no. 4 (2023), pp. 412–430.",
                     "Ashby Council, “The Ashby Kitchens,” Bill 412, 118th Session, January 12, 2024, p. 30.",
                     "Okafor, “The Ashby Kitchens,” Marlowe Press, series 12 of 30, 2021."):
            self.assertEqual(texts(in_boxes([text])), [], text)


class ReferenceLists(unittest.TestCase):
    LIST = ["References", "Marlowe, J. (2023). Kitchens. Ashby Press.\nOkafor, B. (2022). Cooks. Ashby Press.\nAshby, C. (2021). Towns. Ashby Press."]

    def test_a_chapter_after_a_list_is_read(self):
        first = ["1 Cooks", "Ashby was home to 412 cooks in 2024.", *self.LIST]
        second = ["2 Kitchens", "Marlowe was home to 30 kitchens in 2024, and 12% of them were closed.", "The county has spent $4 million on kitchens."]
        claims = ["Ashby was home to 412 cooks in 2024.", "Marlowe was home to 30 kitchens in 2024, and 12% of them were closed.",
                  "The county has spent $4 million on kitchens."]
        self.assertEqual(texts(in_boxes(first, second)), claims)
        self.assertEqual(texts(in_boxes(first + second)), claims)
        self.assertEqual(texts(in_boxes(first, ["Kitchens"], second[1:])), claims)              # the heading on a page of its own
        self.assertEqual(texts(in_boxes(first, second + self.LIST, ["Dunmore, K. (2020). 412 recipes. Ashby Press."])), claims)

    def test_running_text_after_a_list_is_read(self):
        first, claim = ["Ashby has 412 cooks in all its kitchens.", *self.LIST], "Ashby has 412 cooks in all its kitchens."
        for second, claims in ((["According to Marlowe (2023), the county served 412 meals every day."], 1),
                               (["The price of soup was studied by Okafor (2015). The council of Ashby then closed 12 kitchens."], 2),
                               (["Marlowe (2023), a book of the council, shows 412 meals for every day."], 1),
                               (["On May 3, 2024, Ashby closed 12 of its kitchens."], 1),
                               (["Ashby opened 12 kitchens.", "1 Marlowe, Kitchens, 2023, https://example.org/kitchens."], 1),
                               (["On May 3, 2024, the council of Ashby closed 12 of its kitchens for good."], 1),
                               (["Appendix A: The Kitchen Count\nThe count covers 4,127 cooks who were at work in Ashby on the day of the summer fair.",
                                 "Following Okafor (2011, 2017), the meals were counted twice by the council. Cooks without a kitchen of their own, 38 in all, were not asked."], 3),
                               (["Chapter 2", "Ashby opened 12 kitchens.", "Marlowe opened 30 kitchens.", "Ashby served 412 meals a day."], 3)):
            found = in_boxes(first, second)
            self.assertEqual(found[0].text, claim)
            self.assertEqual(len([c for c in found if c.page == 2]), claims, (second, texts(found)))

    def test_a_list_that_starts_in_the_same_box_as_its_heading(self):
        self.assertEqual(texts(in_boxes(["References Marlowe, J. (2023). Kitchens of 412 towns.", "Okafor, B. (2022). Cooks in 30 towns."])), [])

    def test_a_list_that_gives_the_year_without_brackets(self):
        pages = [["Ashby was home to 412 cooks in 2024.", "References", "Ashby Council 2023, Kitchens that feed 412 people, ashby.example.org/kitchens (accessed 3 May 2025). "
                  "—— 2024, Cooks who have left the 30 towns, ashby.example.org/cooks (accessed 3 May 2025)."],
                 ["Carver, J 2025, Towns agree on 412 new kitchens and will hire more cooks, media release, 19 June, Carver."],
                 ["Dunmore 2022, How the council was able to feed 412 people with 30 cooks. —— 2023, Who is cooking in the 30 towns.",
                  "kitchens-that-have-closed/ (accessed 16 July 2022)."],
                 ["Marlowe Kitchens (Marlowe Council of Kitchens) 2024, Three in 10 cooks are leaving, and 412 have left, marlowe.example.org/a/b (accessed 4 May 2025).",
                  "Okafor, L and Tilbury, M 2021, What 412 cooks were told, Ashby Papers."]]
        self.assertEqual(texts(in_boxes(*pages)), ["Ashby was home to 412 cooks in 2024."])

    def test_the_parts_of_a_long_list_stay_a_list(self):
        pages = [["Ashby was home to 412 cooks in 2024.", *self.LIST],
                 ["Books", "Carver, E. (2019). The 412 kitchens of Ashby. Ashby Press.\nDunmore, K. (2020). Cooking for 30 towns. Marlowe Press."],
                 ["Reports", "Ashby Council. 2021. How 412 kitchens can feed a county. Ashby: Ashby Council.\nMarlowe Institute. 2022. What 30 towns "
                  "have learned. Marlowe: Marlowe Institute.\nOkafor Foundation. 2023. Who is cooking in 412 kitchens? Ashby: Okafor Foundation."],
                 ["Tilbury, M. 2018. “Why 30% of Cooks Are Leaving.” Journal of Kitchens 12 (4): 412–430. https://example.org/a.",
                  "Winslow, P. 2017. “Cooks Who Have Left, 1990 to 2015.” Journal of Kitchens 11 (2): 30–44. https://example.org/b."]]
        self.assertEqual(texts(in_boxes(*pages)), ["Ashby was home to 412 cooks in 2024."])


class PlacesInTheDocument(unittest.TestCase):
    def test_figures_after_the_number_of_a_table(self):
        for text, raws in (("According to Table 3, 45 to 54 kitchens were closed in Ashby in 2024.", ["45", "54"]),
                           ("In Figure 2, 65 and 70 kitchens were closed in Ashby and Marlowe.", ["65", "70"]),
                           ("See Table 4, 12 and 13 percent of kitchens closed.", ["12", "13 percent"]),
                           ("In Table 3, 45 to 54 percent of the kitchens were closed.", ["45", "54 percent"])):
            found = in_boxes([text])
            self.assertEqual(texts(found), [text])
            self.assertEqual(figures(found[0]), raws)

    def test_a_sentence_with_any_verb(self):
        for text in ("More on the kitchens follows in Section 14.", "The council returns to the cooks in Chapter 17."):
            self.assertEqual(texts(in_boxes([text])), [], text)
        self.assertEqual(figures(in_boxes(["The council returns to the 412 cooks in Chapter 12."])[0]), ["412"])

    def test_part_and_item_are_no_aims_of_the_report(self):
        self.assertEqual(figures(in_boxes(["Under Part 3.4 of the plan, the town keeps its kitchens open."])[0]), ["3.4"])

    def test_the_numbers_of_several_tables(self):
        for text in ("Tables 11, 12 and 14 show the kitchens of the county.", "The kitchens are listed on pages 61, 64 and 68 of this report.",
                     "As Figures 12, 13 and 15 show, the kitchens were busy."):
            self.assertEqual(texts(in_boxes([text])), [], text)


class CountsThatStartASentence(unittest.TestCase):
    def test_a_note_with_the_same_number_does_not_take_it(self):
        self.assertEqual(texts(in_boxes(["The plan was late.12 The county was asked to help. 12 Ashby kitchens were closed in 2024, and the cooks were sent home."])),
                         ["12 Ashby kitchens were closed in 2024, and the cooks were sent home."])
        self.assertEqual(texts(in_boxes(["40 States have joined the program.40 The others will join in 2030."]))[0], "40 States have joined the program.")
        self.assertEqual([figures(c) for c in in_boxes(["12 States have laws on kitchens. 13 States have none, and 412 towns were asked."])],
                         [["12"], ["13", "412"]])

    def test_notes_that_follow_one_another_in_a_box(self):
        for box, count in (("36 Opening hours were gathered from halls and shops. Of the 8,640 halls asked, 6,275 answered.\n37 https://example.org/halls/2024", 1),
                           ("11 Owing to the snow that week, the cooks could only reach the nearer halls. It was 30% colder.\n12 Older kitchens were asked by letter in 2024, and 412 answered.", 2)):
            found = in_boxes(["Ashby has kitchens.", box])
            self.assertEqual(len(found), count)
            self.assertFalse([c.text for c in found if c.text.startswith(("36 ", "11 ", "12 "))])

    def test_a_mark_in_another_box_does_not_take_it(self):
        for boxes, raw in ((["The plan was late.12 The county was asked to help.", "12 Ashby kitchens were closed in 2024, and the cooks were sent home."], "12"),
                           (["Ashby opened new kitchens.40 The council was proud.", "40 States have joined the program, the council said."], "40")):
            self.assertEqual([(c.text, figures(c)) for c in in_boxes(boxes)], [(boxes[1], [raw])])

    def test_a_note_still_loses_its_number(self):
        found = in_boxes(["The plan was late.12 It was also costly.13"],
                         ["Ashby kitchens were open.", "12 Ashby kitchens serve 412 meals a day, as the council wrote.", ])
        self.assertEqual(figures(found[-1]), ["12", "412"])                   # no note 12 on that page
        found = in_boxes(["The plan was late.12 It was also costly.13", "12 Ashby kitchens serve 412 meals a day, as the council wrote.\n"
                          "13 Marlowe has 30 more, as its council wrote."])
        self.assertEqual([figures(c) for c in found], [["412"], ["30"]])


class NoteMarksSetApart(unittest.TestCase):
    def test_at_the_end_of_a_text(self):
        for text in ("Nobody in the council of Carver knew how many of the guests had been given a second bowl of soup. 21",
                     "The cooks of Ashby opened new kitchens in the town. 21 Throughout the year, they served meals.",
                     "The cooks of Ashby were now tired of what they called the “long day.” 21 Throughout the year, they served meals."):
            self.assertEqual(texts(in_boxes([text])), [], text)
        self.assertEqual(texts(in_boxes(["Ashby served 412 meals a day. 15"])), ["Ashby served 412 meals a day."])

    def test_between_two_other_marks(self):
        self.assertEqual(texts(in_boxes(["The county was asked. 16 Marlowe kitchens were closed. 17 Carver kitchens were not. 18 Ashby had no say."])), [])

    def test_a_count_stays(self):
        for text, claims in (("Ashby has new cooks. 30 of them came from Marlowe.", ["30 of them came from Marlowe."]),
                             ("Ashby has new cooks. 30 Marlowe cooks were sent home.", ["30 Marlowe cooks were sent home."]),
                             ("The shop is open at Marlowe No. 30", ["The shop is open at Marlowe No. 30"])):
            self.assertEqual(texts(in_boxes([text])), claims)

    def test_in_roman_numerals(self):
        self.assertEqual(texts(in_boxes(["A bowl of soup in Carver costs about 35% more than it did.iv Nobody has asked why bread costs 80% more.v"])),
                         ["A bowl of soup in Carver costs about 35% more than it did.", "Nobody has asked why bread costs 80% more."])


class MethodNotes(unittest.TestCase):
    def test_a_statement_about_numbers_is_a_claim(self):
        for text in ("Numbers are down 12% since last summer.", "Numbers were highest in the summer, when Ashby served 412 meals a day.",
                     "Figures are up 12% on last year, and the total is now 412.",
                     "Figures were released for a round of funding worth $4 million in Ashby."):
            self.assertEqual(texts(in_boxes([text])), [text])

    def test_a_note_on_rounding_is_none(self):
        for text in ("Percentages are calculated from the rounded counts, so 12 and 13 can both stand for 12.5.",
                     "Numbers may not sum to 100 due to rounding.", "Note: Totals may not add up to 100 because of rounding.",
                     "Figures may not add to 100 due to rounding."):
            self.assertEqual(texts(in_boxes([text])), [], text)


class SentencesThatStartWithAFigure(unittest.TestCase):
    def test_each_is_a_claim_of_its_own(self):
        self.assertEqual(texts(in_boxes(["Ashby has 412 cooks. 30 of them are new. 12% left in 2024."])),
                         ["Ashby has 412 cooks.", "30 of them are new.", "12% left in 2024."])
        self.assertEqual(texts(in_boxes(["(This excludes 30 private events.) 412 meals were served in Marlowe. $4 million was spent on them."])),
                         ["(This excludes 30 private events.)", "412 meals were served in Marlowe.", "$4 million was spent on them."])
        self.assertEqual(texts(in_boxes(["(This excludes 30 private events.) Marlowe served 12."])), ["(This excludes 30 private events.)", "Marlowe served 12."])
        text = "Ashby pays its cooks by the hour (412 of them were asked in the plan. 30 cooks were not) and by the meal."
        self.assertEqual(texts(in_boxes([text])), [text])

    def test_a_short_form_before_a_figure_ends_nothing(self):
        for text in ("Ashby has approx. 412 kitchens and est. 30 farms, as its council says.", "The rule is in sub. 422 of the act, which has 30 parts.",
                     "Ashby spent $2.4 million on No. 12 and no. 13 of its 30 kitchens.", "The council (see p. 5 of the plan, and para. 12 below) has 30 members.",
                     "The cook said “we made 412 meals. 30 of them were burnt” in the hall.", "It was open from 9 a.m. 12 hours a day, with 30 cooks.",
                     "On Sept. 12 the council opened 412 kitchens in Ashby.", "The shop at Marlowe Blvd. 30 opened in 2024 with 412 meals a day."):
            self.assertEqual(len([c for c in in_boxes([text]) if c.kind == "number"]), 1, text)


class TheReportsOwnWords(unittest.TestCase):
    def test_a_hyphen_that_stands_for_the_rest_of_a_word_stays(self):
        for text in ("Ages 12- to 14-year-olds and pre- and post-2020 groups were 412 in number.", "Ashby - the largest town - served 412 meals.",
                     "Full- and part-time cooks were paid $18 an hour."):
            self.assertEqual(texts(in_lines(text)), [text])
            self.assertEqual(texts(in_boxes([text])), [text])

    def test_a_hyphen_at_a_line_end(self):
        for lines, words in ((("The council of Ashby has made a long-", "term plan for 412 kitchens. Its long-term cost is high."),
                              "The council of Ashby has made a long-term plan for 412 kitchens."),
                             (("The council of Ashby has sent a non-diplomat-", "ic letter of 412 words to the cooks."),
                              "The council of Ashby has sent a non-diplomatic letter of 412 words to the cooks."),
                             (("The council of Ashby has opened state-of-", "the-art kitchens in 412 towns."), "The council of Ashby has opened state-of-the-art kitchens in 412 towns."),
                             (("The council of Ashby has hired 412 self-", "employed cooks for its kitchens."), "The council of Ashby has hired 412 self-employed cooks for its kitchens."),
                             (("The council of Ashby has looked at pre-", "and post-2020 groups of 412 cooks."), "The council of Ashby has looked at pre- and post-2020 groups of 412 cooks."),
                             (("The council of Ashby has opened 412 high-", "way kitchens in its towns. Each highway is open."), "The council of Ashby has opened 412 highway kitchens in its towns."),
                             (("The council of Ashby has closed two-", "thirds of its kitchens, or 412."), "The council of Ashby has closed two-thirds of its kitchens, or 412."),
                             (("The council of Ashby has sent ready-", "made meals to 412 people. They were made in Ashby and ready at noon."),
                              "The council of Ashby has sent ready-made meals to 412 people."),
                             (("The council of Ashby has bought off-the-", "shelf ovens for 412 kitchens."), "The council of Ashby has bought off-the-shelf ovens for 412 kitchens.")):
            self.assertEqual(texts(in_lines("\n".join(lines)))[0], words)
            self.assertEqual(texts(in_boxes(["\n".join(lines)]))[0], words)

    def test_a_hyphen_at_a_line_end_beside_a_figure(self):
        for text, whole, raws in (("The county of Ashby spent a $412-\nmillion grant on its kitchens in 2024.",
                                   "The county of Ashby spent a $412-million grant on its kitchens in 2024.", [412e6]),
                                  ("The county asked for meals in grades K-\n12, which took 412 cooks in Ashby.", "The county asked for meals in grades K-12, which took 412 cooks in Ashby.", [412]),
                                  ("The cooks of Ashby were paid for a 12-\nmonth year in 2024.", "The cooks of Ashby were paid for a 12-month year in 2024.", [12])):
            for found in (in_lines(text), in_boxes([text])):
                self.assertEqual([(c.text, [n.value for n in c.numbers]) for c in found], [(whole, raws)])

    def test_a_word_broken_at_a_line_end_is_put_together(self):
        self.assertEqual(texts(in_lines("The town of Ashby and its sur-\nrounding farms served 412 meals.")),
                         ["The town of Ashby and its surrounding farms served 412 meals."])


class NumbersThatAreNoFigures(unittest.TestCase):
    def found(self, text):
        in_a_box, in_a_line = ([f for c in claims for f in figures(c)] for claims in (in_boxes([text]), in_lines(text)))
        self.assertEqual(in_a_box, in_a_line)
        return in_a_box

    def test_the_mark_of_a_note_inside_a_sentence(self):
        for text, found in (("The council of Carver sets out three large halls for its winter dinners:45", []),
                            ("Carver sold 96 tables under the rule of that winter;52 but the guests came back.", ["96"]),
                            ("The bakers of Carver are 38%24 of the people who work there at night.", ["38%"]),
                            ("The kitchens of Ashby keep a ratio of 1:30 between cooks and meals.", ["30"])):
            self.assertEqual(self.found(text), found, text)

    def test_the_mark_after_two_years(self):
        self.assertEqual(texts(in_boxes(["That is the longest run of the halls since 2014-15.47 When it ends, Carver will open 6 per cent more halls."])),
                         ["When it ends, Carver will open 6 per cent more halls."])

    def test_numbered_objectives(self):
        self.assertEqual(self.found("3.6. Objective 3.6. Bring the hours of the halls into line with the buses of the town."), [])
        self.assertEqual(self.found("Under Standard 1.1 of the plan, the town of Ashby has opened 412 kitchens."), ["412"])
        self.assertEqual(self.found("The kitchens of Ashby measure 4.2 metres on average, and the ovens 1.1 metres."), ["4.2", "1.1"])

    def test_a_page_number_between_two_boxes(self):
        self.assertEqual(texts(in_boxes(["Meals and rents in Ashby have both gone up since the kitchens of the town closed, while", "46", "towns."])), [])


class SentencesOverAPageEnd(unittest.TestCase):
    HEAD, FOOT = "Kitchens of Ashby: a review for the county council and its towns", "Ashby Institute of Kitchens"

    def pages(self, *bodies):
        return in_boxes(*([self.HEAD, *body, self.FOOT, str(n)] for n, body in enumerate(bodies, 1)))

    def test_it_is_one_claim_on_the_page_where_it_starts(self):
        found = self.pages(["Ashby has kept its kitchens open for years. The county has asked each of the", "4 Marlowe has none."],
                           ["412 cooks who work there. Most of them have stayed in the", "• A point that stands below."],
                           ["towns. In Carver, 30 cooks have left."])
        self.assertEqual([(c.page, c.text) for c in found if c.kind == "number"],
                         [(1, "The county has asked each of the 412 cooks who work there."), (3, "In Carver, 30 cooks have left.")])

    def test_notes_and_headers_between_the_halves(self):
        found = self.pages(["The kitchens of Ashby have served 412 meals a day since they opened, and the council", "7 Okafor, “Meals,” Ashby News, May 3, 2024."],
                           ["has paid for 30% of them.12 Marlowe has paid for the rest."])
        self.assertEqual([(c.page, c.text) for c in found],
                         [(1, "The kitchens of Ashby have served 412 meals a day since they opened, and the council has paid for 30% of them.")])

    def test_a_short_piece_at_the_page_end(self):
        found = self.pages(["Ashby has kitchens.", "• Raising the number of ovens built and sold in the"], ["412 towns of the county; and"], ["More."])
        self.assertEqual([(c.page, c.text) for c in found], [(1, "Raising the number of ovens built and sold in the 412 towns of the county; and")])
        for cell in ("7,318,250 Rules for the Halls of Towns and", "$846,390 Ashby Table Price data collected by"):    # the cells of a table
            self.assertEqual(texts(self.pages(["Ashby has kitchens.", cell, "Cooks", "Ovens"], ["More."], ["More."])), [])

    def test_a_word_broken_over_the_page_end(self):
        self.assertEqual(texts(self.pages(["The town of Ashby and its sur-"], ["rounding farms have served 412 meals."], ["More."])),
                         ["The town of Ashby and its surrounding farms have served 412 meals."])

    def test_what_is_no_continuation(self):
        found = self.pages(["The kitchens of Ashby and Marlowe are open to all 412 people"], ["Cooks", "how 30 cooks have kept them open is told below."], ["More."])
        self.assertEqual([c.page for c in found], [1, 2])
        self.assertEqual(len(self.pages(["Ashby has 412 kitchens."], ["and the town of Marlowe has 30 kitchens."], ["More."])), 2)

    def test_a_line_that_every_page_repeats_never_joins_a_sentence(self):
        for c in self.pages(["Ashby has 412 kitchens."], ["computing power of more than 30 stoves is needed there."], ["More."]):
            self.assertNotIn("council", c.text)

    def test_a_statement_repeated_on_every_page_is_listed_once(self):
        boxes = [["Ashby served 412 meals in 2024.", f"Page text number {'one two three four'.split()[i]} has no figure."] for i in range(4)]
        self.assertEqual([(c.page, c.text) for c in in_boxes(*boxes)], [(1, "Ashby served 412 meals in 2024.")])

    def test_the_same_words_with_another_figure_are_a_statement_of_their_own(self):
        says = [f"In {y} the kitchens of Ashby served {n} meals." for y, n in ((2022, 412), (2023, 530), (2024, 610))]
        more = ["Ashby is a town with Cooks that are open to all.", "Cooks", "Cooks more"]
        for pages in ([["Ashby Council", s, *more] for s in says], [[s, *more] for s in says], [[*more, s] for s in says], [[s, *more] for s in says[:2]]):
            self.assertEqual([(c.page, c.text) for c in in_boxes(*pages)], list(enumerate(says[:len(pages)], 1)))

    def test_a_title_with_a_verb_and_the_number_of_the_page_is_no_statement(self):
        self.assertEqual(texts(in_boxes(*([f"Ashby is cooking {n}", "The kitchens of Ashby are open to all."] for n in (11, 12, 13)))), [])

    def test_a_page_that_starts_with_a_count(self):
        found = in_boxes(["The council of Ashby opened the kitchens of the town for all of the"], ["12 Marlowe kitchens closed in 2024."])
        self.assertEqual([(c.page, c.text) for c in found], [(2, "12 Marlowe kitchens closed in 2024.")])

    def test_the_report_shown_marked_holds_every_claim(self):
        pages = [["The county has asked each of the", "4 Marlowe has none."], ["412 cooks who work there. Its long-", "term plan has 30 parts."], ["A long-term plan."]]
        doc = Source("D", "document", ["\n".join(p) for p in pages])
        doc.blocks = pages
        shown = report_text(doc)
        self.assertEqual(len(shown), 3)
        for c in extract(doc):
            self.assertIn(c.text, " ".join(shown[c.page - 1].split()))


class TitlesInQuotationMarks(unittest.TestCase):
    def test_a_title_is_no_quotation(self):
        for text in ("Ashby Council, “Kitchens of the County,” Title 12 chapter 4 page 30 online, 2021.",
                     "The council of Ashby printed “How to Run a Kitchen” for its cooks in the spring."):
            self.assertEqual([c for c in in_boxes([text]) if c.kind == "quote"], [], text)

    def test_what_someone_said_is_one(self):
        for quote in ("“the Kitchens of the County”", "“Kitchens of the county close early.”", "“Ashby is open to Carver”"):
            self.assertEqual([c.text for c in in_boxes([f"The cook said {quote} in the hall."]) if c.kind == "quote"], [quote])


class LongTexts(unittest.TestCase):
    def test_text_without_spaces_or_with_only_line_breaks_takes_no_time(self):
        for text in ("a.b." * 5000, "\n" * 20000, "Ashby served 412 meals.\n" + "\n" * 20000 + "Marlowe served 30.", "www." * 5000, "Ashby. " * 3000, "a-b-" * 4000):
            start = time.process_time()
            in_lines(text)
            in_boxes([text])
            self.assertLess(time.process_time() - start, 2, repr(text[:20]))


if __name__ == "__main__":
    unittest.main()
