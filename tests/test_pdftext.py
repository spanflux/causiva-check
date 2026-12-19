"""Claims from PDF text as a browser or word processor prints it: headings on their own lines, a short last line
of a paragraph, file names broken at a line end, and a cited link that can't be opened (preview run 2026-12-17)."""
import unittest

from causiva_check.check import cites_unreadable
from causiva_check.exact import lookup
from causiva_check.extract import Claim, extract
from causiva_check.sources import Source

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

    def test_csv_rows_decide_by_rule(self):
        from causiva_check.sources import from_bytes
        _, pages = from_bytes(CSV.encode(), "text/csv", "acs-riverside.csv")
        self.assertIn("Rental vacancy rate  2025  3.4%", pages[0])
        src = Source(id="S1", kind="file", pages=pages)
        result = {c.text[:12]: (lookup(c, src) or {}).get("result") for c in self.claims}
        self.assertEqual(result["The county's"], "matches")          # 9,800
        self.assertEqual(result["At current h"], "doesnt_match")     # 1,240 against 1,420 on the need row
        self.assertEqual(result["Rental vacan"], "doesnt_match")     # 2.1% against 3.4%
        self.assertIsNone(result["Owner-occupi"])                    # 71% is a share the source doesn't state

    def test_no_wrong_row_for_figures_of_different_rows(self):
        src = Source(id="S1", kind="file", pages=[CSV])
        owners = [c for c in self.claims if c.text.startswith("Owner-occupied")][0]
        self.assertIsNone(lookup(owners, src))      # 71% and 48,300 belong to different rows: left to the judge
        pop = Claim("C9", "number", "The county's population grew by 9,800 people between 2020 and 2025.", 1)
        self.assertNotEqual((lookup(pop, src) or {}).get("result"), "doesnt_match")


if __name__ == "__main__":
    unittest.main()


TWO_COLUMNS = """1.3.4 Compliance Model Design and Maturity (Cont.)                                    This presents a risk of both under-
                                                                                       and over-payment in 2024.
      In relation to the defect issues, evidence shows that 1,165 participants were affected.

11.2 Governance and Oversight Failures Permitted
     Risk to Accumulate (Cont.)
     The design flaws let 88 cases through each month.

Table 24: 9.1 Fragmented and Reactive Assurance Environment - Contributing Factors                       152
"""


class NumberedHeadings(unittest.TestCase):
    def test_numbered_headings_and_captions_are_not_claims(self):
        texts = [c.text for c in extract(doc(TWO_COLUMNS))]
        self.assertIn("In relation to the defect issues, evidence shows that 1,165 participants were affected.", texts)
        self.assertIn("The design flaws let 88 cases through each month.", texts)
        self.assertFalse([t for t in texts if t[:1].isdigit() or t.startswith("Table") or "Cont." in t], texts)


REFS_PAGE = """The Commission should not wait until 2031 to propose amendments, as Acemoglu (2021) argues.

References
Abiri, G. (2025) 'Mutually assured deregulation', mimeo, available at https://arxiv.org/
   abs/2508.12300

Acquisti, A., A. Friedman and R. Telang (2006) 'Is there a cost to privacy breaches? An event study',
   ICIS 2006 Proceedings 94, available at https://aisel.aisnet.org/icis2006/94/

Angwin, J., A. Nelson and R. Palta (2024) Seeking Reliable Election Information? Don't Trust AI,
   Proof News, 27 February"""

ANNEX_PAGE = """Annex
In 2024, 45 participants had payments cancelled (Smith, 2024)."""


class ReferenceList(unittest.TestCase):
    """Live check 2026-12-19: reference entries split at "and" were judged as claims with a wrong author."""

    def test_reference_list_is_not_claims(self):
        texts = [c.text for c in extract(doc(REFS_PAGE, ANNEX_PAGE))]
        self.assertTrue(any("2031" in t for t in texts), texts)
        self.assertFalse([t for t in texts if "Telang" in t or "Palta" in t or "Abiri" in t], texts)
        self.assertTrue(any("45 participants" in t for t in texts), texts)


def test_publication_listing_is_not_a_claim():
    from causiva_check.extract import _PUB_ENTRY
    assert _PUB_ENTRY.search("CRS Report R48941, Combating Robocalls and Robotexts, by Dominique Harrison")
    assert _PUB_ENTRY.search("CRS In Focus IF13268, Controlling Advanced Artificial Intelligence, by Chris Jaikaran et al.")
    assert not _PUB_ENTRY.search("The report found that 42% of firms used AI in 2025, by one estimate.")


def test_chart_label_beside_a_column_is_not_read_into_it():
    from causiva_check.extract import prose_streams
    L = lambda a, b: a.ljust(70) + b
    page = "\n".join([
        L("Left column text that is long enough to count as a full line.", "Right column text that is also long enough to be a full line"),
        L("Second left line that is long enough to count as a full line.", "and the staff total in 2024-25 was 2,974, which is a full line"),
        L("Third left line that is also long enough to count as a line.", "Right column carries on with more of its running text here"),
        " " * 62 + "UKRI",
        " " * 62 + "£10,023mn",
        L("Fourth left line that is long enough to count as a full line.", "higher than the prior year's total of 2,576 staff in that year."),
    ])
    right = prose_streams(page)[-1]
    assert "£10,023mn" not in right and "UKRI" not in right
    assert "running text here higher than" in right


def test_method_note_is_not_a_claim():
    from causiva_check.extract import _claim_sentences
    out = _claim_sentences("3 Percentages are calculated using rounded figures as presented. 77 7 "
                           "Numbers may not sum due to rounding. DSIT spent a total of 14.2 billion in 2024-25.", {"refs": False})
    assert out == ["DSIT spent a total of 14.2 billion in 2024-25."], out


def test_footnotes_with_an_average_household_are_not_averaged():
    from causiva_check.extract import Claim, find_numbers, meaningful
    from causiva_check.exact import arithmetic
    text = ("7 Powell and Smalley, IBM, March 21, 2024, https://www.ibm.com/think. 8 Powell and Smalley. 9 This calculation "
            "assumes 100 MW, operating year-round, and that the average U.S. household consumes 10,566 kWh per year.")
    c = Claim("C1", "number", text, 5, "", meaningful(find_numbers(text)))
    assert arithmetic(c) is None
