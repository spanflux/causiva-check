"""Files that aren't a PDF, a web page or plain text. Read as they are they give garbage, and a report that can't be
read at all must never end as a check that found nothing wrong."""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from causiva_check import cli
from causiva_check.check import run
from causiva_check.sources import OCR_MARK, Source, Unreadable, load, pdf_pages


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def file(self, name, data):
        (self.tmp / name).write_bytes(data)
        return str(self.tmp / name)

    def word_file(self):
        with zipfile.ZipFile(self.tmp / "report.docx", "w") as z:
            z.writestr("word/document.xml", "<w:t>The kitchens of Ashby served 412 meals in 2024.</w:t>")
        return str(self.tmp / "report.docx")


class OtherKindsOfFile(Files):
    def test_they_say_what_to_do(self):
        for name, data in (("old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)),
                           ("notes.rtf", rb"{\rtf1\ansi The kitchens of Ashby served 412 meals in 2024.}"),
                           ("photo.png", b"\x89PNG\r\n\x1a\n" + bytes(600)),
                           ("photo.jpg", b"\xff\xd8\xff\xe0" + bytes(600)),
                           ("data.bin", b"412 meals" + bytes(600))):
            s = load(self.file(name, data), "S1", None)
            self.assertEqual(s.pages, [], name)
            self.assertIn("PDF", s.error, name)
            self.assertNotIn("Error", s.error, name)
        self.assertIn("Word", load(self.word_file(), "S1", None).error)

    def test_text_as_windows_and_excel_save_it(self):
        text = "Ashby’s kitchens cost £12.5 million – 3% more than in 2024."
        want = load(self.file("a.txt", text.encode("utf-8")), "S1", None).pages
        self.assertIn("£12.5", want[0])
        for coding in ("utf-8-sig", "cp1252", "utf-16"):
            self.assertEqual(load(self.file("b.txt", text.encode(coding)), "S1", None).pages, want, coding)

    def test_one_broken_letter_leaves_the_others(self):
        text = "Ashby’s kitchens cost £12.5 million.".encode("utf-8") + b" Caf\xe9s cost more."
        self.assertIn("£12.5", load(self.file("a.txt", text), "S1", None).pages[0])


class DataFiles(Files):
    def test_sentences_with_one_comma_each_are_no_table(self):
        for lines in ([f"The {town} library had {n} visits." for town, n in (("Ashby", "48,300"), ("Marlowe", "41,900"), ("Carver", "39,100"))],
                      ["In 2024, Ashby served 412 meals.", "In 2025, Carver served 380 meals.", "In 2026, Marlowe served 295 meals."],
                      ["Ashby\t48,300", "Marlowe\t41,900", "Carver\t39,100"], ["Ashby homes 3,600", "Marlowe homes 2,400", "Carver homes 1,210"],
                      [f"In {town} the share rose to {n} percent in 2025." for town, n in (("Ashby", "48,3"), ("Marlowe", "41,9"), ("Carver", "39,1"))],
                      ["Ashby had 12,34,567 visits"] * 3, ["In 2024, Ashby served meals, and closed."] * 3, ["Ashby; 30 cooks; 412 meals"] * 3,
                      ["Cooks,Meals", "45,412", "38,380"], ["Town | Cooks | Meals", "Ashby | 30 | 412", "Carver | 12 | 380"]):
            for name in ("report.txt", "notes"):
                self.assertEqual(load(self.file(name, "\n".join(lines).encode()), "S1", None).pages, ["\n".join(lines)])

    def test_a_table_is_known_by_its_commas_whatever_its_name(self):
        for name, data, row in (("meals.txt", 'Town,Meals,Kind\n"Ashby, North",412,small\n"Carver, South",380,large\n', "Ashby, North  412  small"),
                                ("meals.csv", "2023,412,380\n2024,415,395\n2025,420,401\n", "2024  415  395"),
                                ("meals.csv", "Cooks,Meals\n45,412\n38,380\n", "45  412")):
            self.assertIn(row + "\t", load(self.file(name, data.encode()), "S1", None).pages[0].splitlines())

    def test_the_sign_between_the_cells_is_found(self):
        for sep in ";|\t":
            for name in ("visits.csv", "VISITS.TSV"):
                for more in ("", "Visits by town\n\n"):
                    data = more + f"Town{sep}Visits\nAshby{sep}48,300\nMarlowe{sep}41,9\nCarver{sep}39,100\n"
                    lines = load(self.file(name, data.encode()), "S1", None).pages[0].splitlines()
                    self.assertEqual(lines[-3:], ["Ashby  48,300\t", "Marlowe  41,9\t", "Carver  39,100\t"], (name, sep))
        data = "Town,Kind,Meals\nAshby,small;old,412\nCarver,large;new,380\n"
        self.assertIn("Ashby  small;old  412", load(self.file("a.csv", data.encode()), "S1", None).pages[0])

    def test_a_quotation_mark_left_open_is_text(self):
        rows = [f"Kitchen {i}{{0}}48,{i % 900 + 100}{{0}}open" for i in range(12000)]
        rows[3] = '"Large kitchen{0}48,777{0}open'
        for name, sep in (("a.csv", "\t"), ("b.txt", "\t")):
            s = load(self.file(name, "\n".join(rows).format(sep).encode()), "S1", None)
            self.assertEqual(s.error, "")
            lines = s.pages[0].splitlines()
            self.assertEqual(len(lines), 12000)
            self.assertEqual(lines[3].split(), ['"Large', "kitchen", "48,777", "open"])
            self.assertEqual(lines[4].split(), ["Kitchen", "4", "48,104", "open"])

    def test_it_is_text_in_a_comma_table_too(self):
        data = 'Town,Kind,Meals\nAshby,"large,412\n"Carver, North",small,380\nMarlowe,"5"" pans\nand pots",295\n'
        self.assertEqual(load(self.file("a.csv", data.encode()), "S1", None).pages[0].split("\t\n"),
                         ["Town  Kind  Meals", 'Ashby  "large  412', "Carver, North  small  380", 'Marlowe  5" pans and pots  295', ""])

    def test_a_quote_never_joins_two_rows(self):
        quote = "The kitchens of Ashby ... served 412 meals a day"
        for rows in (["Note,More", "The kitchens of Ashby closed in the long cold winter,but opened again", "those of Marlowe served 412 meals a day,and closed"],
                     ["Note", "The kitchens of Ashby closed in the long winter", "those of Marlowe served 412 meals a day"]):
            self.assertIsNone(load(self.file("a.csv", "\n".join(rows).encode()), "S1", None).quote_at(quote), rows)
        for row in ("The kitchens of Ashby closed in the long cold winter,but served 412 meals a day", "The kitchens of Ashby,served 412 meals a day,380"):
            self.assertIsNotNone(load(self.file("a.csv", f"Note,More\n{row}\nMarlowe,30".encode()), "S1", None).quote_at(quote), row)

    def test_its_rows_are_still_added_up(self):
        rows = ["Town,Kind,Meals"] + [f"{('Ashby', 'Carver')[i % 2]},kitchen {i},{i}" for i in range(300)]
        rows[5] = 'Ashby,"large kitchen,4'
        self.assertIn("Town Ashby | 150 rows | Meals 22,350", load(self.file("a.csv", "\n".join(rows).encode()), "S1", None).totals)

    def test_also_when_an_inch_mark_closes_it(self):
        for first, last in ((5, 200), (50, 90)):
            rows = ["Town,Kind,Meals"] + [f"{('Ashby', 'Carver')[i % 2]},kitchen {i},{i}" for i in range(300)]
            rows[first] = f"{('Carver', 'Ashby')[first % 2]},\"large kitchen,{first - 1}"
            rows[last] = f"{('Carver', 'Ashby')[last % 2]},pan of 5\",{last - 1}"
            s = load(self.file("a.csv", "\n".join(rows).encode()), "S1", None)
            self.assertEqual(s.totals.splitlines()[:2], ["All rows | 300 rows | Meals 44,850", "Town Ashby | 150 rows | Meals 22,350"])
            self.assertEqual(len(s.pages[0].splitlines()), 301)

    def test_json_and_web_pages_are_known_in_every_coding(self):
        for coding in ("utf-8-sig", "utf-16"):
            self.assertEqual(load(self.file("meals", '[{"town": "Ashby", "meals": 412}]'.encode(coding)), "S1", None).pages,
                             ["town=Ashby  |  meals=412"], coding)
            page = '<html><body><script src="a.js"></script><div id="root"></div></body></html>'.encode(coding)
            self.assertIn("script", load(self.file("page", page), "S1", None).error, coding)


class OtherProgramsOutput(unittest.TestCase):
    def test_is_read_as_utf_8_on_every_computer(self):
        """pdftotext writes UTF-8 whatever the computer's own coding is, and on Windows that is another one."""
        def on_windows(args, encoding="cp1252", errors="strict", **kw):
            return mock.Mock(stdout="“Ashby’s kitchens cost £12.5 million”\f".encode("utf-8").decode(encoding, errors))
        with mock.patch("causiva_check.sources.shutil.which", return_value="pdftotext"), \
                mock.patch("causiva_check.sources.subprocess.run", on_windows), \
                mock.patch.dict("os.environ", CAUSIVA_PDF_READER="poppler"):
            self.assertEqual(pdf_pages("report.pdf"), ['"Ashby\'s kitchens cost £12.5 million"'])


class ReadByManyAtOnce(unittest.TestCase):
    """A check works on many claims at once, and all of them read the same source."""
    def while_reading(self, read):
        """What a second reader gets while the first is half way through the pages."""
        class Halfway(list):
            first = True

            def __iter__(self):
                for i, page in enumerate(list.__iter__(self)):
                    if i == 1 and self.first:
                        self.first = False
                        got.append(read(s))
                    yield page
        got, s = [], Source("S1", "file", Halfway([OCR_MARK + "\nAshby 412", OCR_MARK + "\nCarver 380", OCR_MARK + "\nMarlowe 295"]))
        return got, read(s)

    def test_none_gets_half_a_source(self):
        for read in (lambda s: [ln for _, _, ln in s.all_lines()], lambda s: [s.is_ocr(p, 2) for p in (1, 2, 3)]):
            got, whole = self.while_reading(read)
            self.assertEqual(got, [whole])
            self.assertIn(len(whole), (3, 6))


class AddressesWithOtherLetters(Files):
    def asked(self, url):
        """The address the site is asked for, and the source."""
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("no answer")) as ask:
            s = load(url, "S1", str(self.tmp / "cache"))
        return (ask.call_args[0][0].full_url if ask.called else None), s

    def test_are_asked_for_the_way_a_browser_does(self):
        for url, sent in (("https://ashby.example/café?town=Mar–low#é", "https://ashby.example/caf%C3%A9?town=Mar%E2%80%93low#%C3%A9"),
                          ("https://bücher.example:8080/a b", "https://xn--bcher-kva.example:8080/a%20b"),
                          ("Https://ashby.example/visits", "Https://ashby.example/visits"),
                          ("https://ashby.example/caf%C3%A9?q=50%&a=(b),c;d", "https://ashby.example/caf%C3%A9?q=50%&a=(b),c;d")):
            got, s = self.asked(url)
            self.assertEqual(got and got.lower(), sent.lower())
            self.assertEqual((s.url, s.error), (url, "TimeoutError: no answer"))

    def test_one_that_browsers_and_python_spell_differently_is_not_opened(self):
        for url in ("https://stra\u00dfe.example/a", "https://b\u00fccher..example/a"):
            got, s = self.asked(url)
            self.assertEqual((got, s.error), (None, "this address can't be opened here; save the page and give the file"))


class WhereTheRecordGoes(Files):
    def check(self, out):
        err = io.StringIO()
        report = self.file("report.txt", b"Ashby has 3 kitchens with 40 cooks and 20 cooks, 60 in total.")
        with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(err), \
                mock.patch.object(cli, "run", wraps=cli.run) as ran:
            try:
                code = cli.main([report, "--no-find-sources", "--cache", str(self.tmp / "cache"), "-o", str(out)])
            except SystemExit as e:
                code = e.code
        return code, ran.called, err.getvalue(), printed.getvalue()

    def test_a_folder_that_is_not_there_is_made(self):
        out = self.tmp / "checks" / "ashby" / "record.json"
        self.assertEqual(self.check(out)[:2], (0, True))
        self.assertEqual(json.loads(out.read_text())["causiva"], "0.1")

    def test_a_place_that_cannot_be_written_is_said_before_the_check(self):
        (self.tmp / "folder").mkdir()
        for out in (self.tmp / "folder", Path(self.file("a.txt", b"Ashby")) / "record.json"):
            code, ran, err, _ = self.check(out)
            self.assertEqual((code, ran), (2, False), out)
            self.assertIn("can't be written", err)

    def test_half_a_letter_does_not_lose_the_record(self):
        out, real = self.tmp / "record.json", cli.run

        def with_half_a_letter(*args, **kw):
            rec, cost = real(*args, **kw)
            return {**rec, "title": "Ashby \ud83d"}, cost
        with mock.patch.object(cli, "run", with_half_a_letter):
            self.assertEqual(self.check(out)[0], 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["title"], "Ashby ?")

    def test_an_old_record_stays_when_the_new_one_cannot_be_saved(self):
        out = Path(self.file("record.json", b"old"))
        with mock.patch("causiva_check.cli.os.replace", side_effect=OSError(28, "No space left on device")):
            _, _, err, printed = self.check(out)
        self.assertEqual((out.read_bytes(), json.loads(printed)["causiva"]), (b"old", "0.1"))
        self.assertIn("No space left", err)
        self.assertEqual([f.name for f in self.tmp.glob("record*")], ["record.json"])

    def test_a_record_that_cannot_be_saved_after_all_is_printed(self):
        out = self.tmp / "gone" / "record.json"

        def run_and_lose_the_folder(*args, **kw):
            shutil.rmtree(out.parent)
            return run(*args, **kw)
        with mock.patch.object(cli, "run", run_and_lose_the_folder):
            code, _, err, printed = self.check(out)
        self.assertEqual((code, json.loads(printed)["causiva"]), (0, "0.1"))
        self.assertIn("can't be written", err)


class AReportThatCannotBeRead(Files):
    def reports(self):
        return self.word_file(), str(self.tmp / "missing.pdf"), self.file("empty.txt", b" \n")

    def test_is_an_error_not_an_empty_check(self):
        for report in self.reports():
            with self.assertRaises(Unreadable, msg=report) as e:
                run(report, [], cache=self.tmp / "cache", find_sources=False)
            self.assertIn("The report couldn't be read", str(e.exception))

    def test_the_command_says_so_and_writes_no_record(self):
        for report in self.reports():
            out, err, record = io.StringIO(), io.StringIO(), self.tmp / "record.json"
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main([report, "--no-find-sources", "--cache", str(self.tmp / "cache"), "-o", str(record)])
            self.assertEqual((code, out.getvalue(), record.exists()), (1, "", False), report)
            self.assertIn("couldn't be read", err.getvalue())

    def test_a_report_without_claims_is_a_check(self):
        rec, _ = run(self.file("letter.txt", b"Dear cooks, thank you for the soup."), [], cache=self.tmp / "cache", find_sources=False)
        self.assertEqual((rec["claims"], rec["not_checked"]), ([], []))


if __name__ == "__main__":
    unittest.main()
