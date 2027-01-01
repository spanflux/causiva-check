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
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

UA = "Mozilla/5.0 (compatible; causiva-check/0.1; +https://causiva.io)"
MAX_BYTES = 50 * 1024 * 1024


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
    images: str = ""          # "ocr" when images were read, "not read" when the PDF has images and OCR is missing
    found: bool = False       # found in the document's own links, not given by the user
    lines: list = field(default_factory=list, repr=False)   # [(page, line no, text)] built on demand
    picture_pages: list = field(default_factory=list)         # pages that hold a picture big enough to be a table or chart
    data: bytes = field(default=b"", repr=False)              # the report's own PDF, so the AI step can read one of its pages
    readings: dict = field(default_factory=dict, repr=False)  # page -> what the AI read in its pictures
    locks: dict = field(default_factory=dict, repr=False)     # page -> lock, so a page is read once

    ocr_from: dict = field(default_factory=dict, repr=False)  # page -> line number of the OCR marker
    blocks: list = field(default_factory=list, repr=False)    # the report's text boxes per page, in reading order

    def is_ocr(self, page, line_no):
        """True if this line of the page came from reading an image."""
        if not self.ocr_from:
            for p, t in enumerate(self.pages, 1):
                if OCR_MARK in t:
                    self.ocr_from[p] = t[:t.index(OCR_MARK)].count("\n") + 1
            self.ocr_from[0] = 0       # computed
        start = self.ocr_from.get(page)
        return start is not None and line_no > start

    def all_lines(self):
        if not self.lines:
            for p, t in enumerate(self.pages, 1):
                for i, ln in enumerate(t.splitlines(), 1):
                    if ln.strip():
                        self.lines.append((p, i, ln))
        return self.lines

    def record(self):
        r = {"id": self.id, "kind": self.kind}
        for k in ("title", "url", "file", "sha256", "retrieved"):
            if getattr(self, k):
                r[k] = getattr(self, k)
        notes = ["found in the document"] if self.found else []
        if self.error:
            notes.append(f"could not be read: {self.error}")
        if notes:
            r["note"] = "; ".join(notes)
        return r


def clean(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("­", "").replace("‑", "-").replace("’", "'").replace("‘", "'")
    return s.replace("“", '"').replace("”", '"')


# ---------- PDF ----------

OCR_MARK = "[image text (OCR)]"
MIN_IMAGE_PIXELS = 40_000      # images smaller than about 200 x 200 are logos and icons


def image_pages(path):
    """Pages that hold an image big enough to be a table, chart or infographic."""
    if shutil.which("pdfimages"):
        out = subprocess.run(["pdfimages", "-list", str(path)], capture_output=True, text=True).stdout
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
                                         text=True, timeout=300).stdout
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
    from .numbers import find_numbers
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
                             text=True, check=True).stdout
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

class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table",
             "blockquote", "dd", "dt", "meta"}
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title, self.in_title, self.meta = [], 0, "", False, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        if tag == "title":
            self.in_title = True
        if tag == "meta" and a.get("content") and (a.get("name") or a.get("property") or "").lower() in (
                "citation_author", "citation_title", "citation_date", "citation_publication_date", "author",
                "article:published_time", "description", "og:title", "dc.creator", "dc.date"):
            self.meta.append(f"{a.get('name') or a.get('property')}: {a['content']}")
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag in ("td", "th"):
            self.out.append("  |  ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self.in_title = False
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if not self.skip:
            self.out.append(data)


def html_text(raw):
    p = _Text()
    p.feed(raw)
    body = re.sub(r"[ \t]+", " ", "".join(p.out))
    body = "\n".join(ln.strip() for ln in body.splitlines())
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    head = "\n".join(p.meta)
    return clean(html.unescape(p.title.strip())), clean((head + "\n\n" + body).strip())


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


def fetch(url, cache, timeout=90):
    """The bytes at url, from the cache when already fetched. Returns (bytes, content type, retrieved time)."""
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    key = _sha(url.encode())[:16]
    body, meta = cache / key, cache / (key + ".json")
    if body.exists() and meta.exists():
        m = json.loads(meta.read_text())
        return body.read_bytes(), m.get("type", ""), m.get("retrieved", "")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    ctx = _ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read(MAX_BYTES + 1)
        ctype = r.headers.get("Content-Type", "")
    if len(data) > MAX_BYTES:
        raise ValueError("larger than 50 MB")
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
    text = data.decode("utf-8", errors="replace")
    if "json" in ctype or head[:1] in (b"[", b"{"):
        try:
            return "", [json_text(json.loads(text))]
        except ValueError:
            pass
    if "html" in ctype or re.search(r"<html|<!doctype html", text[:2000], re.I):
        title, body = html_text(text)
        return title, [body]
    if "csv" in ctype or name.lower().split("?")[0].endswith(".csv") or _looks_csv(text):
        return "", [csv_text(text)]
    return "", [clean(text)]


def _looks_csv(text):
    """Three or more lines with the same number of commas outside quotes, at least one each."""
    import csv
    rows = [r for r in csv.reader(text.splitlines()[:20]) if r]
    return len(rows) >= 3 and len(rows[0]) > 1 and all(len(r) == len(rows[0]) for r in rows)


def csv_text(text):
    """A CSV as table rows: cells two spaces apart, so "Rental vacancy rate,2025,3.4%" reads as a row with its
    figures, not one run-together number."""
    import csv
    rows = [[c.strip() for c in r] for r in csv.reader(text.splitlines()) if any(c.strip() for c in r)]
    return "\n".join("  ".join(c for c in r if c) for r in rows) + "\n"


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
        if re.match(r"https?://", spec):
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
        read = set()
        s.title, s.pages = from_bytes(data, ctype, spec, cache=Path(cache).parent if cache else None, images=read)
        if read:
            s.images = "not read" if -1 in read else "ocr"
            s.picture_pages = sorted(p for p in read if p > 0)
        if sid == "D" and data[:1024].lstrip().startswith(b"%PDF"):
            s.blocks = report_blocks(data)
            s.data = data
        if not "".join(s.pages).strip():
            s.error = "no readable text (it may be scanned or an image)"
        elif s.kind == "web" and len("".join(s.pages)) < 1500 and re.search(
                r"access denied|forbidden|captcha|enable javascript|are you a robot|just a moment", "".join(s.pages), re.I):
            s.error = "the site refused an automated request"
    except Exception as e:  # noqa: BLE001 - every failure becomes an honest "source_unavailable"
        s.error = f"{type(e).__name__}: {e}"[:300]
    return s
