"""Find the web links a document cites, so its sources can be opened without the user uploading them: links
written in the text (also www. links) and, for a PDF, the link annotations behind clickable text."""
import re
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .sources import as_text

MAX_LINKS = 30
_LETTER = r"[^\s<>\"'`{}|\\^\[\]]"
URL = re.compile(rf"(?:https?://|www\.){_LETTER}+", re.I)
TRAIL = ".,;:!?)]}'\">*"
_CLOSED = ".,;:!)*"            # a link with one of these behind it isn't cut
SKIP = re.compile(r"^mailto:|facebook\.com/shar|twitter\.com/(intent|share)|x\.com/intent|linkedin\.com/share"
                  r"|linkedin\.com/sharing|wa\.me/|api\.whatsapp\.com/send|reddit\.com/submit|pinterest\.com/pin/create",
                  re.I)


def tidy(url):
    """A link with the punctuation around it removed and https:// added to a bare www. link; "" if not usable."""
    url = url.strip()
    while url and url[-1] in TRAIL:
        if url[-1] == ")" and url.count("(") >= url.count(")"):
            break
        url = url[:-1]
    if url.lower().startswith("www."):
        url = "https://" + url
    if re.match(r"https?://(?:www\.)?google\.[a-z.]+/url\?", url, re.I):     # Google's redirect page -> where it leads
        to = parse_qs(urlsplit(url).query)
        url = next((v for k in ("q", "url") for v in to.get(k, []) if re.match(r"https?://", v, re.I)), url)
    url = re.sub(r"^(https?://)\d+(www\.)", r"\1\2", url, flags=re.I)    # a footnote number run into the link
    if not re.match(r"https?://[^/\s]+\.[^/\s]+", url, re.I) or SKIP.search(url):
        return ""
    return url


def pdf_links(path):
    """The URI links annotated on each page of a PDF, in page order."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
    except Exception:  # noqa: BLE001 - not a PDF, or unreadable: no annotated links
        return []
    out = []
    for page in reader.pages:
        try:
            annots = page.get("/Annots") or []
            for a in annots:
                a = a.get_object()
                act = a.get("/A")
                act = act.get_object() if act is not None else None
                uri = act.get("/URI") if act is not None else None
                if uri:
                    out.append(str(uri))
        except Exception:  # noqa: BLE001 - a broken annotation is skipped, not fatal
            continue
    return out


class _Clicked(HTMLParser):
    """The links a reader of a web page can click: not its styles and icons, and not its menu."""
    def __init__(self):
        super().__init__()
        self.links, self.menu = [], 0

    def handle_starttag(self, tag, attrs):
        self.menu += tag == "nav"
        if tag == "a" and not self.menu and re.match(r"https?://", dict(attrs).get("href") or "", re.I):
            self.links.append(dict(attrs)["href"])

    def handle_endtag(self, tag):
        self.menu -= tag == "nav" and self.menu > 0


def address(url):
    """A link without http(s):// and a closing slash, to tell whether two links are the same one."""
    return re.sub(r"^https?://", "", url.lower()).rstrip("/")


def page(url):
    """The address of the page a link leads to: without www. and the place on the page."""
    return address(url).removeprefix("www.").split("#")[0].rstrip("/")


# The next word after a link that ends its line; in a citation the line breaks are spaces.
_NEXT_LINE = re.compile(rf"[^\S\n]*\n[^\S\n]*({_LETTER}+)")
_LINE_ENDS = re.compile(r"[^\S\n]*(?:\n|\Z)")
_NEXT_WORD = re.compile(rf"\s+({_LETTER}+)")
# What stands only in an address: "ens.html", "?town=3", "town%20visits". After a slash also "2031/visits/", "visits.pdf" and a
# row of words with more hyphens than "12-to-14-year-olds" has.
_ADDRESS = re.compile(r"\.(?:[sx]?html?|php|aspx?|jsp|cfm)(?![\w-])|[?&][\w.-]+=|[a-z]%[0-9A-F]{2}", re.I)
_AFTER_A_SLASH = re.compile(r"(?=.*[^\W\d]).*/$|.*\.(?:pdf|csv|tsv|json|xml|txt|docx?|xlsx?|pptx?|zip)$|(?:\w+-){5}", re.I)
_ANOTHER = re.compile(r"https?:|www\.|[\w-]+(?:\.[\w-]+)+/|.*@", re.I)


# A file name without a folder before it, such as "menus.html"; group 1 is the word it begins with.
_FILE_NAME = re.compile(r"(?=([^\W_]+))[\w~-]+(?:\.[\w~-]+)*\.(?:[sx]?html?|php|aspx?|jsp|cfm|pdf|csv|tsv|json|xml|txt|docx?|xlsx?|pptx?|zip)(?![\w/-])", re.I)
_NEXT_FILE = re.compile(rf"(?:[^\n]*\n)?[^\S\n]*{_FILE_NAME.pattern}", re.I)


@lru_cache(maxsize=8)
def _words(text):
    """The words of a text in lower case, without the parts of web addresses and of words with a hyphen."""
    return set(re.findall(r"(?<![\w/.-])\w+(?![\w/-])", text.lower()))


def _own_file(link, text, at):
    """True when the file name at this place, after a link, may be one of its own and not the rest of the address: after a slash
    when another one follows, as in a list of files; after a word unless it begins with a mere piece of a word ("ens.html" after
    "/kitch") or the text has the word that both make."""
    name, word = _FILE_NAME.match(text, at), re.search(r"[^\W\d_]+\Z", link)
    if name and link[-1] == "/":
        return bool(_NEXT_FILE.match(text, name.end() + len(re.match(r"[.,;:!?)]*", text[name.end():])[0])))
    return bool(name and word and (word[0].lower() in _words(text) or len(name[1]) > 3 and (word[0] + name[1]).lower() not in _words(text)))


def _goes_on(link, text, at, end):
    """True when the word of the text from at to end, in the line after a link, can only be the rest of its address. "visits"
    after "https://ashby.example/" may begin a sentence, and "menus.csv" after "https://ashby.example/visits" may be the next
    entry of a list."""
    rest = text[at:end]
    if _ANOTHER.match(rest) or _own_file(link, text, at):
        return False
    if link[-1].isalnum() and re.match(r"[/?]\w", rest) or link[-1] == "/" and _AFTER_A_SLASH.match(rest.rstrip(TRAIL)):
        return True
    _, path, last = address(link).rpartition("/")                       # cut in a word: "/marlowe/kitch", not "/visits.html"
    return (link[-1] in "/?&=_" or bool(path and re.fullmatch(r"[\w%~+-]+", last))) and any(
        m.end() > len(link) for m in _ADDRESS.finditer(link + rest))


def _whole(link, text, at, known, following):
    """(the link, where it ends) with the rest of it that stands in the lines after it."""
    while link[-1] not in _CLOSED and len(link) < 2000 and (m := following.match(text, at)) and _goes_on(link, text, *m.span(1)):
        link, at = link + m[1], m.end()
    longer, end = link, at
    while longer[-1] not in _CLOSED and len(longer) < 500 and page(tidy(link)) not in known and (m := following.match(text, end)):
        longer, end = longer + m[1], m.end()
        if page(tidy(longer)) in known:
            return longer, end
    return link, at


_NEXT_NOTE = re.compile(r"[^\S\n]*\n[^\S\n]*\[?\d{1,3}[.)\]]?\s+[^\W\d_a-z]")             # "4 Okafor, The halls of Marlowe"


def _other_reading(link, text, at, end):
    """The other address that a link at the end of a line can stand for, or "": with the next word when it wasn't joined (at ==
    end), and without it when that word can be a file name of its own ("menus.html"). Never another host."""
    m = _NEXT_LINE.match(text, at)
    if not m or link[-1] in _CLOSED or "/" not in address(link) or link[-1].isdigit() and m[1][0].isdigit() or _NEXT_NOTE.match(text, at):
        return ""
    if at == end:
        return tidy(link + m[1]) if m[1][0].isalnum() and not _ANOTHER.match(m[1]) else ""
    return tidy(link) if link[-1].isalnum() and m.end() == end and _FILE_NAME.fullmatch(m[1].rstrip(TRAIL)) else ""


def joined(text, known, following=_NEXT_LINE, others=None):
    """The text with the links in it that are cut at the end of a line put together, where that is certain: the next line can
    only be the rest of the address, or the link put together is a known one. known: the page() of each link that is whole.
    others: a dict that gets the other addresses such a link can stand for, by the address() of the one it was given here."""
    out, at = [], 0
    while m := URL.search(text, at):
        link, end = _whole(m[0], text, m.end(), known, following)
        other = others is not None and _other_reading(m[0], text, m.end(), end)
        if other and page(tidy(link)) not in known:
            there = others.setdefault(address(tidy(link)), [])
            if len(there) < 5 and address(other) not in map(address, there):
                there.append(other)
        out += [text[at:m.start()], link]
        at = end
    return "".join(out) + text[at:]


def whole_links(cited, url=""):
    """The pages whose links stand whole in a citation. One that is cut is joined as find_links() does, url being a whole link.
    One that may be cut ("https://ashby.example/ visits") names no page: what is left of it can be the link of another one."""
    cited = re.sub(r"(?:https?://|www\.)\S*(?:(?<=-)\s+\w\S*)+", lambda m: re.sub(r"\s", "", m[0]), cited)
    cited = joined(cited, {page(url)}, _NEXT_WORD)
    cited = re.sub(r"\S+(?:[/?&=_]\s+|\s+[/?&=_])\w\S*", " ", cited)
    bare = ["https://" + w.lstrip("([") for w in cited.split()]             # "ashby.example/visits", without https://
    return {page(tidy(u)) for u in URL.findall(cited) + bare}


def cites(cited, source):
    """Whether a citation names this source: by its whole link, because /visits is another page than /visits-2025, by its
    file name or by its title. A page found in the report can bear the name of the cited organisation, so its title counts
    only in quotation marks or right after the year, and never when it is a home page."""
    cited = cited or ""
    if source.url and page(source.url) in whole_links(cited, source.url):
        return True
    file, title, year = re.escape(Path(source.file or "").name), re.escape(source.title or ""), r"(?:19|20)\d\d"
    if source.found:
        return bool(title and urlsplit(source.url).path.strip("/") and re.search(
            rf"[\"'“‘]{title}[.,]?[\"'”’]|\b{year}[a-z]?\)?[.,:]? {title}(?![\w-]|,? \(?{year})", cited))
    return bool(file and re.search(rf"(?<![\w.-]){file}(?![\w-])", cited)
                or title and re.search(rf"(?<![\w-]){title}(?![\w-])", cited)
                and not re.search(rf"(?:^|[(\[;])\s*{title},? \(?{year}", cited))           # "(Ashby Institute, 2023)"


def find_links(doc, path=None, limit=MAX_LINKS, others=None):
    """The document's web links, de-duplicated in order of first appearance, at most limit of them. others: a dict that gets, for
    a link that may have been cut at the end of a line, the other addresses it can stand for."""
    clicked = []
    if path and str(path).lower().endswith(".pdf"):
        clicked = pdf_links(path)
    elif path and str(path).lower().endswith((".html", ".htm")) and Path(path).exists():
        parser = _Clicked()
        parser.feed(as_text(Path(path).read_bytes()))
        clicked = parser.links
    # a link broken by a hyphen at a line end is always rejoined
    pages = [re.sub(r"-\n\s*", "-", text) for text in doc.pages]
    known = {page(tidy(u)) for u in clicked} | {page(tidy(m[0])) for text in pages for m in URL.finditer(text)
                                                if m[0][-1] in _CLOSED or not _LINE_ENDS.match(text, m.end())}
    found = [u for text in pages for u in URL.findall(joined(text, known, others=others))] + clicked
    seen, out = set(), []
    for u in found:
        u = tidy(u)
        key = address(u)
        if u and key not in seen:
            seen.add(key)
            out.append(u)
        if len(out) >= limit:
            break
    return out
