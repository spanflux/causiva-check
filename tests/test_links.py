import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from causiva_check import check
from causiva_check.links import cites, find_links, tidy
from causiva_check.sources import Source, load

REPORT = """Rents rose 12% in 2025 (see https://data.example.gov/rents.csv).
More at www.example.org/housing/report, and again at https://data.example.gov/rents.csv.
Share: https://www.facebook.com/sharer/sharer.php?u=x  mailto:me@example.com
"""


class FindLinks(unittest.TestCase):
    def test_text_links(self):
        doc = Source("D", "document", [REPORT])
        self.assertEqual(find_links(doc), ["https://data.example.gov/rents.csv",
                                           "https://www.example.org/housing/report"])

    def test_one_address_with_http_and_https_is_one_link(self):
        doc = Source("D", "document", ["See https://www.example.org and http://www.example.org/ for http://b.example.org/x."])
        self.assertEqual(find_links(doc), ["https://www.example.org", "http://b.example.org/x"])

    def test_tidy(self):
        self.assertEqual(tidy("https://a.org/x)."), "https://a.org/x")
        self.assertEqual(tidy("https://en.wikipedia.org/wiki/A_(b)"), "https://en.wikipedia.org/wiki/A_(b)")
        self.assertEqual(tidy("https://twitter.com/intent/tweet?x=1"), "")
        self.assertEqual(tidy("https://localhost"), "")
        self.assertEqual(tidy("https://7www.example.org/a"), "https://www.example.org/a")

    def test_a_link_through_googles_redirect_page_is_the_real_one(self):
        # what a link becomes when a document is exported from Google Docs
        self.assertEqual(tidy("https://www.google.com/url?q=https://example.org/grants/%3Fyear%3D2025&sa=D&source=docs"),
                         "https://example.org/grants/?year=2025")
        self.assertEqual(tidy("https://www.google.com/url?sa=t&url=https%3A%2F%2Fexample.org%2Freport.pdf"),
                         "https://example.org/report.pdf")
        self.assertEqual(tidy("https://www.google.com/search?q=rent"), "https://www.google.com/search?q=rent")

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

    def test_the_links_of_a_web_page_are_the_ones_a_reader_can_click(self):
        styles = "".join(f'<link rel="stylesheet" href="https://cdn.example.com/{i}.css">' for i in range(30))
        menu = "<nav>" + "".join(f"<a href='https://menu.example.com/{i}'>Page {i}</a>" for i in range(30)) + "</nav>"
        cited = '<a class="note" href="https://ashby.example/data?year=2025&amp;town=3">source</a><a href="/about">About</a><a>x</a>'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.html"
            for coding in ("utf-8", "utf-16"):
                path.write_text(f"<html><head>{styles}</head><body>{menu}<p>Ashby served 412 meals ({cited}).</p></body></html>", coding)
                self.assertEqual(find_links(load(str(path), "D", None), path), ["https://ashby.example/data?year=2025&town=3"])


class WhatACitationNames(unittest.TestCase):
    """A link is named only as a whole: /visits is not cited by a claim that cites /visits-2025."""
    def named(self, cited, **kw):
        return cites(cited, Source("S1", "web", ["Text."], **kw))

    def test_a_whole_link(self):
        for cited in ("(https://ashby.example/visits)", "(Visits, http://www.ashby.example/visits/).", "https://Ashby.example/visits#may",
                      "(ashby.example/visits)", "see www.ashby.example/visits, page 2"):
            self.assertTrue(self.named(cited, url="https://ashby.example/visits"), cited)

    def test_the_beginning_of_another_link_is_not_named(self):
        cited = "(https://ashby.example/visits-2025)"
        for url in ("https://ashby.example/visits", "https://ashby.example", "https://www.ashby.example/", "https://by.example/visits-2025"):
            self.assertFalse(self.named(cited, url=url), url)

    def test_a_file_or_a_title_in_whole_words(self):
        self.assertTrue(self.named("(menus.csv)", file="/tmp/menus.csv"))
        self.assertFalse(self.named("(town-menus.csv)", file="/tmp/menus.csv"))
        self.assertTrue(self.named("(Okafor, Kitchens of the County, 2023)", title="Kitchens of the County"))
        self.assertFalse(self.named("(Okafor, Town Menus, 2023)", title="Town Menu"))

    def test_the_home_page_of_the_author_is_not_the_cited_work(self):
        self.assertFalse(self.named("(Ashby Institute, 2023)", title="Ashby Institute", url="https://ashby.example"))

    def test_a_link_cut_at_a_line_end_is_not_the_page_it_begins_with(self):
        for cited in ("(Okafor, 2023, https://ashby.example/visits/ 2025)", "(https://ashby.example/visits /2025)", "(ashby.example/visits/ 2025)",
                      "(https://marlowe.example/? ashby.example/visits)", "(https://ashby.example/visits- 2025)"):
            self.assertFalse(self.named(cited, url="https://ashby.example/visits/"), cited)
        self.assertTrue(self.named("(https://ashby.example/visits/, page 2)", url="https://ashby.example/visits/"))

    def test_a_link_cut_at_a_hyphen_is_joined_as_find_links_does(self):
        text = "(Okafor, 2023, https://ashby.example/visits-\n2025-\nmay)"
        url, = find_links(Source("D", "document", [text]))
        self.assertTrue(self.named(" ".join(text.split()), url=url))

    def test_nothing_is_named_without_a_citation(self):
        self.assertFalse(self.named("", url="https://ashby.example", title="Menus"))


class WhatACitationNamesOfTheFoundPages(unittest.TestCase):
    """A page that only stands in the report as a link is the cited one when its link or its title is cited, and never because
    it bears the name of the organisation a claim cites."""
    def named(self, cited, title="Kitchens of the County", url="https://ashby.example/kitchens", found=True):
        return cites(cited, Source("S1", "web", ["Text."], url=url, title=title, found=found))

    def test_the_name_of_an_organisation(self):
        name = "Ashby Institute"
        for cited in ("(A, 2023)", "(see A, 2023)", "(A, n.d.)", "(e.g., A, 2023)", "(Okafor & A, 2023)", "(Marlowe, 2021; see also A, 2023)",
                      "(Marlowe, 2021; A, 2023)", "(Marlowe, 2021, A, 2023)", "(A et al., 2023)", "(based on A, 2023)", "(A and Carver, 2023)",
                      "A", "Marlowe; A", "A analysis of the count", "Authors' count based on A 2023"):
            for url in ("https://ashby.example", "https://ashby.example/home"):
                self.assertFalse(self.named(re.sub(r"\bA\b", name, cited), name, url), cited)

    def test_a_title_in_quotation_marks_or_after_the_year(self):
        for cited in ('(Okafor, "Kitchens of the County," 2023)', "(Okafor, 2023, Kitchens of the County)", "Okafor (2023). Kitchens of the County.",
                      "(Okafor, 2023a: Kitchens of the County)", "(Okafor, “Kitchens of the County”)"):
            self.assertTrue(self.named(cited), cited)
            self.assertFalse(self.named(cited, url="https://ashby.example/"), cited)        # a home page is no work
        self.assertFalse(self.named("(Okafor, 2023, Kitchens of the County-Seat)"))

    def test_a_source_the_user_gave_is_known_by_its_title_anywhere(self):
        self.assertTrue(self.named("(Okafor, Kitchens of the County, 2023)", found=False))
        self.assertFalse(self.named("(Okafor, Kitchens of the County, 2023)"))


class LinksCutAtALineEnd(unittest.TestCase):
    """A link that goes on in the next line is opened as a whole when nothing else can stand there, and as it is otherwise."""
    HOST = "https://ashby.example/"

    def links(self, text, clicked=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.html"
            path.write_text("".join(f'<a href="{u}">source</a>' for u in clicked))
            return find_links(Source("D", "document", [text]), path)

    def test_the_rest_can_only_be_that_of_an_address(self):
        for first, rest in (("reports/", "visits-2031.html"), ("reports/", "visits-2031.pdf"), ("reports/", "2031/visits/"), ("", "kitchens-of-the-town-in-2031"),
                            ("marlowe/kitch", "ens.html"), ("marlowe/kitch", "ens.php?town=3"), ("visits?", "town=3"),
                            ("visits?town=3&", "year=2031"), ("marlowe/kitch", "ens?town=3"), ("visits", "/2031"), ("visits", "?town=3"),
                            ("reports/", "town%20visits"), ("reports/car-", "ver-visits.html"), ("reports/", "Visits-2031.html")):
            for before, after in (("Source: ", "\nAshby served 412 meals."), ("(see ", "). Ashby served 412 meals."), ("", " (May 2031)")):
                text = f"{before}{self.HOST}{first}\n   {rest}{after}"
                self.assertEqual(self.links(text), [self.HOST + first + rest], text)

    def test_a_link_cut_twice(self):
        self.assertEqual(self.links(f"See {self.HOST}reports/\n2031/visits/\nkitchens.html, page 3."), [self.HOST + "reports/2031/visits/kitchens.html"])

    def test_a_sentence_or_another_entry_may_start_there(self):
        for first, rest in (("", "visits rose by 5%"), ("", "and/or the town hall"), ("", "mid-2031 it closed"), ("", "state-of-the-art menus"), ("", "12-to-14-year-olds"), ("", "town_visits"), ("", "12"),
                            ("", "12/31/2031"), ("", "Kitchens"), ("", "marlowe.example/visits/"), ("", "marlowe.example"), ("", "www.marlowe.example/a.html"),
                            ("", "https://marlowe.example/a.html"), ("", "cook_one@ashby.example"), ("visits", "menus.csv"), ("visits", "town_menus"),
                            ("visits.html", "menus.html"), ("visits.", "menus.html"), ("visits", "kitchens-of-the-town"), ("visits", "and closed"),
                            ("", "#kitchens"), ("visits", "/ 412 meals"), ("visits", "\nmenus.html")):
            text = f"See {self.HOST}{first}\n{rest}"
            self.assertEqual(self.links(text)[0], tidy(self.HOST + first), text)
        self.assertEqual(self.links("See https://ashby.example\nmenus.html"), ["https://ashby.example"])

    def test_a_file_name_of_its_own_may_start_there(self):
        for first, rest in (("visits", "menus.html"), ("kitchens", "index.html is the start page"), ("town/visits", "menus-2031.php?town=3"), ("town-visits", "2031.html"),
                            ("visits", "map.html shows the visits to each town"), ("data", "base.html, the database of the town's data"),
                            ("data/", "visits.csv   one row per visit\nmenus.csv   one row per meal"), ("data/", "visits.csv\n  menus-2031.csv"), ("data/", "visits.html, menus.html")):
            text = f"Data: {self.HOST}{first}\n{rest}"
            self.assertEqual(self.links(text), [self.HOST + first], text)
            if first[-1] != "/":                                # a citation with a link that may be cut names no page
                self.assertTrue(cites(" ".join(text.split()), Source("S1", "web", ["Text."], url=self.HOST + first)), text)

    def test_a_word_of_the_report_is_cut_before_the_end_of_a_file_name(self):
        text = f"Ashby has 30 kitchens.\nSource: {self.HOST}marlowe/kit\nchens.html"
        self.assertEqual(self.links(text), [self.HOST + "marlowe/kitchens.html"])
        self.assertTrue(cites("(" + " ".join(text.split("Source: ")[1].split()) + ")", Source("S1", "web", ["Text."], url=self.HOST + "marlowe/kitchens.html")))

    def test_the_whole_link_stands_elsewhere_in_the_report(self):
        for first, rest in (("marlowe/kitch", "ens"), ("reports/", "visits"), ("marlowe/", "kitch\nens"), ("marlowe/k", "itch\nens.")):
            whole = self.HOST + first + rest.replace("\n", "").rstrip(".")
            self.assertEqual(self.links(f"Source: {self.HOST}{first}\n{rest}\nIn 2031 it closed.", [whole]), [whole], rest)
            self.assertEqual(self.links(f"{self.HOST}{first}\n{rest}\nIn 2031 it closed. See {whole} too."), [whole], rest)
        self.assertEqual(self.links(f"See {self.HOST}\nvisits rose", [self.HOST + "visits-2031"]), [self.HOST, self.HOST + "visits-2031"])

    def test_a_citation_names_the_link_that_was_opened(self):
        for cut in ("reports/\nvisits-2031.html", "marlowe/kitch\nens.html", "visits\n?town=3"):
            text = f"(Okafor, 2031, {self.HOST}{cut})"
            url, = self.links(text)
            self.assertTrue(cites(" ".join(text.split()), Source("S1", "web", ["Text."], url=url, found=True)), cut)
        cited = f"(Okafor, 2031, {self.HOST}marlowe/kitch ens)"
        self.assertTrue(cites(cited, Source("S1", "web", ["Text."], url=self.HOST + "marlowe/kitchens", found=True)))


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


class ALinkThatMayBeCut(unittest.TestCase):
    """A link at the end of a line can go on in the next one. It is opened as it was read; only when the site says that it has no
    such page is the other reading tried."""
    AT = "https://ashby.example/docs/"

    def opened(self, text, pages, missing="HTTPError: HTTP Error 404: Not Found"):
        """(the addresses asked for, in order; the sources that come back). pages: the addresses that exist."""
        asked = []

        def load(url, sid, cache, kind="web", timeout=0):
            asked.append(url)
            return Source(sid, kind, ["The kitchens of Ashby served 412 meals."], url=url) if url in pages else Source(sid, kind, [], url=url, error=missing)
        with mock.patch.object(check, "load", load):
            out = check.found_sources(Source("D", "document", [text]), None, [], Path("cache"), 3)
        return sorted(asked), [(s.id, s.url, bool(s.error), s.found) for s in out]

    def test_the_next_line_is_tried_when_there_is_no_such_page(self):
        asked, out = self.opened(f"See {self.AT}kitch\nens for more.", [self.AT + "kitchens"])
        self.assertEqual(asked, [self.AT + "kitch", self.AT + "kitchens"])
        self.assertEqual(out, [("S3", self.AT + "kitchens", False, True)])

    def test_the_link_without_the_next_line_is_tried_when_there_is_no_such_page(self):
        asked, out = self.opened(f"See {self.AT}kitch\nmenus.html for more.", [self.AT + "kitch"])
        self.assertEqual(out, [("S3", self.AT + "kitch", False, True)])

    def test_nothing_else_is_asked_for_when_the_page_is_there_or_the_site_refuses(self):
        text = f"See {self.AT}visits\nonline and {self.AT}towns."
        self.assertEqual(self.opened(text, [self.AT + "visits", self.AT + "towns"])[0], [self.AT + "towns", self.AT + "visits"])
        for refused in ("HTTPError: HTTP Error 403: Forbidden", "HTTPError: HTTP Error 503: Service Unavailable", "TimeoutError: timed out"):
            asked, out = self.opened(text, [self.AT + "towns"], refused)
            self.assertEqual(asked, [self.AT + "towns", self.AT + "visits"])
            self.assertEqual(out, [("S3", self.AT + "visits", True, True), ("S4", self.AT + "towns", False, True)])

    def test_a_link_that_is_gone_is_listed_as_it_is_printed(self):
        self.assertEqual(self.opened(f"See {self.AT}visits\nonline.", [])[1], [("S3", self.AT + "visits", True, True)])

    def test_one_link_cited_many_times_takes_one_place_and_few_requests(self):
        words = "a b c d e f g h i k l m n o p q r s t u v w x y z".split()
        text = "\n".join(f"{n}. {self.AT}visits\n{w}lso" for n, w in enumerate(words * 2, 1)) + f"\nThe towns: {self.AT}towns."
        asked, out = self.opened(text, [self.AT + "towns"])
        self.assertIn(self.AT + "towns", [u for _, u, error, _ in out if not error])
        self.assertLessEqual(len(asked), 8)

    def test_no_other_site_is_asked(self):
        for text in ("Data: https://ashby.example\n.json files.", "https://ashby.example\n.evil.example/docs", "https://ashby.example\nmenus.example", f"{self.AT}visits\n@evil.example/x"):
            for url in self.opened(text, [])[0]:
                self.assertRegex(url, r"^https://ashby\.example(?:/|$)", text)

    def test_a_long_report_is_read_quickly(self):
        text = " ".join(f"The kitchens of Ashby served {n} meals in 2031, as the council said in {self.AT}visits/{n}\nand in the hall of Marlowe." for n in range(900))
        start = time.time()
        find_links(Source("D", "document", [text]), others={})
        self.assertLess(time.time() - start, 3)


class SourceLines(unittest.TestCase):
    def test_a_link_cut_at_the_line_end_goes_on_in_the_next_line(self):
        from causiva_check.extract import source_note
        self.assertEqual(source_note("Visits\nSource: Okafor, https://ashby.example/\nvisits-2025 (May 2025)\n"), "Okafor, https://ashby.example/visits-2025")
        self.assertEqual(source_note("Source: Okafor, https://ashby.example/visits\nThe next line\n"), "Okafor, https://ashby.example/visits")


class PageRanges(unittest.TestCase):
    def test_a_range_either_way_round(self):
        from causiva_check.cli import _pages
        self.assertEqual(_pages("3, 7-5"), {3, 5, 6, 7})


if __name__ == "__main__":
    unittest.main()
