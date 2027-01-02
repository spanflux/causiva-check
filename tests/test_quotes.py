"""Evidence quotes on pages set in two columns, and figures inside a quote. Small PDFs made here; nothing leaves this
computer."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from causiva_check import judge
from causiva_check.extract import Claim
from causiva_check.sources import load

sys.path.insert(0, str(Path(__file__).parent))
from test_pdftext import small_pdf  # noqa: E402

LEFT = ["The library survey was open to every", "household in the county. It was offered", "online and on paper, and collected almost",
        "2,400 answers between March and June,", "more than in any earlier year so far."]
RIGHT = ["Opening hours changed in two branches", "after the survey. Both now close at nine", "on weekdays, which visitors had asked",
         "for since 2019. A third branch follows", "once its new entrance has been built."]
PAGE = [(72, 700 - 14 * i, t) for i, t in enumerate(LEFT)] + [(330, 700 - 14 * i, t) for i, t in enumerate(RIGHT)]
QUOTE = "It was offered online and on paper, and collected almost 2,400 answers"
CLAIM = Claim("C1", "number", "The survey collected about 2,400 answers", 1, "")


def says(source, quote):
    return {"evidence": [{"source": source, "where": "page 1", "quote": quote}], "calculation": "",
            "finding": "The survey page gives almost 2,400 answers.", "result": "matches", "no_source_case": ""}


@unittest.skipUnless(importlib.util.find_spec("pdfminer"), "needs pdfminer.six, the PDF reader the package installs")
class TwoColumns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.pdf = self.tmp / "survey.pdf"
        self.pdf.write_bytes(small_pdf(PAGE))

    def judged(self, doc, sources, quote):
        source = (sources or [doc])[-1].id
        with mock.patch.object(judge, "_call_anthropic", return_value=(json.dumps(says(source, quote)), 0.0)):
            return judge.judge(CLAIM, doc, [doc] + sources, backend="anthropic")

    def test_a_quote_over_lines_of_one_column_of_the_report_is_found(self):
        doc = load(str(self.pdf), "D", None, kind="document")
        res, _, note = self.judged(doc, [], QUOTE)
        self.assertTrue(res, note)

    def test_and_in_a_source(self):
        doc = self.tmp / "report.txt"
        doc.write_text("The survey collected about 2,400 answers.\n")
        res, _, note = self.judged(load(str(doc), "D", None, kind="document"), [load(str(self.pdf), "S1", None)], QUOTE)
        self.assertTrue(res, note)

    def test_words_that_are_not_on_the_page_are_still_refused(self):
        doc = load(str(self.pdf), "D", None, kind="document")
        for quote in ("It was offered by phone and by post, and collected nearly 2,400 answers",
                      "Opening hours changed in two branches and collected almost 2,400 answers"):
            res, _, note = self.judged(doc, [], quote)
            self.assertIsNone(res)
            self.assertIn("evidence quote not found", note)

    def test_a_long_quote_with_one_wrong_figure_is_refused(self):
        doc = load(str(self.pdf), "D", None, kind="document")
        res, _, note = self.judged(doc, [], QUOTE.replace("2,400", "2,900") + " between March and June")
        self.assertIsNone(res)
        self.assertIn("evidence quote not found", note)


if __name__ == "__main__":
    unittest.main()
