"""Load the document and its sources as page-numbered text: PDF files, web pages (HTML or PDF), JSON and plain
text. A copy of every web source is kept in a cache folder, so every quote used as evidence can be checked
word for word later. Nothing is sent anywhere except the request for the URL itself."""
import hashlib
import html
import json
import os
import re
import shutil
import ssl
import subprocess
import threading
import unicodedata
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit

from .numbers import find_numbers, meaningful
from .textmatch import quoted, share
from .totals import add_up, csv_rows, separator

UA = "Mozilla/5.0 (compatible; causiva-check/0.1; +https://causiva.io)"
MAX_BYTES = 50 * 1024 * 1024
NO_TEXT = "no readable text (it may be scanned or an image)"


@dataclass
class Source:
    id: str
    kind: str                 # document | file | web
    pages: list               # text of each page (one page for a web page)
    title: str = ""
    url: str = ""
    file: str = ""
    sha256: str = ""
    retrieved: str = ""
    error: str = ""
    doubt: str = ""           # what may be wrong with a page that was read all the same
    images: str = ""          # "ocr" when images were read, "not read" when the PDF has images and OCR is missing
    found: bool = False       # found in the document's own links, not given by the user
    web_page: bool = False    # a page of a website, or a saved copy of one: each line of its text is a paragraph
    lines: list = field(default_factory=list, repr=False)   # [(page, line no, text)] built on demand
    picture_pages: list = field(default_factory=list)         # pages that hold a picture big enough to be a table or chart
    data: bytes = field(default=b"", repr=False)              # the report's own PDF, so the AI step can read one of its pages
    readings: dict = field(default_factory=dict, repr=False)  # page -> what the AI read in its pictures
    locks: dict = field(default_factory=dict, repr=False)     # page or source text -> lock, so each is sent once first
    sent: set = field(default_factory=set, repr=False)        # source texts the AI step has sent for this document

    ocr_from: dict = field(default_factory=dict, repr=False)  # page -> line number of the OCR marker
    blocks: list = field(default_factory=list, repr=False)    # the report's text boxes per page, in reading order
    pieces: list = field(default_factory=list, repr=False)    # [(page, text)] the passages the AI step picks from
    figures: dict = field(default_factory=dict, repr=False)   # text of a line or passage -> its figures, read once
    totals: str = ""                                          # the sums of a large data file's rows, added up here
    rows: dict = field(default=None, repr=False)              # page -> its table rows, read once
    said: dict = field(default_factory=dict, repr=False)      # page -> its sentences, read once
    vocabulary: set = field(default=None, repr=False)         # its words as written, read once
    odd: list = field(default=None, repr=False)               # the report's table figures that don't fit the others
    struck: bool = False                                      # a web page that may show more text struck out than could be found
    saved: str = ""                                           # where the saved copy of a PDF is
    columns: dict = field(default_factory=dict, repr=False)   # page -> its text box by box, read when first needed

    def by_column(self, page):
        """The page's text one text box after another. The lines in .pages run across the whole page, so on a page set in
        columns they mix a sentence with the text beside it. "" for anything but a PDF."""
        if page <= len(self.blocks):
            return "\n".join(self.blocks[page - 1])
        if not self.saved:
            return ""
        with self.locks.setdefault(("columns", page), threading.Lock()):
            if page not in self.columns:
                try:
                    from .pdflayout import pdfminer_blocks
                    self.columns[page] = clean("\n".join(pdfminer_blocks(self.saved, pages=[page])[0]))
                except Exception:  # noqa: BLE001 - without the text boxes only the lines are searched
                    self.columns[page] = ""
            return self.columns[page]

    def has_word(self, word):
        """True when the source uses the word in just these letters, capitals included."""
        if self.vocabulary is None:
            self.vocabulary = set(re.findall(r"[\w'’-]+", "\n".join(self.pages)))
        return word in self.vocabulary

    def quote_at(self, quote):
        """(page, the page's own words) where the source has this quote word for word, or None."""
        for p, text in enumerate(self.pages, 1):
            words = quoted(quote, text)
            if words:
                return p, words
        for p, text in enumerate(self.pages, 1):
            if share(quote, text) >= 0.8:              # not all: a word can be split over two lines of a column
                words = quoted(quote, self.by_column(p))
                if words:
                    return p, words
        return None

    def numbers(self, text):
        """The figures in one of this source's lines or passages, kept so a long source isn't read again for each claim."""
        if text not in self.figures:
            self.figures[text] = find_numbers(text)
        return self.figures[text]

    def is_ocr(self, page, line_no):
        """True if this line of the page came from reading an image."""
        if not self.ocr_from:       # kept only when it is complete: several threads read one source
            self.ocr_from = {0: 0, **{p: t[:t.index(OCR_MARK)].count("\n") + 1
                                      for p, t in enumerate(self.pages, 1) if OCR_MARK in t}}
        start = self.ocr_from.get(page)
        return start is not None and line_no > start

    def all_lines(self):
        if not self.lines:          # kept only when they are complete: several threads read one source
            self.lines = [(p, i, ln) for p, t in enumerate(self.pages, 1)
                          for i, ln in enumerate(t.splitlines(), 1) if ln.strip()]
        return self.lines

    def record(self):
        r = {"id": self.id, "kind": self.kind}
        for k in ("title", "url", "file", "sha256", "retrieved"):
            if getattr(self, k):
                r[k] = getattr(self, k)
        notes = ["found in the document"] if self.found else []
        if self.error:
            notes.append(f"could not be read: {self.error}")
        if self.doubt:
            notes.append(self.doubt)
        if notes:
            r["note"] = "; ".join(notes)
        return r


_FIGURE_END = re.compile(r"([$€£¥]?)\s?(\d[\d,]*(?:\.\d+)?)"
                         r"(\s?(?:hundred|thousand|million|billion|trillion|percent)|[.,;:%]?)\Z", re.I)


def _raised(before, mark):
    """What the small raised "3" or "b" after a figure is read as. After a long figure, or one with a sign or a word such as
    "million" behind it, it is the mark of a note and left out: 412³ meals are not 4,123. After a short one it may be a power,
    so it is set apart: 10^6. The raised m of "$412m" is a part of the price."""
    m, note = _FIGURE_END.search(before), mark.strip()
    if not m or not re.match(r"\d|[a-z]$", note) or m[1] and not m[3] and note in "km":
        return mark
    left_out = re.fullmatch(r"[\d\s,;.–-]+|[a-z]", note) and (m[3] or len(re.sub(r"\D", "", m[2])) >= 3)
    return mark.replace(note, "" if left_out else "^" + note)


def clean(s):
    s = re.sub(r"[⁰¹²³⁴-⁹]+", lambda m: _raised(
        m.string[max(0, m.start() - 40):m.start()], unicodedata.normalize("NFKC", m[0])), s or "")
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("­", "").replace("‑", "-").replace("’", "'").replace("‘", "'")
    return s.replace("“", '"').replace("”", '"')


# ---------- PDF ----------

OCR_MARK = "[image text (OCR)]"
MIN_IMAGE_PIXELS = 40_000      # images smaller than about 200 x 200 are logos and icons


def image_pages(path):
    """Pages that hold an image big enough to be a table, chart or infographic."""
    if shutil.which("pdfimages"):
        out = subprocess.run(["pdfimages", "-list", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
        pages = set()
        for ln in out.splitlines()[2:]:
            f = ln.split()
            if len(f) > 4 and f[0].isdigit() and int(f[3]) * int(f[4]) >= MIN_IMAGE_PIXELS:
                pages.add(int(f[0]))
        return pages
    from pypdf import PdfReader
    pages = set()
    for i, page in enumerate(PdfReader(str(path)).pages, 1):
        try:
            if _has_picture(page.get("/Resources")):
                pages.add(i)
        except Exception:  # noqa: BLE001 - a page that can't be looked through counts as one without pictures
            continue
    return pages


def _has_picture(resources, depth=0):
    """True if these PDF resources hold a large enough image, also inside a form. Needs no image package."""
    resources = resources.get_object() if resources is not None else {}
    objects = resources.get("/XObject")
    for x in (objects.get_object().values() if objects is not None else ()):
        x = x.get_object()
        if x.get("/Subtype") == "/Image" and int(x.get("/Width", 0)) * int(x.get("/Height", 0)) >= MIN_IMAGE_PIXELS:
            return True
        if x.get("/Subtype") == "/Form" and depth < 5 and _has_picture(x.get("/Resources"), depth + 1):
            return True
    return False


def ocr_available():
    return bool(shutil.which("tesseract") and shutil.which("pdftoppm"))


def _ocr_page(path, n):
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-q", "-r", "300", "-f", str(n), "-l", str(n), "-png", str(path), f"{tmp}/p"],
                       check=True, capture_output=True, timeout=120)
        img = next(Path(tmp).glob("p*.png"))
        # Two reading modes, tested on the known cases: the default keeps a table's row label and its figures
        # together; the sparse-text mode finds figures scattered over infographics and small table cells.
        run = lambda psm: subprocess.run(["tesseract", str(img), "stdout", "--psm", psm], capture_output=True,
                                         text=True, encoding="utf-8", errors="replace", timeout=300).stdout
        main = run("3")
        seen = set(re.findall(r"\d[\d,.]*%?", main))
        extra = [ln.strip() for ln in run("11").splitlines()
                 if ln.strip() and any(t not in seen for t in re.findall(r"\d[\d,.]*%?", ln))]
        return main + ("\n" + "\n".join(extra) if extra else "")


def add_image_text(path, pages, cache=None):
    """Reads the images on each page by OCR and adds the lines that hold figures the page's own text doesn't
    have, under a marker, so they can be searched and quoted like the rest of the page. Kept in the cache by the
    file's hash, because OCR is slow. Returns the page numbers read."""
    from concurrent.futures import ThreadPoolExecutor
    if not ocr_available():
        return set()
    todo = sorted(p for p in image_pages(path) if p <= len(pages))
    key = _sha(Path(path).read_bytes())[:16]
    store = Path(cache) / "ocr" / f"{key}-v2.json" if cache else None
    done = json.loads(store.read_text()) if store and store.exists() else {}
    missing = [p for p in todo if str(p) not in done]
    if missing:
        with ThreadPoolExecutor(max(1, min(6, os.cpu_count() or 2))) as ex:
            for p, text in zip(missing, ex.map(lambda n: _ocr_page(path, n), missing)):
                done[str(p)] = text
        if store:
            store.parent.mkdir(parents=True, exist_ok=True)
            store.write_text(json.dumps(done))
    for p in todo:
        own = {round(n.value, 6) for n in find_numbers(pages[p - 1])}
        extra = []
        for ln in clean(done.get(str(p), "")).splitlines():
            nums = find_numbers(ln)
            if nums and any(round(n.value, 6) not in own for n in nums) and re.search(r"[A-Za-z]{3,}|\d%", ln):
                extra.append(ln.strip())
        if extra:
            pages[p - 1] = pages[p - 1].rstrip("\n") + "\n\n" + OCR_MARK + "\n" + "\n".join(extra) + "\n"
    return set(todo)


def pdf_pages(path):
    """Text of each page, keeping table rows on one line. Uses poppler's pdftotext when it is installed, otherwise
    pdfminer.six laid out the same way, and pypdf's layout mode only as a last resort (it pads justified text with wide
    gaps that look like column breaks). CAUSIVA_PDF_READER=poppler|pdfminer|pypdf picks one, for tests."""
    path = str(path)
    want = os.environ.get("CAUSIVA_PDF_READER", "")
    if want in ("", "poppler") and shutil.which("pdftotext"):
        raw = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", check=True).stdout
        pages = raw.split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        return [clean(p) for p in pages]
    if want in ("", "pdfminer"):
        try:
            from .pdflayout import pdfminer_pages
            return [clean(p) for p in pdfminer_pages(path)]
        except ImportError:
            pass
    from pypdf import PdfReader
    out = []
    for page in PdfReader(path).pages:
        try:
            out.append(clean(page.extract_text(extraction_mode="layout")))
        except Exception:
            out.append(clean(page.extract_text() or ""))
    return out


# ---------- HTML ----------

class _Struck(HTMLParser):
    """Finds the text a page shows struck out, with <del>, <s>, <strike> or a style. What is never closed is read, because nobody
    can tell where it ends, but it makes the page unsure."""
    CLOSES_P = {"p", "div", "ul", "ol", "dl", "table", "section", "article", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "footer", "header", "main", "aside", "nav", "pre",
                "form", "hr", "figure", "address", "details", "fieldset"}
    INSIDE_P = {"p", "a", "abbr", "b", "bdi", "bdo", "br", "cite", "code", "data", "del", "dfn", "em", "font", "i", "img", "ins", "kbd", "mark", "q", "s", "samp", "small", "span",
                "strike", "strong", "sub", "sup", "time", "u", "var", "wbr", "center", "label", "input", "script", "style"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.at, self.open, self.ends = 0, {}, Counter()      # how many tags so far; for each name the ones still open; +1 or -1 by place
        self.unsure = self.css = False                        # whether more can be struck out than was found; inside <style>
        self.boxes = 0                                        # how many boxes that can end a paragraph without </p> began or ended

    def close(self, tag):
        begin, boxes = self.open[tag].pop() if self.open.get(tag) else (0, 0)
        if begin and tag == "p" and boxes != self.boxes:
            self.unsure = True                                # it ended somewhere before this tag
        elif begin:
            self.ends[begin] += 1
            self.ends[self.at] -= 1

    def handle_starttag(self, tag, attrs):
        self.at += 1
        while tag in self.CLOSES_P and self.open.get("p"):
            self.close("p")
        self.boxes += tag not in self.INSIDE_P
        self.css = tag == "style"
        a = {name: value or "" for name, value in attrs}
        struck = tag in ("del", "s", "strike") or a.get("role") == "deletion" or _STRIKES.search(re.sub(r"/\*.*?\*/", "", a.get("style", "")))
        self.open.setdefault(tag, []).append((self.at if struck else 0, self.boxes))

    def handle_endtag(self, tag):
        self.at += 1
        self.css = False
        self.boxes += tag not in self.INSIDE_P and tag != "p"
        self.close(tag)

    def handle_data(self, data):
        self.unsure = self.unsure or self.css and "line-through" in data.lower()


_STRIKES = re.compile(r"(?:^|;)\s*text-decoration(?:-line)?\s*:[^;]*line-through", re.I)


def _struck(raw):
    """(where struck-out text begins and ends, whether there may be more of it than that)"""
    p = _Struck()
    if re.search(r"<(?:del|s|strike)\b|line-through|deletion", raw, re.I):
        p.feed(raw)
    return p.ends, p.unsure or any(at for tags in p.open.values() for at, _ in tags)


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table",
             "blockquote", "dd", "dt", "meta"}
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "select", "template"}   # never "form": it can hold the whole page

    def __init__(self, struck=None):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title, self.in_title, self.meta = [], [], "", False, []
        self.works = 0              # in how many articles and quotations it stands
        self.open = Counter()       # how often each tag stands in skip
        self.ends = struck or {}    # where struck-out text begins and ends, by the place of the tag
        self.at = self.struck = 0   # the place of this tag, and in how many struck-out parts it stands
        self.tags = set()           # opened or closed since the last text
        self.sup = False            # inside <sup>
        self.raised = ""            # the text of the <sup> parts next to each other, until other text follows
        self.app = None             # the box an app's scripts draw the page in: [its tag, how deep, where its text starts]
        self.not_drawn = False      # True when that box holds no text

    def add(self, text):
        """Adds text. What was raised before it is read as a whole first, with the figure it stands behind."""
        mark, self.raised = self.raised and _raised("".join(self.out[-8:])[-40:], self.raised), ""
        self.out += [t for t in (mark, text) if t]

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.at += 1
        self.struck += self.ends.get(self.at, 0)
        self.tags.add(tag)
        self.sup = tag == "sup" or self.sup and tag not in self.BLOCK
        if self.app:
            self.app[1] += tag == self.app[0]
        elif any(_APP.fullmatch(name or "") for name in (tag, a.get("id"), a.get("class"))):
            self.app = [tag, 1, len(self.out)]
        self.works += tag in ("article", "blockquote")
        if tag in self.SKIP and not (tag == "footer" and self.works and not self.open["footer"]) and not (tag == "template" and a.get("shadowrootmode")):      # the foot of an article can hold its correction
            self.skip.append(tag)
            self.open[tag] += 1
        elif tag == "footer":
            self.add("\n")
        if tag == "title":
            self.in_title = True
        if tag == "meta" and a.get("content") and (a.get("name") or a.get("property") or "").lower() in (
                "citation_author", "citation_title", "citation_date", "citation_publication_date", "author",
                "article:published_time", "description", "og:title", "dc.creator", "dc.date"):
            self.meta.append(f"{a.get('name') or a.get('property')}: {a['content']}")
        if tag in self.BLOCK:
            self.add("\n")
        if tag in ("td", "th"):
            self.add("  |  ")

    def handle_endtag(self, tag):
        self.at += 1
        self.struck += self.ends.get(self.at, 0)
        self.tags.add(tag)
        self.sup = self.sup and tag != "sup"
        self.works = max(0, self.works - (tag in ("article", "blockquote")))
        if self.app and tag == self.app[0]:
            self.app[1] -= 1
            if not self.app[1]:
                self.not_drawn |= not "".join(self.out[self.app[2]:] + [self.raised]).strip()
                self.app = None
        while self.open[tag]:                                   # what was left open inside it ends with it
            last = self.skip.pop()
            self.open[last] -= 1
            if last == tag:
                break
        if tag == "title":
            self.in_title = False
        if tag in self.BLOCK:
            self.add("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if not self.skip and not self.struck:
            # <time>Nov 14 2025</time><span>7:00 AM</span>: two boxes side by side, not one word. "CO<sub>2</sub>" is one,
            # and "<sup>3</sup>412 meals" are two figures.
            if self.sup:
                self.raised += (" " if "sup" in self.tags and self.raised[-1:].isalnum() and data[:1].isalnum() else "") + data
                self.tags = set()
                return
            self.add("")
            before = self.out[-1] if self.out else ""
            if self.tags & {"sub", "sup"}:
                if data[:1].isdigit() and before[-1:].isdigit():
                    self.add(" ")
            elif self.tags and (data[:1].isdigit() or data[:1].isupper()) and re.search(r"[^\W_]{2}$", before):
                self.add(" ")
            self.add(data)
            self.tags = set()


def _read(raw):
    p = _Text(_struck(raw)[0])
    p.feed(raw)
    p.add("")
    return p


def html_text(raw):
    p = _read(raw)
    body = re.sub(r"[ \t]+", " ", "".join(p.out))
    body = "\n".join(ln.strip() for ln in body.splitlines())
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    head = "\n".join(p.meta)
    return clean(html.unescape(p.title.strip())), clean((head + "\n\n" + body).strip())


# The box an app's scripts draw the page in, by its whole id, class or tag: <div id="root">, <div class="visits-app-component">
_APP = re.compile(r"root|app|application|__next|__nuxt|(?:[\w-]+-)?app-(?:root|component)|(?:react|angular|vue)-(?:root|app)", re.I)
# Words of a sentence about the visit, not about the page's subject: "Your browser will be sent on in 30 seconds."
_VISIT = re.compile(r"\b(?:your?|please|browser|javascript|cookies?|captcha|seconds|server|permission|administrators?|"
                    r"(?:this|the) (?:page|site|website))\b|©", re.I)
_REFUSED = re.compile(r"access (?:is |was )?denied|(?:403\W+|\baccess (?:is )?|\brequest )forbidden|^\W*forbidden\W*$|"
                      r"enable javascript|\b(?:complete|solve|enter|pass|verify)\b[^.]{0,40}captcha|are you a robot|just a moment", re.I | re.M)


def _own_text(page):
    """A web page's text without its description, a line for each paragraph."""
    return "".join(t if t == "\n" else re.sub(r"\s+", " ", t) for t in page.out)


def _sentences(text):
    """The full sentences of at least four words that aren't about the visit."""
    return [s for ln in text.splitlines() for s in re.split(r"(?<=[.!?])\s+", ln.strip())
            if re.search(r"[.!?][\"')]*(?:\[\d+\])*$", s) and len(re.findall(r"[^\W\d_]{2,}", s)) >= 4 and not _VISIT.search(s) and not _REFUSED.search(s)]


def _refused(text, own):
    """True when a short text is a site's answer to an automated request: a line says so and nothing else, such as the heading
    "Access denied", or it is said somewhere and no sentence is about anything but the visit. own: the text as written."""
    alone = any(_REFUSED.search(ln) and not re.search(r"[^\W\d_]", _REFUSED.sub("", ln)) for ln in text.splitlines())
    return alone or not _sentences(own)


def nothing_to_read(raw):
    """Why a web page that opened has nothing in it to read, or "". Read as it is, such a page would look like a source
    that doesn't support the claim. A short page with a script counts as read when a sentence in it states a figure. Of the
    45 web pages linked in ten real reports, six were drawn by scripts: they had 0 to 190 characters of text, and the
    shortest page with its text in it had more than 1,000."""
    page = _read(raw)
    own = _own_text(page)
    text = re.sub(r"\s+", " ", own).strip()
    if len(text) >= 1500:
        return ""
    read = any(meaningful(find_numbers(s)) for s in _sentences(own))
    if not read and re.search(r"cookies (?:are not|must be) enabled|enable cookies", text, re.I):
        return "the site asks for cookies before it shows the page"
    if "<script" in raw.lower() and (len(text) < 400 and not read or page.not_drawn):
        return "little or no text was in the page itself; the rest is probably loaded by a script"
    return ""


def json_text(data):
    """JSON as one line per record, so a record's fields sit together the way a table row does."""
    if isinstance(data, dict):
        data = data.get("data") or data.get("results") or [data]
    lines = []
    for rec in data if isinstance(data, list) else [data]:
        if isinstance(rec, dict):
            lines.append("  |  ".join(f"{k}={v}" for k, v in rec.items() if not isinstance(v, (dict, list))))
        else:
            lines.append(str(rec))
    return "\n".join(lines)


# ---------- loading ----------

def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _sent(url):
    """The address the way a browser sends it: "/café" as "/caf%C3%A9", and a host with such a letter in its "xn--" form.
    Python writes a few letters, such as ß, in an older form that can be another site's, so those aren't opened."""
    host = urlsplit(url).netloc
    if not host.isascii():
        try:
            if re.search("[ßẞς\u200c\u200d]", host):
                raise UnicodeError
            url = url.replace(host, host.encode("idna").decode(), 1)
        except UnicodeError:
            raise Unreadable("this address can't be opened here; save the page and give the file") from None
    return quote(url, safe="%/:?#[]@!$&'()*+,;=~")


def fetch(url, cache, timeout=90):
    """The bytes at url, from the cache when already fetched. Returns (bytes, content type, retrieved time)."""
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    key = _sha(url.encode())[:16]
    body, meta = cache / key, cache / (key + ".json")
    if body.exists() and meta.exists():
        m = json.loads(meta.read_text())
        return body.read_bytes(), m.get("type", ""), m.get("retrieved", "")
    req = urllib.request.Request(_sent(url), headers={"User-Agent": UA, "Accept": "*/*"})
    ctx = _ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read(MAX_BYTES + 1)
        ctype = r.headers.get("Content-Type", "")
    if len(data) > MAX_BYTES:
        raise Unreadable("larger than 50 MB")
    when = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    body.write_bytes(data)
    meta.write_text(json.dumps({"url": url, "type": ctype, "retrieved": when}))
    return data, ctype, when


def _ssl_context():
    """The system's certificates, or certifi's when the system has none (python.org Python on macOS ships
    without them, and then every https source fails)."""
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and not ssl.get_default_verify_paths().cafile:
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            pass
    return ctx


def from_bytes(data, ctype, name="", cache=None, images=None):
    """(title, pages) for any supported content. images: a set that receives the PDF pages that hold pictures, and -1
    too when no OCR is installed to read them."""
    head = data[:1024].lstrip()
    if head.startswith(b"%PDF") or "pdf" in ctype:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(data)
            f.flush()
            pages = pdf_pages(f.name)
            if images is not None:
                if ocr_available():
                    images.update(add_image_text(f.name, pages, cache))
                else:
                    images.update(image_pages(f.name))
                    if images:
                        images.add(-1)
            return "", pages
    for start, what in _OTHER_FILES.items():
        if data.startswith(start):
            raise Unreadable(f"{what} can't be read here; save it as a PDF first")
    text = as_text(data)
    if "\0" in text[:4096]:
        raise Unreadable("this isn't a PDF, a web page or a text file")
    if "json" in ctype or text[:1024].lstrip()[:1] in ("[", "{"):
        try:
            return "", [json_text(json.loads(text))]
        except ValueError:
            pass
    if _is_page(text, ctype):
        title, body = html_text(text)
        return title, [body]
    named = _is_data(name, ctype)
    sep = separator(text.splitlines(), named)
    return "", [csv_text(text, sep) if named or sep == "," else clean(text)]


class Unreadable(ValueError):
    """A file or page with nothing to read; the message says why, in plain words."""


_OTHER_FILES = {b"PK\x03\x04": "a Word, Excel, PowerPoint or zip file", b"\xd0\xcf\x11\xe0": "an older Word, Excel or PowerPoint file",
                b"{\\rtf": "an RTF file", b"\x89PNG": "a picture", b"\xff\xd8\xff": "a picture", b"GIF8": "a picture"}


def as_text(data):
    """A text file's words: UTF-8, UTF-16 when the file says so (Excel's "Unicode text"), or how older Windows programs
    save "£" and "’", when none of its letters is valid UTF-8."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    text = data.decode("utf-8-sig", errors="replace")
    return data.decode("cp1252", errors="replace") if "\ufffd" in text and not re.search(r"[^\x00-\x7f\ufffd]", text) else text


def _is_page(text, ctype):
    """True for a web page. One is known by its text too: a saved copy has no type."""
    return "html" in ctype or bool(re.search(r"<html|<!doctype html", text[:2000], re.I))


def _is_data(name, ctype):
    """True for a file that is called a data file, by its name or by the site that sent it."""
    return bool(re.search(r"csv|tab-separated", ctype) or name.lower().split("?")[0].endswith((".csv", ".tsv")))


def csv_text(text, sep):
    """A data file as table rows: cells two spaces apart, so "Rental vacancy rate,2025,3.4%" reads as a row with its
    figures, not one run-together number. The tab at the end of each row tells it from a line of text, whose sentence
    can go on in the next line."""
    rows = [[" ".join(c.split()) for c in r] for r in csv_rows(text.splitlines(), sep) if any(c.strip() for c in r)]
    return "".join("  ".join(c for c in r if c) + "\t\n" for r in rows)


def report_blocks(data):
    """Text boxes per page for the report being checked, or [] when pdfminer can't read them (then the
    line layout is used)."""
    try:
        import tempfile
        from .pdflayout import pdfminer_blocks
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(data)
            f.flush()
            return pdfminer_blocks(f.name)
    except Exception:  # noqa: BLE001 - the line layout is the fallback
        return []


def load(spec, sid, cache, kind=None, timeout=90):
    """A Source from a file path or a URL. Failures are kept as a Source with an error, so the check
    record can say the source couldn't be read."""
    s = Source(id=sid, kind=kind or "file", pages=[])
    try:
        if re.match(r"https?://", spec, re.I):
            s.kind, s.url = kind or "web", spec
            data, ctype, s.retrieved = fetch(spec, cache, timeout)
        else:
            s.file = str(spec)
            data, ctype = Path(spec).read_bytes(), ""
            if str(spec).lower().endswith(".json"):
                ctype = "json"
            elif str(spec).lower().endswith((".html", ".htm")):
                ctype = "html"
        s.sha256 = _sha(data)
        read, text, page = set(), "", False         # page: this is a web page
        s.title, s.pages = from_bytes(data, ctype, spec, cache=Path(cache).parent if cache else None, images=read)
        if read:
            s.images = "not read" if -1 in read else "ocr"
            s.picture_pages = sorted(p for p in read if p > 0)
        if sid == "D" and data[:1024].lstrip().startswith(b"%PDF"):
            s.blocks = report_blocks(data)
            s.data = data
        elif data[:1024].lstrip().startswith(b"%PDF"):
            s.saved = s.file or str(Path(cache) / _sha(spec.encode())[:16])
        else:
            text = as_text(data)
            s.web_page = page = _is_page(text, ctype)
            s.struck = bool(page and _struck(text)[1])
        if text and not page and text[:1024].lstrip()[:1] not in ("{", "["):
            try:
                s.totals = add_up(text, _is_data(spec, ctype)) or ""
            except Exception:                   # the file was read; only its sums are missing
                pass
        read = "".join(s.pages)
        doubt = text and s.url and len(read) < 1500 and _REFUSED.search(read)
        if not read.strip():
            s.error = page and nothing_to_read(text) or NO_TEXT
        elif doubt and _refused(read, _own_text(_read(text)) if page else text):
            s.error = "the site refused an automated request"
        else:
            s.error = page and nothing_to_read(text) or ""
            s.doubt = "a short page that also speaks of a refused visit" if doubt and not s.error else ""
    except Unreadable as e:
        s.error = str(e)
    except Exception as e:  # noqa: BLE001 - every failure becomes an honest "source_unavailable"
        s.error = f"{type(e).__name__}: {e}"[:300]
    return s
