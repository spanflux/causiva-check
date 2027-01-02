"""What a rule must leave to a reader, and text and links that are easily read wrong. All examples are made up."""
import tempfile
import time
import unittest
from pathlib import Path

from causiva_check import check, links
from causiva_check.exact import arithmetic, lookup
from causiva_check.extract import Claim
from causiva_check.sources import Source, _struck, html_text, load

S = "The kitchens of Ashby served {} meals in 2023."


def told(claim, source):
    c = Claim("C1", "number", claim, 1)
    return (lookup(c, Source("S1", "file", [source])) or {}).get("result")


class Certain(unittest.TestCase):
    def test_arithmetic_that_fits_is_no_result(self):
        for t in ("Ashby served 410, 520 and 600 meals while Marlowe averaged 510.", "The rent in Ashby rose 25% from $400 in 2015 to $500 in 2020 annually.",
                  "The rent in Ashby rose 25% from $400 in 2015 to $500 in 2020."):
            self.assertIsNone(arithmetic(Claim("C1", "number", t, 1)), t)
        self.assertEqual(arithmetic(Claim("C1", "number", "The rent in Ashby rose 35% from $400 in 2015 to $500 in 2020.", 1))["result"], "doesnt_match")

    def test_a_figure_that_is_taken_back_confirms_nothing(self):
        for after in ("The council now puts the figure at 380.", "The council has since put it at 380.", "A recount found 380.", "Recounted, the total is 380.",
                      "The number was 380 after a recount.", "It should read 380.", "That should be 380.", "The figure above is a typo.", "An audit put the total at 380.",
                      "The total is now 380.", "The figure has fallen to 380.", "Correction: 380.", "Update: 380.", "(Since corrected to 380.)",
                      "Auditors found that meals had been counted twice.", "Critics called this nonsense.",
                      "The state counted only 380 meals.", "State records show 380 meals.", "The final tally was 380 meals.", "Make that 380 meals.", "Ashby really served 380 meals.", "New figures show 380 meals.",
                      "The right count is three hundred and eighty.", "The report was withdrawn.", "The number is fake.", "The data were falsified.", "Okafor made up the number.", "Okafor miscounted.",
                      "The council apologised for the wrong number.", "Carver called the number a fabrication.", "The count is an overcount.", "Of them, 32 were never served.", "About 32 meals were double entries.",
                      "Scratch that.", "Please disregard the line above.", "Figures are provisional.", "(sic)", "Carver lied about it.", "The kitchens of Marlowe served 380 meals."):
            self.assertIsNone(told(S.format(412), f"{S.format(412)} {after} The halls are open."), after)
        self.assertIsNone(told(S.format(412), f"{S.format(412)}\n\n{S.format(380)}"))                       # it says both
        self.assertIsNone(told(S.format(412), f"{S.format(412)}\n\nThe halls are open.\n\nEditor's note: the 412 meals figure is wrong."))
        for after in ("The halls are open.", "Carver opened 21 new kitchens in 2022.", "Marlowe opened a kitchen in 2022."):
            self.assertEqual(told(S.format(412), f"{S.format(412)} {after} The halls are open."), "matches", after)

    def test_struck_out_text_is_not_read(self):
        text = lambda raw: html_text(raw)[1]
        for raw in ("<p><s>A note.<br>X 412</s></p><p>Open.</p>", "<s><p>X 412</p></s><p>Open.</p>", '<p><span style="text-decoration: line-through">X <span>4</span>12</span> Open.</p>',
                    "<div><del><p>X</p><p>412</p></del></div>Open."):
            self.assertEqual(text(raw), "Open.", raw)
        for raw in ("<p>Old <del>text</p><p>X 412</p>", "<p>Old <s>text</p><p>X 412</p>", "<p>Old <s>text</p><p>X 412 <s>no</s></p>", "<p>Old text</del></p><p>X 412</p>"):
            self.assertEqual(text(raw), "Old text\n\nX 412", raw)
        for raw in ("<p style='text-decoration:line-through'>X 412<p>Open.</p>", "<p><span style='text-decoration:LINE-THROUGH'>X</span>Open.</p>", "<p><span role='deletion'>X</span>Open.</p>"):
            self.assertEqual(text(raw), "Open.", raw)
        S_ = "style='text-decoration:line-through'"
        for raw in (f"<table><tr><td><p {S_}>Old<td>X 412<td><p>Open</table>", f"<ul><li><p {S_}>Old<li>X 412<li><p>Open</ul>", f"<div><p {S_}>Old</div>X 412<p>Open</p>", f"<p {S_}>Old <button><p>x</p></button>X 412</p>"):
            self.assertIn("X 412", text(raw), raw)
            self.assertTrue(_struck(raw)[1], raw)
        self.assertEqual(text("<article><p>X 412</p><footer>Correction: 380.</footer></article><footer>About us</footer><template>No</template>"), "X 412\n\nCorrection: 380.")
        self.assertEqual(text('<div><template shadowrootmode="open"><p>X 412</p></template></div><p>Open.</p>'), "X 412\n\nOpen.")
        self.assertEqual(text("<p>Open.</p><footer><p>Site</p><blockquote><p>q</p><footer>who</footer></blockquote><p>Menu</p></footer>"), "Open.")
        for style in ("text-decoration:none;/*line-through*/", "--x:line-through"):
            self.assertEqual(text(f"<p style='{style}'>Open.</p>"), "Open.")
        begun = time.time()
        html_text("<s>x" * 20000 + "</del>" * 20000)
        _struck("<script>var x='<style>a{}<\\/style>';" + "x" * 900 + "</script>line-through" * 400)
        _struck("<style>" * 20000 + "line-through")
        html_text("<nav>x" * 20000 + "</footer>" * 20000)
        self.assertLess(time.time() - begun, 2)

    def test_a_page_that_may_strike_out_more_confirms_nothing(self):
        said = S.format(412)
        for page, result in ((f"<p>{said}</p>", "matches"), (f"<p><s>{said}</p>", None), (f"<ul><li><del>{said}<li>Open.</ul>", None), (f"<style>.old{{text-decoration:line-through}}</style><p class='old'>{said}</p>", None)):
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "page.html"
                f.write_text(f"<!doctype html><html><head><title>Kitchens</title></head><body>{page}<p>The halls are open.</p></body></html>", encoding="utf-8")
                r = lookup(Claim("C1", "number", said, 1), load(str(f), "S1", None))
            self.assertEqual(r and r["result"], result, page)

    def test_a_level_on_a_scale_of_powers_is_no_amount(self):
        for t in ("Sound levels in Ashby rose 900% from 50 dB to 60 dB.", "Sound levels in Ashby rose 900% from 50 to 60 decibels."):
            self.assertIsNone(arithmetic(Claim("C1", "number", t, 1)), t)

    def test_a_source_that_takes_it_back_outweighs_one_that_does_not(self):
        said, more = S.format(412), " The halls are open every day of the week."
        def found(*texts, cited=""):
            doc = Source("D", "document", [said])
            r, _, note = check.check_claim(Claim("C1", "number", said, 1, cited=cited), doc, [Source(f"S{i}", "file", [t], file=f"/x/{i}.txt") for i, t in enumerate(texts, 1)])
            return r["result"] if r else None
        self.assertEqual(found(said + more), "matches")
        self.assertEqual(found(said + more, "The garden is big."), "matches")
        for other in (f"{said} This is false.", f"{said} {S.format(380)}", S.format(380)):
            self.assertIsNone(found(said + more, other), other)
        self.assertIsNone(found(said + more, "The garden is big.", cited="(2.txt)"))             # what it cites doesn't say so
        self.assertEqual(found(said + more, "The garden is big.", cited="(1.txt)"), "matches")

    def test_a_sign_behind_a_claim_can_be_the_mark_of_a_note(self):
        for mark in ("\u00b9", "\u2074", "*", " *", "†", " (note 14)", " (see note 14)", "[a]", " 14"):
            doc = Source("D", "document", [f"{S.format(412)}{mark}\n"])
            self.assertTrue(check._has_a_note(Claim("C1", "number", S.format(412), 1), doc), mark)
        self.assertFalse(check._has_a_note(Claim("C1", "number", S.format(412), 1), Source("D", "document", [S.format(412) + " Note that the halls are open."])))

    def test_links_cut_at_the_end_of_a_line(self):
        begun = time.time()
        text = "\n\n".join(f"See https://ashby.example/a/kitch{'abcdefghij'[i % 10]}{i}x\nmenus{i}.html and " + "the halls of Marlowe are open all day " * 25 for i in range(200))
        links.find_links(Source("D", "document", [text]), others={})
        self.assertLess(time.time() - begun, 1)
        begun = time.time()
        links.find_links(Source("D", "document", ["See https://ashby.example/x/\n" + "a/\n" * 20000]), others={})
        self.assertLess(time.time() - begun, 1)
        for text in ("[3] https://ashby.example/news/123\n4 Okafor, The halls of Marlowe.", "[3] https://ashby.example/news/visits\n4. Okafor, The halls of Marlowe."):
            others = {}
            links.find_links(Source("D", "document", [text]), others=others)
            self.assertEqual([x for v in others.values() for x in v], [], text)
        others = {}
        found = links.find_links(Source("D", "document", ["See http://ashby.example/docs/visits\nonline, and https://ashby.example/docs/visits\nonline."]), others=others)
        self.assertEqual((found, others.get(links.address(found[0]))), (["http://ashby.example/docs/visits"], ["http://ashby.example/docs/visitsonline"]))


if __name__ == "__main__":
    unittest.main()
