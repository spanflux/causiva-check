"""Tables and charts that are pictures: the AI reads the page itself when a claim can't be settled without it.

Like tests/test_ai.py, these use a small server on this computer: nothing leaves it and nothing is billed."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from causiva_check import check, judge, sources
from causiva_check.extract import Claim
from causiva_check.sources import Source, image_pages, load

sys.path.insert(0, str(Path(__file__).parent))
from test_ai import anthropic, answer, api  # noqa: E402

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


def says(result, picture_page=0, quote=None, where="Table 5"):
    return answer(text=json.dumps({
        "evidence": [{"source": "D", "where": where, "quote": quote}] if quote else [], "calculation": "",
        "finding": "Table 5 gives 58.1%.", "result": result, "no_source_case": "", "picture_page": picture_page}))


@unittest.skipIf(anthropic is None, "anthropic not installed")
class SecondLook(unittest.TestCase):
    def doc(self, pictures=(2,)):
        return Source(id="D", kind="document", pages=["64.8% would visit the library again.", "Table 5"],
                      picture_pages=list(pictures), data=pdf(None, (300, 300)))

    def judged(self, doc, *replies):
        with api(*replies) as calls:
            return (*judge.judge(CLAIM, doc, [doc], backend="anthropic"), calls)

    def test_a_claim_that_needs_a_picture_is_settled_by_reading_the_page(self):
        quote = "Would visit the library again | 58.1%"
        res, cost, _, calls = self.judged(self.doc(), says("undecided", 2), answer(text=READING),
                                          says("doesnt_match", quote=quote))
        self.assertEqual(res["result"], "doesnt_match")
        self.assertEqual(len(calls), 3)
        block = calls.sent[1]["messages"][0]["content"][0]
        self.assertEqual((block["type"], block["source"]["media_type"]), ("document", "application/pdf"))
        self.assertIn(READING, calls.sent[2]["messages"][0]["content"])
        self.assertAlmostEqual(cost, 3 * judge.cost_usd(judge.DEFAULT_MODEL, 1000, 0, 0, 200))

    def test_the_evidence_says_it_was_read_from_a_picture(self):
        res, *_ = self.judged(self.doc(), says("undecided", 2), answer(text=READING),
                              says("doesnt_match", quote="Would visit the library again | 58.1%"))
        self.assertEqual(res["evidence"][0]["where"], "Table 5, page 2, picture read by AI")

    def test_a_picture_is_not_called_ocr_when_the_ai_read_it(self):
        res, *_ = self.judged(self.doc(), says("undecided", 2), answer(text=READING),
                              says("doesnt_match", quote="Would visit the library again | 58.1%",
                                   where="page 2, image (OCR), Table 5"))
        self.assertEqual(res["evidence"][0]["where"], "page 2, Table 5, picture read by AI")

    def test_the_record_keeps_what_was_read(self):
        doc = self.doc()
        with api(says("undecided", 2), answer(text=READING),
                 says("doesnt_match", quote="Would visit the library again | 58.1%")), \
                mock.patch.object(check, "load", return_value=doc), tempfile.TemporaryDirectory() as tmp:
            rec, _ = check.run("r.pdf", [], cache=tmp, ai="anthropic", find_sources=False)
        self.assertEqual(rec["claims"][0]["result"], "doesnt_match")
        self.assertEqual(rec["coverage"]["pictures_read"], {"2": READING})

    def test_a_quote_that_is_not_in_the_reading_is_still_refused(self):
        res, _, note, _ = self.judged(self.doc(), says("undecided", 2), answer(text=READING),
                                      says("doesnt_match", quote="Would rather visit the museum | 31.9% | 12.4%"))
        self.assertIsNone(res)
        self.assertIn("evidence quote not found", note)

    def test_only_the_page_asked_for_is_sent(self):
        from base64 import b64decode
        from pypdf import PdfReader
        *_, calls = self.judged(self.doc(), says("undecided", 2), answer(text=READING), says("undecided"))
        data = b64decode(calls.sent[1]["messages"][0]["content"][0]["source"]["data"])
        self.assertEqual(len(PdfReader(io.BytesIO(data)).pages), 1)

    def test_no_second_look_when_no_picture_would_help(self):
        for page in (0, 1, 99):       # none, a page without a picture, a page that isn't there
            res, *_, calls = self.judged(self.doc(), says("undecided", page))
            self.assertEqual((res, len(calls)), (None, 1), page)

    def test_a_page_is_read_once_for_all_its_claims(self):
        doc = self.doc()
        *_, first = self.judged(doc, says("undecided", 2), answer(text=READING), says("undecided"))
        *_, second = self.judged(doc, says("undecided", 2), says("undecided"))
        self.assertEqual((len(first), len(second)), (3, 2))

    def test_a_document_without_pictures_is_asked_as_before(self):
        *_, calls = self.judged(self.doc(pictures=()), says("undecided"))
        self.assertNotIn("picture_page", json.dumps(calls.sent[0]))

    def test_the_cost_of_the_first_answer_is_kept_when_the_reading_fails(self):
        with self.assertRaises(judge.JudgeError) as e:
            self.judged(self.doc(), says("undecided", 2), (500, {"type": "api_error", "message": "Internal server error"}))
        self.assertGreater(e.exception.cost, 0)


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
