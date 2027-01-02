"""Claims from PDF text as a browser or word processor prints it: headings on their own lines, a short last line
of a paragraph, file names broken at a line end, and a cited link that can't be opened (preview run 2026-12-17)."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from causiva_check.check import cites_unreadable
from causiva_check.exact import lookup
from causiva_check.extract import Claim, extract
from causiva_check.sources import Source, load

PAGE1 = """Riverside County Housing Needs Study
Executive summary
The county's population grew by 9,800 people between 2020 and 2025, according to
the census table (acs-riverside.csv). At current household sizes, the county will need
1,240 new homes a year through 2035, as the state housing plan sets out (acs-
riverside.csv).

Building has not kept pace."""

PAGE2 = """2. Owners and renters
Owner-occupied homes make up 71% of the county's 48,300 households (acs-
riverside.csv). Rental vacancy fell to 2.1% in 2025 (acs-riverside.csv). The county planning department
reports that the permit backlog grew by 340 applications in 2024 (County Permits
Annual Report, https://example.invalid/permits-2024.pdf)."""

CSV = """Measure,Year,Value
Total population change 2020-2025,2025,"+9,800"
Projected annual housing need 2025-2035 (state housing plan),2025,"1,420 units"
Households,2025,"48,300"
Owner-occupied households,2025,"31,150"
Rental vacancy rate,2025,3.4%"""


def doc(*pages):
    return Source(id="D", kind="document", pages=list(pages))


class PdfText(unittest.TestCase):
    def setUp(self):
        self.claims = extract(doc(PAGE1, PAGE2))
        self.texts = [c.text for c in self.claims]

    def test_headings_stay_out_of_claims(self):
        self.assertTrue(self.texts[0].startswith("The county's population grew by 9,800"), self.texts[0])
        self.assertFalse(any("Executive summary" in t or "Owners and renters" in t for t in self.texts))

    def test_short_last_line_stays_with_its_sentence(self):
        need = [t for t in self.texts if "1,240" in t][0]
        self.assertTrue(need.endswith("(acs-riverside.csv)."), need)
        self.assertNotIn("Building has not kept pace", need)
        self.assertIn("Rental vacancy fell to 2.1% in 2025 (acs-riverside.csv).", self.texts)

    def test_file_and_link_citations(self):
        cited = lambda start: [c.cited for c in self.claims if c.text.startswith(start)][0]
        self.assertEqual(cited("Owner-occupied"), "(acs-riverside.csv)")
        self.assertIn("https://example.invalid/permits-2024.pdf", cited("The county planning"))

    def test_claim_citing_an_unreadable_link(self):
        sources = [Source(id="S1", kind="file", pages=[CSV], file="/tmp/x/acs-riverside.csv"),
                   Source(id="S2", kind="web", pages=[], url="https://example.invalid/permits-2024.pdf", error="URLError")]
        permits = [c for c in self.claims if "permit backlog" in c.text][0]
        self.assertEqual(cites_unreadable(permits, sources).id, "S2")
        vacancy = [c for c in self.claims if "vacancy" in c.text][0]
        self.assertIsNone(cites_unreadable(vacancy, sources))

    def test_csv_rows_are_read_as_rows(self):
        from causiva_check.sources import from_bytes
        _, pages = from_bytes(CSV.encode(), "text/csv", "acs-riverside.csv")
        self.assertIn("Rental vacancy rate  2025  3.4%", pages[0])
        src = Source(id="S1", kind="file", pages=pages)
        result = {c.text[:12]: (lookup(c, src) or {}).get("result") for c in self.claims}
        self.assertIsNone(result["The county's"])                    # 9,800 is there, but which row a claim means is for a reader
        self.assertIsNone(result["At current h"])                    # 1,240 against 1,420: another wording is for a reader
        self.assertIsNone(result["Rental vacan"])                    # 2.1% against 3.4%
        self.assertIsNone(result["Owner-occupi"])                    # 71% is a share the source doesn't state

    def test_no_wrong_row_for_figures_of_different_rows(self):
        src = Source(id="S1", kind="file", pages=[CSV])
        owners = [c for c in self.claims if c.text.startswith("Owner-occupied")][0]
        self.assertIsNone(lookup(owners, src))      # 71% and 48,300 belong to different rows: left to the judge
        pop = Claim("C9", "number", "The county's population grew by 9,800 people between 2020 and 2025.", 1)
        self.assertNotEqual((lookup(pop, src) or {}).get("result"), "doesnt_match")


TWO_COLUMNS = """2.5.1 Kitchen Plans and Opening Hours (Cont.)                                         This led to halls that were both under-
                                                                                       and over-booked in 2024.
      When the ovens broke down, the cooks found that 1,386 guests had to wait.

14.3 Rules for Halls and Cellars Left Without
     Any Cook in Charge (Cont.)
     The broken locks let 88 guests in for free each month.

Table 17: 6.2 Crowded and Badly Lit Halls of the Town - Causes and Cures                                 152
"""


class NumberedHeadings(unittest.TestCase):
    def test_numbered_headings_and_captions_are_not_claims(self):
        texts = [c.text for c in extract(doc(TWO_COLUMNS))]
        self.assertIn("When the ovens broke down, the cooks found that 1,386 guests had to wait.", texts)
        self.assertIn("The broken locks let 88 guests in for free each month.", texts)
        self.assertFalse([t for t in texts if t[:1].isdigit() or t.startswith("Table") or "Cont." in t], texts)


REFS_PAGE = """The council should not wait until 2031 to open more halls, as Marlowe (2021) argues.

References
Ashby, G. (2025) 'Halls nobody has to heat', mimeo, available at https://example.org/
   abs/2411.07300

Carver, A., A. Okafor and R. Tilbury (2006) 'Is there a price for cold soup? A winter study',
   SOUP 2006 Papers 37, available at https://papers.example.org/soup2006/37/

Fenwick, J., A. Dunmore and R. Winslow (2024) Looking for a Good Table? Don't Ask the Cook,
   Ashby News, 8 October"""

ANNEX_PAGE = """Annex
In 2024, 45 participants had payments cancelled (Smith, 2024)."""


class ReferenceList(unittest.TestCase):
    """Live check 2026-12-19: reference entries split at "and" were judged as claims with a wrong author."""

    def test_reference_list_is_not_claims(self):
        texts = [c.text for c in extract(doc(REFS_PAGE, ANNEX_PAGE))]
        self.assertTrue(any("2031" in t for t in texts), texts)
        self.assertFalse([t for t in texts if "Tilbury" in t or "Winslow" in t or "Ashby" in t], texts)
        self.assertTrue(any("45 participants" in t for t in texts), texts)


def test_publication_listing_is_not_a_claim():
    from causiva_check.extract import _PUB_ENTRY
    assert _PUB_ENTRY.search("CRS Report R31726, Counting Kitchens and Cooks, by Lena Okafor")
    assert _PUB_ENTRY.search("CRS In Focus IF50318, Serving Soup in Town Halls, by Carl Marlowe et al.")
    assert not _PUB_ENTRY.search("The GAO Report on soup says that 42% of halls were open in 2025, by one estimate.")


def test_chart_label_beside_a_column_is_not_read_into_it():
    from causiva_check.extract import prose_streams
    L = lambda a, b: a.ljust(70) + b
    page = "\n".join([
        L("Left column text that is long enough to count as a full line.", "Right column text that is also long enough to be a full line"),
        L("Second left line that is long enough to count as a full line.", "and the count of cooks in 2031-32 was 3,468, which is a full line"),
        L("Third left line that is also long enough to count as a line.", "Right column carries on with more of its running text here"),
        " " * 62 + "ABKC",
        " " * 62 + "£18,640mn",
        L("Fourth left line that is long enough to count as a full line.", "more than the 3,120 cooks who were counted in the year before."),
    ])
    right = prose_streams(page)[-1]
    assert "£18,640mn" not in right and "ABKC" not in right
    assert "running text here more than" in right


def test_method_note_is_not_a_claim():
    from causiva_check.extract import _claim_sentences
    out = _claim_sentences("5 Percentages are calculated from the rounded counts above. 64 9 "
                           "Numbers may not add up because of rounding. Ashby paid a total of 23.6 billion in 2031-32.", {"refs": False})
    assert out == ["Ashby paid a total of 23.6 billion in 2031-32."], out


def test_footnotes_with_an_average_household_are_not_averaged():
    from causiva_check.extract import Claim, find_numbers, meaningful
    from causiva_check.exact import arithmetic
    text = ("7 Okafor and Tilbury, Ashby News, June 11, 2031, https://www.example.org/ovens. 8 Okafor and Tilbury. 9 The sum "
            "stands for 250 ovens, lit all day, when the average Ashby kitchen burns 13,480 kWh a year.")
    c = Claim("C1", "number", text, 5, "", meaningful(find_numbers(text)))
    assert arithmetic(c) is None


class ShortSentences(unittest.TestCase):
    """Check 2026-12-31: a short sentence on a line of its own was taken for a chart label, so its figure was neither
    checked nor listed as not checked. Nothing with a figure in a sentence may disappear without a word."""

    def texts(self, page, blocks=None):
        d = doc(page)
        d.blocks = [blocks] if blocks else []
        return [c.text for c in extract(d)]

    def test_short_sentences_alone_and_in_a_row(self):
        self.assertEqual(self.texts("Revenue grew 40% in 2025."), ["Revenue grew 40% in 2025."])
        page = ("The survey covers three countries and was done in the spring of last year.\n"
                "Germany has 412,000 subscribers.\nThe Netherlands has 365,000 subscribers.\n")
        self.assertEqual(self.texts(page), ["Germany has 412,000 subscribers.", "The Netherlands has 365,000 subscribers."])

    def test_bullets_with_and_without_a_period(self):
        page = ("The survey covers three countries and was done in the spring of last year.\n\n"
                "  • Revenue grew 40% in 2025\n  • Costs fell 12%\n\n- Prices rose 6%.\n")
        found = self.texts(page)
        for want in ("Revenue grew 40% in 2025", "Costs fell 12%", "Prices rose 6%."):
            self.assertTrue(any(want in t for t in found), (want, found))
        self.assertFalse(any("Revenue" in t and "Costs" in t for t in found), found)

    def test_text_boxes_of_a_pdf(self):
        boxes = ["Key findings", "Revenue grew 40% in 2025.", "• Costs fell 12%",
                 "Homeownership in the county grew 12% in 2025", "Rent is $900."]
        self.assertEqual(self.texts("", boxes), ["Revenue grew 40% in 2025.", "Costs fell 12%",
                                                 "Homeownership in the county grew 12% in 2025", "Rent is $900."])

    def test_a_sentence_that_starts_with_a_short_line_keeps_its_figure(self):
        self.assertEqual(self.texts("Housing demand grew 40%\nover the last five summers in the whole county."),
                         ["Housing demand grew 40% over the last five summers in the whole county."])

    def test_a_bullet_split_over_two_boxes_is_one_claim(self):
        boxes = ["• An estimated 1,700 cooks worked in the county, a rise of 38% on", "2030.",
                 "• Kitchen sales climbed by 27% to £5.8bn, with the sales of smaller", "halls now close to £2.1bn.",
                 "• Among shops with fewer than 20 workers, the share rose from", "28% to 43%.",
                 "• The share fell for shops with a yearly rent between $18,000 and", "$27,000, going from 43% to 39%."]
        self.assertEqual(self.texts("", boxes), [
            "An estimated 1,700 cooks worked in the county, a rise of 38% on 2030.",
            "Kitchen sales climbed by 27% to £5.8bn, with the sales of smaller halls now close to £2.1bn.",
            "Among shops with fewer than 20 workers, the share rose from 28% to 43%.",
            "The share fell for shops with a yearly rent between $18,000 and $27,000, going from 43% to 39%."])

    def test_a_label_after_an_open_bullet_is_not_its_last_line(self):
        boxes = ["• Kitchen sales climbed by 27% to £5.8bn in the year to June", "2,065 homes", "ABCD", "£18,640mn"]
        self.assertEqual(self.texts("", boxes), ["Kitchen sales climbed by 27% to £5.8bn in the year to June"])

    def test_a_footnote_is_not_the_end_of_the_sentence_above_it(self):
        boxes = ["The forum sets the standard for yearly maintenance funding as 3% of the value for",
                 "28 The forum's definition covers spending on utilities, insurance and 12 other items."]
        self.assertFalse([t for t in self.texts("", boxes) if "for 28 The" in t])

    def test_a_sentence_over_lines_with_different_indents_stays_whole(self):
        page = ("At the end of the season the results of the plan were looked at by the team and set out below.\n\n"
                "Invitations were handed to 42.7%\n             of guests; roughly 218,340 children\n"
                "             in the season, or about 54,585 a month in each of the regions.\n")
        self.assertIn("Invitations were handed to 42.7% of guests; roughly 218,340 children in the season, "
                      "or about 54,585 a month in each of the regions.", self.texts(page))

    def test_the_next_column_between_two_lines_does_not_end_the_sentence(self):
        L = lambda a, b="": (" " * 11 + a).ljust(112) + b
        page = "\n".join([L("• Late fees were charged to 41.9% of guests;", "prices, and also how often the cooks of each town"),
                          L("  roughly 216,480 children over the whole", "had changed the menu without asking the council"),
                          L("  winter, or about 54,000 of them each month;", "or the teams that run the halls in the same town."),
                          L("• New meal cards were handed to 42.7%"), L("", "For that reason, the count of meals on the list"),
                          L("  of guests; roughly 218,340 children"), L("", "depends on how well the halls were counted then."),
                          L("  over the winter as a whole, by our own count.")])
        self.assertTrue(any("42.7% of guests; roughly 218,340 children over the winter" in t for t in self.texts(page)),
                        self.texts(page))

    def test_labels_rows_and_captions_stay_out(self):
        for line in ("Figure VI-14.", "Soup and Bread - Section 412(b)(3).", "* As of April 30, 2031.",
                     "City of Springfield (3/1/31-8/31/31).", "Missed: 34; Total: 812.", "Median home price: $318,240",
                     "Homes sold 1,240", "Elementary Schools: 274 students", "Total 1,240   1,300", "£18,640mn", "45% women",
                     "14. oups are Bre a ds"):
            self.assertEqual(self.texts(line), [], line)
            self.assertEqual(self.texts("", [line]), [], line)

    def test_a_short_sentence_beside_the_text_does_not_break_into_it(self):
        page = ("The county planning department reports that the permit backlog has\n"
                "                                                                      Sales rose 12%.\n"
                "grown by 340 applications since the start of the year, a record.\n")
        found = self.texts(page)
        self.assertIn("The county planning department reports that the permit backlog has grown by 340 applications "
                      "since the start of the year, a record.", found)
        self.assertIn("Sales rose 12%.", found)


def small_pdf(lines):
    """A one-page PDF with each (x, y, text) printed on its own, as a report with space between paragraphs has it."""
    body = "\n".join(f"BT /F1 11 Tf {x} {y} Td ({t}) Tj ET" for x, y, t in lines).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(body), body),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, o)
    xref = b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"xref\n0 6\n0000000000 65535 f \n%strailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        xref, len(out))


@unittest.skipUnless(importlib.util.find_spec("pdfminer"), "needs pdfminer.six, the PDF reader the package installs")
class RealPdf(unittest.TestCase):
    """The path a person's own PDF takes: the reader's text boxes, not the lines the other tests start from."""

    def test_short_sentences_in_a_real_pdf(self):
        lines = [(72, 720, "Subscriber report"), (72, 680, "Revenue grew 40% in 2025."),
                 (72, 640, "The survey covers three countries and was done in the spring by our own team."),
                 (72, 600, "Germany has 412,000 subscribers."), (72, 560, "Costs fell 12%"),
                 (72, 520, "Germany 412,000"), (72, 480, "Figure 1. Subscribers by country, 2025")]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "report.pdf"
            f.write_bytes(small_pdf(lines))
            doc = load(str(f), "D", None, kind="document")
        self.assertTrue(doc.blocks and doc.blocks[0], "the PDF reader gave no text boxes")
        self.assertEqual([c.text for c in extract(doc)],
                         ["Revenue grew 40% in 2025.", "Germany has 412,000 subscribers.", "Costs fell 12%"])


def load_tests(loader, tests, pattern):
    """The tests above written as plain functions run too, not only the classes."""
    tests.addTests(unittest.FunctionTestCase(f) for n, f in sorted(globals().items())
                   if n.startswith("test_") and callable(f))
    return tests


if __name__ == "__main__":
    unittest.main()
