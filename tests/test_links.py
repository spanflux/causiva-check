import tempfile
import unittest
from pathlib import Path
from unittest import mock

from causiva_check import check
from causiva_check.links import find_links, tidy
from causiva_check.sources import Source

REPORT = """Rents rose 12% in 2025 (see https://data.example.gov/rents.csv).
More at www.example.org/housing/report, and again at https://data.example.gov/rents.csv.
Share: https://www.facebook.com/sharer/sharer.php?u=x  mailto:me@example.com
"""


class FindLinks(unittest.TestCase):
    def test_text_links(self):
        doc = Source("D", "document", [REPORT])
        self.assertEqual(find_links(doc), ["https://data.example.gov/rents.csv",
                                           "https://www.example.org/housing/report"])

    def test_tidy(self):
        self.assertEqual(tidy("https://a.org/x)."), "https://a.org/x")
        self.assertEqual(tidy("https://en.wikipedia.org/wiki/A_(b)"), "https://en.wikipedia.org/wiki/A_(b)")
        self.assertEqual(tidy("https://twitter.com/intent/tweet?x=1"), "")
        self.assertEqual(tidy("https://localhost"), "")
        self.assertEqual(tidy("https://7www.example.org/a"), "https://www.example.org/a")

    def test_limit(self):
        doc = Source("D", "document", [" ".join(f"https://s{i}.example.org/" for i in range(50))])
        self.assertEqual(len(find_links(doc)), 30)

    def test_pdf_annotations(self):
        from pypdf import PdfWriter
        from pypdf.annotations import Link
        w = PdfWriter()
        w.add_blank_page(612, 792)
        w.add_annotation(0, Link(rect=(50, 50, 200, 70), url="https://stats.example.org/table-4"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.pdf"
            w.write(path)
            doc = Source("D", "document", ["A report with a clickable link and no printed address."])
            self.assertEqual(find_links(doc, path), ["https://stats.example.org/table-4"])


def fake_load(spec, sid, cache, kind=None, timeout=90):
    if spec.endswith("report.txt"):
        return Source(sid, kind or "file", [REPORT], file=spec)
    if "rents" in spec:
        return Source(sid, kind or "web", ["Year  Rent change\n2025  12%\n"], url=spec)
    return Source(sid, kind or "web", [], url=spec, error="HTTPError: HTTP Error 404: Not Found")


class UrlDigits(unittest.TestCase):
    def test_digits_in_a_link_are_not_figures(self):
        from causiva_check.extract import Claim
        c = Claim("C1", "number", "Commuting profile. https://data.example.gov/page.asp?id=30&panel=2", 1)
        s = Source("S1", "web", ["Works at least 30 hours per week in a licensed center"], found=True)
        r, _, _ = check.check_claim(c, Source("D", "document", [""]), [s])
        self.assertIsNone(r)


class FoundSources(unittest.TestCase):
    def run_check(self, **kw):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check, "load", fake_load):
            return check.run(str(Path(tmp) / "report.txt"), [], cache=tmp, **kw)[0]

    def test_found_and_recorded(self):
        rec = self.run_check()
        found = rec["sources"][1:]
        self.assertEqual([s["id"] for s in found], ["S1", "S2"])
        self.assertEqual(found[0]["note"], "found in the document")
        self.assertEqual(found[0]["kind"], "web")
        self.assertTrue(found[1]["note"].startswith("found in the document; could not be read: HTTPError"))

    def test_off_switch(self):
        rec = self.run_check(find_sources=False)
        self.assertEqual([s["id"] for s in rec["sources"]], ["D"])

    def test_given_source_not_repeated(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check, "load", fake_load):
            rec, _ = check.run(str(Path(tmp) / "report.txt"), ["https://data.example.gov/rents.csv"], cache=tmp)
        ids = [(s["id"], s.get("note", "")) for s in rec["sources"][1:]]
        self.assertEqual(ids[0], ("S1", ""))
        self.assertEqual(ids[1][0], "S2")
        self.assertEqual(len(ids), 2)


if __name__ == "__main__":
    unittest.main()
