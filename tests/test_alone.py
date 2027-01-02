"""Which sentences of a source stand on their own. The claim's own words decide nothing when what comes before them in the
source is unfinished, or introduces a list they belong to. Every text is made up."""
import unittest

from causiva_check.exact import lookup
from causiva_check.extract import Claim
from causiva_check.sources import OCR_MARK, Source, html_text

HOMES = "412 homes in Ashby were sold in 2023."
HALF = "In the whole of the county the record shows that no more than"


def looked_up(claim, *pages, **kw):
    r = lookup(Claim("C1", "number", claim, 1), Source("S1", "file", list(pages), **kw))
    return r and r["result"]


def on_a_page(claim, body):
    return looked_up(claim, html_text(f"<html><body>{body}</body></html>")[1], web_page=True)


class Halves(unittest.TestCase):
    """A sentence is cut by the end of a page, a column or an empty line, and its second half reads like a whole one."""
    def left_open(self, *pages, claim=HOMES, **kw):
        for said in (claim, claim.replace("412", "450")):
            self.assertIsNone(looked_up(said, *pages, **kw), (said, pages))

    def test_what_stands_between_the_halves_finishes_nothing(self):
        for between in ("", "14", "Homes of the County   Page 1", "Homes of the County, 2024", "3 Carver, Homes of the County, p. 12.",
                        "3 The count leaves out the homes that were let for a short time. It was made in May.", "* The count leaves out homes that were let.",
                        "Figure 3: Homes by town", "Figure 3: Homes that were sold, by town.", "Table 2. Homes sold in the county", "FIGURE 3 Homes by town",
                        "Source: Ashby Council.", "Note: The count was made in May.", "Photo: Okafor at work in Ashby.", "Homes of the County.",
                        "Cooks at work in a kitchen of the town.", "Ashby Housing Report\n\n14\n\nMarlowe Press", "Ashby   300\nMarlowe   412"):
            self.left_open(f"{HALF}\n\n{between}", f"{HOMES} The rest stood empty.")                                # at the foot of the page
            self.left_open(HALF, f"{between}\n\n{HOMES} The rest stood empty.")                                     # at the head of the next one
            self.left_open(f"{HALF}\n\n{between}\n\n{HOMES} The rest stood empty.")                                 # inside one page
            self.left_open(HALF, between, f"{HOMES} The rest stood empty.")                                         # a page of its own
        for glued in ("14", "Homes of the County   Page 1", "Homes of the County", "\u00b9 Carver, Homes of the County, p. 12.", "a The count leaves out homes that were let.",
                      "Cooks and their kitchens in the old town. Photo by Okafor.", "See also the archive."):
            self.left_open(f"The homes are old. {HALF}\n{glued}", f"{HOMES} The rest stood empty.")

    def test_any_half_will_do(self):
        for half in ("The mayor of the county denied", "Nobody believes that", "Fewer than", "Nearly", "An estimated", "In the year before,", "The plan for 2040 is this:",
                     "In the whole of the county, unlike in Marlowe Ltd.", "The mayor said that ...", "Which of these is not true?", "The town of Marlowe and",
                     "By 2040, under the high scenario", "Only", "A further", "The county will see that soon", "In the county of Greater"):
            self.left_open(half, f"{HOMES} The rest stood empty.")
            self.left_open(f"{half}\n\n{HOMES}")

    def test_the_end_of_a_half_is_no_sentence_either(self):
        self.left_open(f"{HALF}\n\nhomes in Ashby and 412 homes in Marlowe were sold.", claim="Homes in Ashby and 412 homes in Marlowe were sold.")

    def test_the_text_boxes_of_a_pdf(self):
        boxes = [[f"The county keeps a record of each home.\n{HALF}", "Homes of the County", "Page 1"], [f"{HOMES} The rest of them stood\nempty for a year.", "Page 2"]]
        lines = [f"The county keeps a record of each home.\n{HALF}\n\n\nHomes of the County        Page 1", f"{HOMES} The rest of them stood\nempty for a year.\n\n\nPage 2"]
        self.left_open(*lines, blocks=boxes)
        # two columns: the lines run across the page, and only the text boxes show what stands before the sentence
        boxes = [["The homes of the county are old.\nIn the county no more than", f"{HOMES}\nThe rest stood empty for a year."]]
        self.left_open(f"The homes of the county are old.      {HOMES}\nIn the county no more than            The rest stood empty for a year.", blocks=boxes)
        boxes = [["The homes of the county are old and most\nof them are let for a year.", f"The homes are old. {HOMES} The\nrest of them stood empty for\na year."]]
        self.assertEqual(looked_up(HOMES, "The homes of the county are old and most      The homes are old. 412 homes in Ashby\nof them are let for a year.                   "
                                          "were sold in 2023. The rest stood empty.", blocks=boxes), "matches")

    def test_a_sentence_after_a_finished_one_stands_on_its_own(self):
        for pages in ([HOMES], [f"Homes by town\n\n{HOMES}"], ["The homes are old.\n14", HOMES], ["The homes are old.\n\nHomes of the County   Page 1", f"Homes of the County\n\n{HOMES}"],
                      ["The homes are old.[12]", HOMES], ["The homes are old.12", HOMES], [f"The homes are old. {HOMES} The rest stood empty."],
                      ["The homes are old.\n\nFigure 3: Homes by town", HOMES], [HALF, f"412 homes were sold in Marlowe. {HOMES}"],
                      [HALF, "300 homes were sold in Marlowe, and the rest stood empty.", f"The homes are old. {HOMES}"],
                      [HALF + " a few of", "the homes in Marlowe were sold.", HOMES]):
            self.assertEqual(looked_up(HOMES, *pages), "matches", pages)
            self.assertEqual(looked_up(HOMES.replace("412", "450"), *pages), "doesnt_match", pages)


class Lists(unittest.TestCase):
    """Every point of a list belongs to the sentence that introduces the list."""
    points = ["Ashby has 412 homes for rent.", "Marlowe has 300 homes for rent.", "Carver has 50 homes for rent."]

    def left_open(self, found, *args, **kw):
        for said in self.points:
            self.assertIsNone(found(said, *args, **kw), (said, args))
            self.assertIsNone(found(said.replace("0 ", "7 ").replace("412", "430"), *args, **kw), (said, args))

    def test_on_a_web_page(self):
        for intro in ("<p>The plan for 2040 assumes that:</p>", "<p>The audit found that these statements are false:</p>", "<p>The council denied that</p>",
                      "<p>The following statements are false.</p>", "<h2>High scenario:</h2>", "<p>Which of these is true?</p>", "<p>None of these is true.</p>"):
            items = "".join(f"<li>{x}</li>" for x in self.points)
            self.left_open(on_a_page, f"{intro}<ul>{items}</ul>")
            self.left_open(on_a_page, f"{intro}<h3>Homes</h3><ul>{items}</ul>")
            self.left_open(on_a_page, f"{intro}<ul>{items.replace('</li>', ' They are old.</li>')}</ul>")
            self.left_open(on_a_page, f"{intro}<p>The homes are old. They stand by the lake.</p><ul>{items}</ul>")

    def test_in_a_text_or_a_pdf(self):
        for intro in ("The plan for 2040 assumes that:", "The audit found that these statements are false:", "The council denied that", "The audit found three false statements."):
            for sign in ("• ", "- ", "* ", "1. ", "a) ", "(i) ", "– "):
                for gap in ("\n", "\n\n"):
                    self.left_open(looked_up, intro + gap + gap.join(sign + x for x in self.points))
                self.left_open(looked_up, intro, *(f"Homes of the County   14\n\n{sign}{x}" for x in self.points))        # over several pages
                self.left_open(looked_up, intro + "\n\n" + "\n\n".join(f"{sign}{x}\n\nThe homes stand by the lake." for x in self.points))
            if not intro.endswith("."):
                self.left_open(looked_up, intro + "\n\n" + "\n\n".join(self.points))
        self.left_open(looked_up, "The plan for 2040 assumes that:\n" + "\n".join(self.points))
        self.left_open(looked_up, "The plan for 2040 assumes that: • " + " • ".join(self.points))

    def test_the_text_after_a_list(self):
        says = "Tilbury has 90 homes for rent."
        for sign in ("• ", "- "):
            listed = "The plan assumes that:\n" + "\n".join(sign + x for x in self.points)
            self.assertIsNone(looked_up(says, f"{listed}\n\n{says} They are old.\n\nThe county met in May."))            # it may belong to the last point
            self.assertEqual(looked_up(says, f"{listed}\n\nThe county met in May. It was cold.\n\n{says} They are old."), "matches")
        after = "The county met in May. It was cold, and few came. The hall was old.\n\nIt met again in June. The sun shone. Many came."
        self.assertEqual(looked_up(says, "The plan assumes that:\n\n" + "\n\n".join(self.points) + f"\n\n{after}\n\n{says}"), "matches")


class Doubts(unittest.TestCase):
    """The words around a whole sentence can say that it isn't so."""
    def left_open(self, *pages, **kw):
        for said in (HOMES, HOMES.replace("412", "450")):
            self.assertIsNone(looked_up(said, *pages, **kw), pages)

    def test_it_is_taken_back(self):
        for after in ("That is false.", "This isn't true.", "Not so.", "The council denies this.", "The audit found no proof of this.", "Or so the mayor said.", "In fact, the town sold 300.", "The true figure is 300."):
            for pages in ((f"{HOMES} {after}",), (f"The homes are old. {HOMES}\n\n{after}",), (f"{HOMES}\n\n14", after)):
                self.left_open(*pages)
        for after in ("The rest stood empty.", "Most of them are old.", "Marlowe has 300 ovens."):
            self.assertEqual(looked_up(HOMES, f"{HOMES} {after}"), "matches", after)

    def test_it_stands_under_a_doubt(self):
        for heading in ("High scenario", "Myths about homes", "What the mayor got wrong", "Forecast for 2040", "Not in Ashby", "FALSE.", "The opposite is true.", "Draft findings", "If the plan goes ahead", "Claim 3", "Correction", "Worst case"):
            self.left_open(f"{heading}\n\n{HOMES} The rest stood empty.")
            self.left_open(f"{heading}\n\nThe homes are old. {HOMES} The rest stood empty.")
            self.left_open(heading, f"Homes of the County\n\n14\n\n{HOMES} The rest stood empty.")
            self.left_open(f"{heading}\nThe county met in May, and few came. {HOMES} The rest stood empty.",
                           blocks=[[f"{heading}\nThe county met in May, and few came. {HOMES} The rest stood empty."]])          # in the same box of a PDF
            self.left_open(html_text(f"<html><body><h2>{heading}</h2><p>{HOMES}</p></body></html>")[1], web_page=True)
        for heading in ("Homes by town", "Chapter 1", "HOMES OF THE COUNTY", "Homes that were sold in 2023"):
            self.assertEqual(looked_up(HOMES, f"{heading}\n\nThe homes are old. {HOMES} The rest stood empty."), "matches", heading)


class Pictures(unittest.TestCase):
    def test_text_read_from_a_picture_contradicts_nothing(self):
        for text in ("\nAshby served 472 meals in 2023.", "\nKITCHENS\n\nAshby served 472 meals in 2023.", "\nThe kitchens are open. Ashby served 472 meals in 2023."):
            self.assertIsNone(looked_up("Ashby served 412 meals in 2023.", "Kitchens of the county.\n\n" + OCR_MARK + text), text)

    def test_what_stood_before_it_is_not_known(self):
        # the lines of a picture without a figure are left out of its text: "In the whole of the county fewer than"
        self.assertIsNone(looked_up(HOMES, "Homes of the county.\n\n" + OCR_MARK + "\n" + HOMES))

    def test_a_picture_finishes_nothing_either(self):
        self.assertIsNone(looked_up(HOMES, f"{HALF}\n\n{OCR_MARK}\nMarlowe sold 300 homes.\n", f"{HOMES} The rest stood empty."))


if __name__ == "__main__":
    unittest.main()
