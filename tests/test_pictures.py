"""Tables and charts that are pictures: the AI reads those pages once, before the first question about the report.

Like tests/test_ai.py, these use a small server on this computer: nothing leaves it and nothing is billed."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from causiva_check import check, cli, judge, sources
from causiva_check.extract import Claim
from causiva_check.sources import Source, Unreadable, image_pages, load

sys.path.insert(0, str(Path(__file__).parent))
from test_ai import NO_CREDIT, anthropic, answer, api  # noqa: E402
from test_pdftext import small_pdf  # noqa: E402

READING = "Table 5: Library survey\nWould visit the library again | 58.1% | 66.4%"
CLAIM = Claim("C1", "number", "64.8% would visit the library again", 1, "")


def pdf(*pictures):
    """A PDF with one page per item: the picture's width and height, or None for a page without one."""
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, NumberObject, StreamObject
    w = PdfWriter()
    for size in pictures:
        page = w.add_blank_page(width=612, height=792)
        if size:
            im = StreamObject()
            im._data = b"\x80" * (size[0] * size[1])
            im.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                       NameObject("/Width"): NumberObject(size[0]), NameObject("/Height"): NumberObject(size[1]),
                       NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8)})
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): w._add_object(im)})})
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def says(result, quote=None, where="Table 5", source="D"):
    return answer(text=json.dumps({
        "evidence": [{"source": source, "where": where, "quote": quote}] if quote else [], "calculation": "",
        "finding": "Table 5 gives 58.1%.", "result": result, "no_source_case": ""}))


READ = answer(text=READING)
QUOTE = "Would visit the library again | 58.1%"


@unittest.skipIf(anthropic is None, "anthropic not installed")
class ReadPictures(unittest.TestCase):
    """The pictures of a report are read once, before its first question, and count as part of its pages from then on."""
    def doc(self, pictures=(2,), size=(300, 300)):
        return Source(id="D", kind="document", pages=["64.8% would visit the library again.", "Table 5"],
                      picture_pages=list(pictures), data=pdf(size if 1 in pictures else None, size))

    def judged(self, doc, *replies):
        with api(*replies) as calls:
            return (*judge.judge(CLAIM, doc, [doc], backend="anthropic"), calls)

    def run_on(self, doc, *replies, **kw):
        with api(*replies) as calls, mock.patch.object(check, "load", return_value=doc), tempfile.TemporaryDirectory() as tmp:
            return check.run("r.pdf", [], cache=tmp, ai="anthropic", find_sources=False, **kw)[0], calls

    def test_the_first_question_already_shows_what_the_pictures_say(self):
        res, cost, _, calls = self.judged(self.doc(), READ, says("doesnt_match", QUOTE))
        self.assertEqual((res["result"], len(calls)), ("doesnt_match", 2))
        block = calls.sent[0]["messages"][0]["content"][0]
        self.assertEqual((block["type"], block["source"]["media_type"]), ("document", "application/pdf"))
        whole = json.dumps(calls.sent[1]["system"], ensure_ascii=False)
        self.assertIn("58.1% | 66.4%", whole.split("[D page 2]")[1])
        self.assertAlmostEqual(cost, 2 * judge.cost_usd(judge.DEFAULT_MODEL, 1000, 0, 0, 200))

    def test_every_picture_of_the_report_is_read(self):
        *_, calls = self.judged(self.doc(pictures=(1, 2)), READ, READ, says("undecided"))
        self.assertEqual(len(calls), 3)
        self.assertEqual(json.dumps(calls.sent[2]["system"]).count("58.1% | 66.4%"), 2)

    def test_they_are_read_once_for_all_the_claims(self):
        doc = self.doc()
        *_, first = self.judged(doc, READ, says("undecided"))
        *_, second = self.judged(doc, says("undecided"))
        self.assertEqual((len(first), len(second)), (2, 1))
        self.assertEqual(first.sent[1]["system"], second.sent[0]["system"])

    def test_the_evidence_says_it_was_read_from_a_picture(self):
        res, *_ = self.judged(self.doc(), READ, says("doesnt_match", QUOTE))
        self.assertEqual(res["evidence"][0]["where"], "Table 5, page 2, picture read by AI")

    def test_a_picture_is_not_called_ocr_when_the_ai_read_it(self):
        res, *_ = self.judged(self.doc(), READ, says("doesnt_match", QUOTE, where="page 2, image (OCR), Table 5"))
        self.assertEqual(res["evidence"][0]["where"], "page 2, Table 5, picture read by AI")

    def test_a_quote_that_is_not_in_the_reading_is_refused(self):
        res, _, note, _ = self.judged(self.doc(), READ, says("doesnt_match", "Would rather visit the museum | 31.9% | 12.4%"))
        self.assertIsNone(res)
        self.assertIn("evidence quote not found", note)

    def test_the_record_keeps_what_was_read(self):
        rec, _ = self.run_on(self.doc(), READ, says("doesnt_match", QUOTE))
        self.assertEqual(rec["claims"][0]["result"], "doesnt_match")
        self.assertEqual(rec["coverage"]["pictures_read"], {"2": READING})

    def test_only_the_page_itself_is_sent(self):
        from base64 import b64decode
        from pypdf import PdfReader
        *_, calls = self.judged(self.doc(), READ, says("undecided"))
        data = b64decode(calls.sent[0]["messages"][0]["content"][0]["source"]["data"])
        self.assertEqual(len(PdfReader(io.BytesIO(data)).pages), 1)

    def test_only_the_pages_being_checked_are_read(self):
        rec, calls = self.run_on(self.doc(), says("undecided"), pages={1})
        self.assertEqual(len(calls), 1)
        self.assertNotIn("pictures_read", rec["coverage"])

    def test_a_document_without_pictures_is_asked_as_before(self):
        *_, calls = self.judged(self.doc(pictures=()), says("undecided"))
        self.assertEqual(len(calls), 1)

    def test_no_pictures_are_read_when_there_is_no_claim(self):
        doc = self.doc()
        doc.pages[0] = "The kitchens of Ashby are old and the halls are cold in winter, so the cooks would like to move to a new place by the river soon."
        _, calls = self.run_on(doc, READ)
        self.assertEqual(len(calls), 0)

    def test_a_picture_without_figures_adds_nothing(self):
        *_, calls = self.judged(self.doc(), answer(text="[nothing]"), says("undecided"))
        *_, plain = self.judged(self.doc(pictures=()), says("undecided"))
        self.assertEqual(calls.sent[1]["system"], plain.sent[0]["system"])

    def test_in_a_long_report_the_reading_is_shown_with_its_page(self):
        with mock.patch.object(judge, "MAX_DOC_CHARS", 10):
            *_, calls = self.judged(self.doc(), READ, says("undecided"))
        self.assertIn("58.1% | 66.4%", json.dumps(calls.sent[1]["messages"]))

    def test_a_page_that_cannot_be_read_leaves_the_rest_as_it_was(self):
        broken = self.doc()
        broken.data = b"%PDF-broken"
        *_, calls = self.judged(broken, says("undecided"))
        self.assertEqual(len(calls), 1)
        refused = (400, {"type": "invalid_request_error", "message": "Could not process PDF"})
        res, *_, calls = self.judged(self.doc(), refused, says("doesnt_match", "64.8% would visit the library again"))
        self.assertEqual((res["result"], len(calls)), ("doesnt_match", 2))

    def test_the_cost_of_the_reading_is_kept_when_the_question_fails(self):
        with self.assertRaises(judge.JudgeError) as e:
            self.judged(self.doc(), READ, (500, {"type": "api_error", "message": "Internal server error"}))
        self.assertGreater(e.exception.cost, 0)

    def test_reading_stops_when_the_account_is_out_of_credit(self):
        with self.assertRaises(judge.AIStopped):
            self.judged(self.doc(pictures=(1, 2)), NO_CREDIT)


class ThePageOfAPicture(unittest.TestCase):
    """A quote read from a chart stays on the page the AI named, also when the words stand elsewhere: often in the claim itself."""
    TEXT = "In Ashby 58.1% of cooks agree, and 41% in Marlowe."
    CHART = "Figure 5: Cooks who agree\nAshby 58.1%\nMarlowe 14%"

    def judged(self, *quotes, where="page 7, Figure 5", readings=None, result="doesnt_match", claim=TEXT, page=1, pages=None):
        doc = Source("D", "document", pages or [self.TEXT, *["Nothing."] * 6])
        doc.readings = readings or {3: "", 4: None, 7: self.CHART}
        said = {"evidence": [{"source": "D", "where": where, "quote": q} for q in quotes], "calculation": "", "finding": "F.",
                "result": result, "no_source_case": ""}
        with mock.patch.object(judge, "ask_claude_cli", return_value=(said, 0.0)):
            r, _, note = judge.judge(Claim("C1", "number", claim, page), doc, [doc])
        self.assertIsNotNone(r, note)
        return [e["where"] for e in r["evidence"]]

    def test_the_named_page_is_kept_when_the_claim_says_the_same(self):
        self.assertEqual(self.judged("Ashby 58.1%", "Marlowe 14%"), ["page 7, Figure 5, picture read by AI"] * 2)

    def test_the_named_page_is_kept_when_two_charts_say_the_same(self):
        two = {3: self.CHART, 7: self.CHART}
        self.assertEqual(self.judged("Ashby 58.1%", readings=two), ["page 7, Figure 5, picture read by AI"])
        self.assertEqual(self.judged("Marlowe 14%", readings=two, where="page 6, Figure 5"), ["page 7, Figure 5, picture read by AI"])

    def test_a_wrong_page_is_put_right_and_not_added(self):
        self.assertEqual(self.judged("Marlowe 14%", where="page 5, Figure 5"), ["page 7, Figure 5, picture read by AI"])

    def test_a_chart_is_evidence_for_a_claim_in_the_same_words(self):
        for where in ("page 7, Figure 5", "Figure 5"):
            self.judged("Ashby 58.1%", where=where, result="matches")
        self.judged("Ashby 58.1%", where="page 1", readings={1: self.CHART}, result="matches")      # a chart beside the claim


@unittest.skipIf(anthropic is None, "anthropic not installed")
class WhatTheRecordSaysOfPictures(unittest.TestCase):
    """Coverage says what was read by the AI and which pages couldn't be, so nobody takes a picture for checked."""
    doc, run_on = ReadPictures.doc, ReadPictures.run_on

    def coverage(self, doc, *replies):
        doc.images = "not read"         # how a report is loaded where no OCR is installed
        return self.run_on(doc, *replies)[0]["coverage"]

    def test_pictures_the_ai_read(self):
        for reading in (READ, answer(text="[nothing]")):
            c = self.coverage(self.doc(), reading, says("undecided"))
            self.assertEqual((c["images"], c.get("pictures_not_read")), ("read by AI", None))

    def test_pages_that_could_not_be_read(self):
        doc = self.doc(pictures=(1, 2))
        with mock.patch.object(judge, "PICTURE_WORKERS", 1):
            c = self.coverage(doc, (500, {"type": "api_error", "message": "Internal server error"}), READ, says("undecided"))
        self.assertEqual((c["images"], c["pictures_read"], c["pictures_not_read"]), ("read by AI", {"2": READING}, [1]))
        broken = self.doc()
        broken.data = b"%PDF-broken"
        c = self.coverage(broken, says("undecided"))
        self.assertEqual((c["images"], c["pictures_not_read"]), ("not read", [2]))

    def test_pictures_nobody_read(self):
        c = self.coverage(self.doc(), NO_CREDIT)
        self.assertEqual((c["images"], c.get("pictures_read")), ("not read", None))


class ThePageOfTheClaim(unittest.TestCase):
    """In a report too long to show whole, the question shows the page the claim is on: the part around the claim, and what
    the AI read in its pictures."""
    TEXT = "In Ashby 64.8% of cooks would visit the library again."

    def question(self, page, readings=None):
        doc = Source("D", "document", [page, "Other. " * 200, "Other. " * 200])
        doc.readings = readings or {}
        with mock.patch.object(judge, "MAX_DOC_CHARS", 1000):
            return judge.build_prompt(Claim("C1", "number", self.TEXT, 1), doc, [doc])[2].split("<<<", 2)[2].split(">>>")[0]

    def test_its_pictures_are_shown(self):
        self.assertIn(READING, self.question(self.TEXT, {1: READING}))

    def test_a_long_page_is_cut_around_the_claim(self):
        before, after = "Kitchens opened at noon. " * 4000, "Menus were printed in spring. " * 4000
        for text in (self.TEXT, self.TEXT.replace("cooks would", "cooks\n   would"), self.TEXT.replace("visit the", "visit     Sidebar\nthe")):
            shown = self.question(before + "The count was 48,300. " + text + " After that came 12 more. " + after, {1: READING})
            self.assertIn(text, shown)
            self.assertIn("The count was 48,300.", shown)
            self.assertIn("After that came 12 more.", shown)
            self.assertTrue(shown.endswith(READING))
            self.assertLess(len(shown), 9000 + 200)

    def test_the_last_word_of_a_long_page_is_kept(self):
        self.assertTrue(self.question("Town kitchens. " * 2000 + self.TEXT).endswith(self.TEXT))

    def test_a_long_page_without_spaces_is_cut_where_it_is(self):
        for page in ("厨" * 30_000 + self.TEXT.replace(" ", "") + "房" * 30_000, "x" * 20_000):
            shown = judge._own_page(Claim("C1", "number", self.TEXT.replace(" ", ""), 1), Source("D", "document", [page]))
            self.assertEqual(len(shown), 9000)
            self.assertIn(self.TEXT.replace(" ", "") if page[0] == "厨" else "x", shown)

    def test_the_start_of_the_page_when_the_claim_cannot_be_found_on_it(self):
        self.assertTrue(self.question("Town kitchens. " * 2000).startswith("Town kitchens."))

    def test_the_rest_of_a_long_page_can_be_picked_too(self):
        row = "Cooks in Ashby who would visit the library again: 58.1%"
        doc = Source("D", "document", [self.TEXT + " Kitchens opened at noon." * 4000 + "\n" + row])
        with mock.patch.object(judge, "MAX_DOC_CHARS", 1000):
            self.assertIn(row, judge.build_prompt(Claim("C1", "number", self.TEXT, 1), doc, [doc])[2])


class PagesThatAreOnlyPictures(unittest.TestCase):
    """A scan states its claims in a picture. OCR makes its figures searchable, but its sentences are never read as claims, so
    a check of such pages may not look like one that found nothing wrong."""
    SCAN = "In 2031 the kitchens of Ashby served 412 meals a day.\nMarlowe opened 18 kitchens in 2031.\n"
    TEXT = [(72, 700, "In 2031 the kitchens of Carver served 380 meals a day.")]

    def report(self, *pages):
        """A PDF of these pages: a list of printed lines, or "scan" for a picture, with the lines printed over it after it."""
        from pypdf import PdfReader, PdfWriter
        w = PdfWriter()
        for lines in pages:
            printed = [ln for ln in lines if ln != "scan"]
            page = w.add_page(PdfReader(io.BytesIO(pdf((300, 300) if "scan" in lines else None))).pages[0])
            if printed:
                page.merge_page(PdfReader(io.BytesIO(small_pdf(printed))).pages[0])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        w.write(self.tmp / "report.pdf")
        return str(self.tmp / "report.pdf")

    @contextlib.contextmanager
    def reader(self, ocr):
        with mock.patch.object(sources.shutil, "which", return_value=None), \
                mock.patch.object(sources, "ocr_available", return_value=ocr), \
                mock.patch.object(sources, "_ocr_page", return_value=self.SCAN):
            yield

    def checked(self, report, ocr, **kw):
        with self.reader(ocr):
            return check.run(report, [], cache=self.tmp / "cache", **kw)[0]

    def test_a_report_that_is_only_a_scan_is_an_error(self):
        stamp = (72, 760, "Town of Ashby, Meals 2031, page 1 of 2")
        for pages in ((["scan"],), (["scan"], ["scan"]), (["scan", stamp], ["scan", stamp]), ([stamp], ["scan"])):
            report = self.report(*pages)
            for ocr in (False, True):
                with self.assertRaises(Unreadable, msg=(pages, ocr)) as e:
                    self.checked(report, ocr)
                self.assertEqual(str(e.exception), "The report couldn't be read: no readable text (it may be scanned or an image)")
                with self.reader(ocr), contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(cli.main([report, "--cache", str(self.tmp / "cache")]), 1)
                self.assertEqual(out.getvalue(), "")

    def test_so_is_a_check_of_its_scanned_pages_alone(self):
        report = self.report(self.TEXT, ["scan"])
        for ocr in (True, False):
            with self.assertRaises(Unreadable) as e:
                self.checked(report, ocr, pages={2})
            self.assertIn("None of the pages asked for could be read", str(e.exception))
            self.assertNotIn("sentences_not_read", self.checked(report, ocr, pages={1})["coverage"])

    def test_scanned_pages_among_others_are_named(self):
        report = self.report(self.TEXT, ["scan"], self.TEXT, ["scan"], ["scan"])
        for ocr in (True, False):
            rec = self.checked(report, ocr)
            self.assertEqual([c["page"] for c in rec["claims"] + rec["not_checked"]], [1, 3])
            self.assertEqual(rec["coverage"]["sentences_not_read"], [2, 4, 5])
            with self.reader(ocr), contextlib.redirect_stderr(io.StringIO()) as said, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([report, "--cache", str(self.tmp / "cache")]), 0)
            self.assertIn("Warning: pages 2,4-5 have hardly any text outside their pictures (a scan, for example), and sentences in "
                          "a picture are not read as claims.", said.getvalue())

    def test_a_page_with_its_own_sentences_is_read(self):
        long = [(72, 700 - 14 * i, f"The council of Ashby met in hall {i} and wrote a menu for its cooks.") for i in range(6)]
        report = self.report(["scan", *self.TEXT], ["scan", *long])
        for ocr in (True, False):
            rec = self.checked(report, ocr)
            self.assertEqual(len(rec["claims"] + rec["not_checked"]), 1)
            self.assertNotIn("sentences_not_read", rec["coverage"])


class FindingPictures(unittest.TestCase):
    """The hosted app has no poppler and no Pillow, so pages with pictures must be found without them."""
    def test_pages_with_a_large_picture_are_found_without_extra_programs(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sources.shutil, "which", return_value=None), \
                mock.patch.dict("sys.modules", {"PIL": None}):
            path = Path(tmp) / "r.pdf"
            path.write_bytes(pdf(None, (300, 300), (40, 40)))
            self.assertEqual(image_pages(path), {2})

    def test_the_report_keeps_its_picture_pages(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sources.shutil, "which", return_value=None):
            path = Path(tmp) / "r.pdf"
            path.write_bytes(pdf(None, (300, 300)))
            self.assertEqual(load(str(path), "D", None, kind="document").picture_pages, [2])


if __name__ == "__main__":
    unittest.main()
