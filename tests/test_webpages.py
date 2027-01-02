"""Web pages that open but have nothing in them to read: their text is drawn by scripts, or they ask for cookies.
Read as they are, they look like sources that don't support a claim, and a right claim would get "No source found"."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_pdftext import small_pdf  # noqa: E402

from causiva_check import judge
from causiva_check.check import run
from causiva_check.sources import clean, html_text, load

SCRIPT = '<script src="/js/main.js"></script>'
MENU = "<div>" + "<p>Explore the library's programs, events and reading lists for every age.</p>" * 14 + "</div>"


def page(body, scripts=SCRIPT):
    return f"<!doctype html><html><head><title>Library visits</title>{scripts}</head><body>{body}</body></html>"


class Pages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def read(self, html):
        f = self.tmp / "page.html"
        f.write_text(html, encoding="utf-8")
        return load(str(f), "S1", None)

    def error(self, html):
        return self.read(html).error


class NothingToRead(Pages):
    def test_a_page_drawn_by_scripts_is_not_read(self):
        self.assertIn("script", self.error(page("<h1>Library visits</h1><div></div>")))

    def test_even_with_a_menu_and_a_footer_around_it(self):
        self.assertIn("script", self.error(page(MENU + '<div class="visits-app-component" id="snapshot" data-year="2025"></div>')))

    def test_a_short_page_with_its_text_in_it_is_read(self):
        text = "<p>The library had 48,300 visits in 2025, up from 41,900 in 2024.</p>"
        self.assertEqual(self.error(page(text, scripts="")), "")
        self.assertEqual(self.error(page(text + MENU)), "")

    def test_a_long_page_with_a_chart_drawn_by_scripts_is_read(self):
        self.assertEqual(self.error(page(MENU * 3 + '<div id="visits-app"></div>')), "")

    def test_a_page_that_only_asks_for_cookies_is_not_read(self):
        self.assertIn("cookies", self.error(page("<p>Error</p><p>Cookies are not enabled for this website. Cookies must "
                                                 "be enabled in order to sign in.</p>", scripts="")))

    def test_a_right_claim_that_cites_such_a_page_is_not_checked(self):
        (self.tmp / "visits.html").write_text(page("<h1>Library visits</h1><div></div>"), encoding="utf-8")
        (self.tmp / "report.txt").write_text("The library had 48,300 visits in 2025 (visits.html).\n")
        with mock.patch.object(judge, "_call_anthropic", side_effect=AssertionError("no AI is needed here")):
            rec, _ = run(str(self.tmp / "report.txt"), [str(self.tmp / "visits.html")], cache=self.tmp / "cache", ai="anthropic")
        self.assertEqual(rec["claims"], [])
        self.assertEqual([c["reason"] for c in rec["not_checked"]], ["source_unavailable"])

    def test_a_short_page_with_a_sentence_and_a_script_is_read(self):
        text = "<h1>Visits</h1><p>The Ashby library had 48,300 visits\nin 2025, up from 41,900 in 2024.</p>"
        self.assertEqual(self.error(page(text)), "")
        self.assertEqual(self.error(page(text + "<p>Enable cookies for a better visit.</p>")), "")

    def test_a_sentence_about_the_visit_is_not_the_text_of_a_page(self):
        for text in ("Your browser will be sent on in 30 seconds.", "The server answered with error code 1020 for this page.",
                     "Please call 555 0123 if this page stays empty."):
            self.assertIn("script", self.error(page(f"<p>{text}</p>")), text)
        self.assertIn("script", self.error(page('<p>Explore the 412 meals of Ashby here.</p><div id="root"></div>')))
        self.assertIn("script", self.error(page("").replace("<title>", '<meta name="description" content="Ashby served 412 meals in '
                                                                       'its library."><title>')))


    def test_an_app_that_was_not_drawn_is_known_by_its_empty_box(self):
        spinner = '<div id="root"><div class="spinner"><div></div></div></div>'
        for text in ("Ashby Libraries Ltd is registered in England and Wales, number 1234567.", "Open Monday to Friday from 9.30 to 17.30.",
                     "Ashby Libraries Ltd, 412 Marlowe Street, Carver."):
            for box in (spinner, "<app-root></app-root>", '<main class="app"><noscript>Ashby</noscript></main>'):
                self.assertIn("script", self.error(page(f"{box}<p>{text}</p>")), (box, text))
        self.assertEqual(self.error(page('<div id="root"><div>Ashby served 412 meals in 2025.</div></div>')), "")

    def test_a_box_with_app_somewhere_in_its_name_is_not_one(self):
        for box in ('<div class="app-store-badge"></div>', '<div class="mobile app"></div>'):
            for text in ("<p>Ashby served 412 meals in 2025.</p>", "<p>Explore the programs and events for every age.</p>" * 20):
                self.assertEqual(self.error(page(text + box)), "", box)

    def test_a_short_page_is_read_when_one_sentence_states_a_figure(self):
        for text in ("Ashby served 412 meals in 2025.[3]", "Ashby served 412 meals in 2025 at the request of the town.",
                     "The kitchens of Ashby answered 380 phone calls in 2025."):
            self.assertEqual(self.error(page(f"<p>{text}</p>")), "", text)


class OneFormAroundThePage(Pages):
    """Many government sites put the whole page in one <form>."""
    def test_its_text_is_read(self):
        s = self.read(page('<form id="aspnetForm"><h1>Visits</h1><p>The Ashby library had 48,300 visits in 2025.</p>'
                           '<select><option>Carver<option>Marlowe</select>' + MENU * 2 + "</form>"))
        self.assertEqual(s.error, "")
        self.assertIn("The Ashby library had 48,300 visits in 2025.", s.pages[0])
        self.assertNotIn("Carver", s.pages[0])

    def test_a_part_left_open_ends_with_the_part_around_it(self):
        text = "<p>The Ashby library had 48,300 visits in 2025.</p>"
        for before in ("<nav><svg><path></nav>", "<form>", "<nav></footer>Menu</nav>"):
            s = self.read(page(before + text))
            self.assertEqual(s.pages[0].split("\n")[-1], "The Ashby library had 48,300 visits in 2025.", before)
            self.assertNotIn("Menu", s.pages[0])


class TextStruckOut(Pages):
    def test_it_is_not_what_the_page_says(self):
        for tag in ("del", "s", "strike"):
            text = self.read(page(f"<p>The kitchens of Ashby served <{tag}>412</{tag}> <ins>300</ins> meals in 2031.</p><p>The ovens are old.</p>")).pages[0]
            self.assertNotIn("412", text)
            self.assertIn("300 meals in 2031.", text)

    def test_a_sign_left_open_ends_with_its_paragraph(self):
        for tag in ("s", "strike"):
            text = self.read(page(f"<p>The kitchens served <{tag}>412 meals.</p><p>The ovens of Ashby are old.</p>")).pages[0]
            self.assertIn("The ovens of Ashby are old.", text)


class RefusedByTheSite(Pages):
    """A site's answer to an automated request, and a short page that only has one of its words in it."""
    def read(self, html, kind="text/html"):
        answer = mock.MagicMock()
        answer.__enter__.return_value = answer
        answer.read.return_value = html if isinstance(html, bytes) else html.encode("utf-8")
        answer.headers = {"Content-Type": kind}
        with mock.patch("urllib.request.urlopen", return_value=answer):
            return load(f"https://ashby.example/{abs(hash(html))}", "S1", str(self.tmp / "cache"))

    def test_the_answers(self):
        for text in ("<h1>403 - Forbidden: Access is denied.</h1>", "<h1>Forbidden</h1><p>You have no permission to open this.</p>",
                     "<p>Request forbidden by administrative rules.</p>", "<p>Please complete the CAPTCHA to go on.</p>",
                     "<title>Just a moment...</title><p>Checking your browser. This takes up to 30 seconds.</p>",
                     "<h1>Forbidden</h1><p>You don't have permission to access /reports/412.html on this server.</p>",
                     "<h1>Access denied</h1><p>You have opened too many pages, please try again in 24 hours.</p>",
                     "<h1>Access denied</h1><p>Some visits are stopped here to keep out automated traffic.</p>",
                     "<h1>Are you a robot?</h1><p>Our system has seen 412 page views from your network today.</p>"):
            self.assertIn("refused", self.error(page(text, scripts="")), text)

    def test_a_short_page_is_not_an_answer(self):
        for text in ("<p>The Ashby library closed its kitchen.</p><p>This site is protected by reCAPTCHA.</p>",
                     "<p>The Ashby library closed its kitchen.</p><p>This site is protected by hCaptcha.</p>",
                     "<p>The Ashby library closed its kitchen.</p><p>This site uses Google reCAPTCHA.</p>",
                     "<p>Smoking is forbidden in the building.</p>", "<p>Smoking is forbidden.</p>",
                     "<p>The library had 48,300 visits in 2025.</p><p>Food is forbidden.</p>"):
            self.assertEqual(self.error(page(text, scripts="")), "", text)

    def test_in_doubt_the_page_is_read_and_the_record_says_so(self):
        s = self.read(page("<p>The kitchens of Ashby closed in spring. Access denied to the cooks.</p>", scripts=""))
        self.assertEqual((s.error, s.record()["note"]), ("", "a short page that also speaks of a refused visit"))

    def test_a_pdf_is_never_an_answer(self):
        s = self.read(small_pdf([(72, 700, "Access denied: Ashby turned away 412 cooks in 2025.")]), "application/pdf")
        self.assertEqual((s.error, len(s.pages)), ("", 1))


class RunTogether(unittest.TestCase):
    """Two boxes side by side on the page, with no space between them in its code."""
    def text(self, body):
        return html_text(f"<html><body><p>{body}</p></body></html>")[1]

    def test_boxes_side_by_side_are_two_words(self):
        self.assertEqual(self.text("<time>Published Nov 14 2025</time><span>7:00 AM EST</span><time>Updated Nov 15 2025</time>"),
                         "Published Nov 14 2025 7:00 AM EST Updated Nov 15 2025")

    def test_one_word_in_two_styles_stays_one_word(self):
        for body, text in (("<span>T</span>he town", "The town"), ("CO<sub>2</sub> fell", "CO2 fell"), ("90 km<sup>2</sup>", "90 km2"),
                           ("up <b>12</b>% to <b>$1</b>,250", "up 12% to $1,250"), ("the <i>break</i>fasts", "the breakfasts"),
                           ("$1.<b>2M</b> spent", "$1.2M spent")):
            self.assertEqual(self.text(body), text)

    def test_the_mark_of_a_note_is_no_part_of_the_figure_before_it(self):
        for body, text in (("412<sup>3</sup> meals", "412 meals"), ('412<sup><a href="#n3">3</a></sup> meals', "412 meals"),
                           ("12.5<sup>1</sup> million", "12.5 million"), ("in 2024.<sup>12</sup> The next", "in 2024. The next"),
                           ("45%<sup>12</sup> of cooks", "45% of cooks"), ("412<sup>3,4</sup> meals", "412 meals"),
                           ("$412<sup>b</sup>", "$412"), ("<sup>3</sup>412 meals", "3 412 meals"),
                           ("412<sup>3 </sup>meals", "412 meals"), ("412<sup> </sup>meals", "412 meals"),
                           ("12.5<sup>6.</sup> Days", "12.5 Days"), ("412<sup>3;4</sup> meals", "412 meals"),
                           ("$3.2 million<sup>3</sup> on meals", "$3.2 million on meals"), ("30 percent<sup>3</sup> of", "30 percent of"),
                           ("$3.2 <b>million</b><sup>b</sup>", "$3.2 million")):
            self.assertEqual(self.text(body), text)

    def test_nor_are_two_marks(self):
        for marks in ('<sup><a href="#6">6</a><a href="#7">7</a></sup>', "<sup>6</sup><sup>7</sup>", "<sup>6</sup>,<sup>7</sup>",
                      "<sup><a>6</a>,<a>7</a></sup>", "<sup>6</sup><sup>,</sup><sup>7</sup>"):
            self.assertEqual(self.text(f"an average of 12.5{marks} days").replace(",", ""), "an average of 12.5 days", marks)
        self.assertEqual(self.text("10<sup>6</sup><sup>7</sup> meals"), "10^6 7 meals")
        self.assertEqual(self.text("the end of 412<sup>3</sup>"), "the end of 412")

    def test_the_scale_of_a_price_stays(self):
        for body, text in (("$412<sup>m</sup> in 2024", "$412m in 2024"), ("$20<sup>m</sup>", "$20m"), ("£412<sup>k</sup>", "£412k")):
            self.assertEqual(self.text(body), text)

    def test_a_power_is_no_part_of_it_either(self):
        for body, text in (("10<sup>6</sup> meals", "10^6 meals"), ("$45<sup>b</sup>", "$45^b"), ("the 5<sup>th</sup> town", "the 5th town"),
                           ("2<sup>1</sup>/<sub>2</sub>", "2^1/2"), ("412<sup>1/2</sup>", "412^1/2")):
            self.assertEqual(self.text(body), text)

    def test_raised_figures_written_as_letters(self):
        for text, want in (("412³ meals", "412 meals"), ("2024.¹² The next", "2024. The next"), ("10⁶ meals", "10^6 meals"),
                           ("90 km²", "90 km2"), ("2026-2050²", "2026-2050"), ("$3.2 million³ on", "$3.2 million on"),
                           ("in 2024\n¹ Cooks", "in 2024\n1 Cooks")):
            self.assertEqual(clean(text), want)

    def test_a_right_claim_matches_a_figure_with_a_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(page("<p>The Ashby library served 412<sup>3</sup> meals in 2024.</p>" + MENU))
            (Path(tmp) / "report.txt").write_text("The Ashby library served 412 meals in 2024.\n")
            rec, _ = run(str(Path(tmp) / "report.txt"), [str(Path(tmp) / "page.html")], cache=Path(tmp) / "cache")
        self.assertEqual([(c["result"], c["evidence"][0]["quote"]) for c in rec["claims"]],
                         [("matches", "The Ashby library served 412 meals in 2024.")])


if __name__ == "__main__":
    unittest.main()
