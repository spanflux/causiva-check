"""Find the checkable claims in a document by rule: numbers stated in the text, quotes, and citations.
Tables are treated as sources, not claims: a figure in a table is what text claims are checked against."""
import re
from dataclasses import dataclass, field

from .numbers import find_numbers, meaningful
from .sources import OCR_MARK

STOP = set("""a an the and or of to in on for by with at from as is are was were be been this that these those it its
which who whom than then there their they we our you your he she his her not no but if so such also into over under
about more most less least per each other only same both all any some very can could would should may might will
has have had do does did up down out new between among within during after before since until while where when""".split())

_CITE = re.compile(
    r"\((?:see |e\.g\., ?)?[A-Z][A-Za-z'’\-]+(?: (?:et al\.|and|&) ?[A-Z]?[A-Za-z'’\-]*)?,? (?:19|20)\d\d[a-z]?(?:[,;][^)]{0,60})?\)"
    r"|[A-Z][A-Za-z'’\-]+(?: et al\.)? \((?:19|20)\d\d[a-z]?(?:, [^)]{0,30})?\)"
    r"|\[\d{1,3}(?:[,–-]\s?\d{1,3})*\]"
    # a file or a link named in brackets: "(acs-riverside.csv)", "(County Permits Report, https://…/permits.pdf)"
    r"|\((?:[^()]{0,80}?,\s*)?(?:https?://[^\s()]+|[\w\-.]+\.(?:csv|pdf|xlsx?|json|txt|html?|docx?))\)")
_SOURCE_LINE = re.compile(r"^\s*(?:Sources?|Data|Data source)\s*:\s*(.{4,200})", re.I | re.M)
_QUOTE = re.compile(r"[\"“]([^\"“”]{12,400})[\"”]")


@dataclass
class Claim:
    id: str
    kind: str            # number | quote | citation
    text: str
    page: int
    cited: str = ""
    numbers: list = field(default_factory=list, repr=False)


def _cells(line):
    """Split a layout line into (column start, text) cells at runs of 3+ spaces or a ' | ' join."""
    out, pos = [], 0
    for part in re.split(r"( {3,}|\s+\|\s+)", line):
        if part and not re.fullmatch(r" {3,}|\s+\|\s+", part):
            out.append((pos, part.strip()))
        pos += len(part)
    return out


def _prose(cell):
    return len(re.findall(r"[A-Za-z]{2,}", cell)) >= 5


_VERB = re.compile(r"\b(?:is|are|was|were|be|been|has|have|had|will|would|can|could|should|may|might|must|"
                   r"took|made|said|shows?|found|does|did|remains?|became|led|caused|reported)\b", re.I)
# Verbs that state a figure ("grew 40%"). Past forms that also label a row ("Homes sold 1,240", "Units needed 88")
# count only in a line that ends like a sentence.
_STATES = re.compile(r"\s(?:is|are|was|were|has|have|had|will|would|can|could|should|may|might|must|did|does|"
                     r"grew|grows?|rose|rises|fell|falls|increased|increases|decreased|decreases|declined|declines|"
                     r"dropped|drops|doubled|tripled|quadrupled|halved|climbed|jumped|surged|slipped|reached|reaches|"
                     r"totall?ed|averaged|averages|accounts? for|accounted for|represents|represented|exceeds?|exceeded|"
                     r"remains?|remained|became|makes? up|made up|stands? at|stood at)\b")
_ANY_VERB = re.compile(r"\s(?:needs?|costs?|sold|paid|pays?|uses?|built|won|hired|owns?|holds?|held|took|made|said|shows?|"
                       r"found|led|lost|spent|spends?|earns?|saw|sees|includes?|provides?|covers?|employs?|expects?|"
                       r"[a-z]{3,}ed)\b")
_BULLET = re.compile(r"^\s*[•●◦▪‣∙·*\-–—]\s+")


def _states_figure(cell):
    """A line that says something about a figure ("Revenue grew 40% in 2025.", "• Costs fell 12%"), however short.
    It is a claim, not a label: a chart or table label has the figure but no verb."""
    c = re.sub(r"^\d{1,3}[.)]\s+", "", _BULLET.sub("", cell))    # a list number is not a figure
    if not (c[:1].isupper() or c[:1].isdigit() or c[:1] in "£$€“\"(") or not meaningful(find_numbers(c)):
        return False
    if re.search(r"[.!][”\")]?$", c):
        return bool(_STATES.search(c) or _ANY_VERB.search(c))
    return bool(_STATES.search(c)) and not re.search(r"[?,;:\-–]$", c) and c.split()[-1].lower() not in STOP


HEAD = "\x00"   # marks a heading's edges in a stream (not whitespace, so it survives the joins)


_MARKED = re.compile(r"(?:Table|Figure|Chart|Box|Appendix)\s+[A-Z]?\d+[:.]\s|\d+(?:\.\d+)+\.?\s+(?:(?:[-–]\s*)?\w+:\s*)?[A-Z]")


def _marked(cell, width):
    """A heading or caption with its own number ("9.1 Fragmented …", "4.4 - 3NT: …", "Table 24: …"). The number
    marks it, so it counts even beside another column's text or a page number, and up to a full line long."""
    if not _MARKED.match(cell) or _VERB.search(cell) or cell.count("(") != cell.count(")"):
        return False
    c = re.sub(r"(?:\s*\([^()]{1,30}\))+\s*$", "", cell)
    last = c.split()[-1].lower() if c.split() else ""
    return len(c.split()) <= 18 and not re.search(r"[.!?,;:\-–]$", c) and last not in STOP


def _heading(cell, width):
    """A short line with no closing punctuation at the start of a paragraph: a title or section heading
    ("Executive summary", "9.1 Fragmented assurance (Cont.)", "Table 26: Contributing factors"). A line that ends
    on a small word ("ahead of") is a fragment of a sentence, not a heading."""
    c = re.sub(r"(?:\s*\([^()]{1,30}\))+\s*$", "", cell)          # "(Cont.)", "(2024-2025)"
    c = re.sub(r"^(?:Table|Figure|Chart|Box|Appendix)\s+[\w.]+\s*[:.\-–]?\s*", "", c)
    c = re.sub(r"^\d+(?:\.\d+)*\.?\s*(?:[-–:]\s*(?:\w+\s*:\s*)?)?", "", c)  # "9.1 ", "4.4 - 3NT: "
    last = c.split()[-1].lower() if c.split() else ""
    return (bool(c) and len(cell) < width * 0.6 and len(c.split()) <= 10 and c[:1].isupper()
            and not re.search(r"[.!?,;:)\-–]$", c) and last not in STOP)


def _join_broken(m):
    """Joins a word broken at a line end. A file name or link keeps its hyphen ("acs-" + "riverside.csv")."""
    rest = m.group(1)
    return ("-" if re.search(r"\.\w{2,4}\b|/", rest) else "") + rest


def prose_streams(page_text):
    """The page's running text, column by column, with tables and chart labels left out. Headings stand on
    their own, and the short last line of a paragraph stays with it."""
    cols = {}
    width = max((len(ln) for ln in page_text.splitlines()), default=80) or 80

    def end_paragraphs():
        for c in cols.values():
            if c and c[-1] != "\n":
                c.append("\n")

    rows = [_cells(ln) for ln in page_text.splitlines()]
    head_open = {}                                     # column -> row of the heading that ends there
    aside = []                                         # short sentences that stand beside the running text
    # Where running text starts: the left edges of full lines. A short piece that starts elsewhere is a chart or
    # figure label floating beside the text, and must not be read into a sentence of the column next to it.
    anchors = {s for cells in rows for s, c in cells if len(c) >= 40}
    # The columns: left edges where at least 3 full lines start, with indents (bullets) folded into their column.
    counts = {}
    for cells in rows:
        for s, c in cells:
            if len(c) >= 40:
                counts[s] = counts.get(s, 0) + 1
    col_starts = []
    for s in sorted(k for k, v in counts.items() if v >= 3):
        if not col_starts or s - col_starts[-1] > 6:
            col_starts.append(s)

    def column(start):
        if len(col_starts) < 2:
            return 0 if start < width * 0.42 else 1
        return max([i for i, s in enumerate(col_starts) if s <= start + 2] or [0])

    def floating(start, cell):
        return bool(anchors) and len(cell) < 30 and not any(abs(start - a) <= 2 for a in anchors)

    def below(i, start):
        """The cell under this one in the next non-empty line ("" when the next line has none near it)."""
        for nxt in rows[i + 1:]:
            if nxt:
                near = [c for s, c in nxt if abs(s - start) <= 8]
                return near[0] if near else ""
        return ""

    def runs_on(i, col):
        """True when the column's next line, before any gap, starts in lower case: this line isn't the sentence's end.
        Lines of the column beside it can come between the two."""
        for nxt in rows[i + 1:i + 4]:
            here = [c for s, c in nxt if column(s) == col]
            if here or not nxt:
                return bool(here) and here[0][:1].islower()
        return False

    for i, cells in enumerate(rows):
        if not cells:
            end_paragraphs()
            continue
        for start, cell in cells:
            states = _states_figure(cell)
            if floating(start, cell):
                if states:                             # its own claim, kept apart from the column beside it
                    aside.extend([cell, "\n"])
                continue
            col = column(start)
            cur = cols.setdefault(col, [])
            at_start = not cur or cur[-1] in ("\n", HEAD) or bool(re.search(r"[.!?:]$", cur[-1]))
            nxt = below(i, start)
            if states and not at_start and _BULLET.match(cell):
                cur.append("\n")                       # a new bullet never runs on from the one before it
                at_start = True
            if head_open.get(col) == i - 1 and len(cell) < width * 0.5 and _heading(cell, width) \
                    and not _VERB.search(cell) and not states and cell.count("(") == cell.count(")"):
                cur.insert(len(cur) - 1, cell)         # the second line of a heading that wrapped
                head_open[col] = i
            elif at_start and _marked(cell, width):
                cur.extend([HEAD, cell, HEAD])
                head_open[col] = i
            elif (at_start and len(cells) == 1 and _heading(cell, width) and not _VERB.search(cell) and not states
                    and cell.count("(") == cell.count(")") and (not nxt or nxt[:1].isupper() or nxt[:1].isdigit())):
                cur.extend([HEAD, cell, HEAD])         # a heading never runs into the sentence after it
            elif not at_start and len(cells) == 1:
                cur.append(cell)                       # the rest of a sentence that wrapped onto this line
            elif _prose(cell) or states:
                cur.append(cell)
                if (states and at_start and len(cells) == 1 and _heading(_BULLET.sub("", cell), width)
                        and not runs_on(i, col)):
                    cur.append("\n")                   # no closing punctuation, and the next line starts afresh
            else:
                end_paragraphs()                       # a table row or chart label ends the paragraph
    streams = []
    for parts in [cols[col] for col in sorted(cols)] + ([aside] if aside else []):
        text = " ".join(parts)
        text = re.sub(r"-\s+([a-z][^\s]*)", _join_broken, text)   # words broken at a line end
        streams.append(re.sub(r"\s+", " ", text.replace("\n", " \n ")))
    return streams


_LABELISH = re.compile(r"[£$€%]|\d[\d,.]*\s*(mn|bn|m|k|billion|million)?\b")


def _whole_boxes(boxes):
    """The page's text boxes, cleaned, with a sentence that runs over two boxes put back together: "• … the ratio
    rose from" + "30% to 41%.", "• … accounted for 72% of registered" + "office locations."."""
    out = []
    for raw in boxes:
        b = re.sub(r"-\n([a-z])", r"\1", raw)              # a word broken at a line end
        b = " ".join(b.split())
        if not b or b.startswith(OCR_MARK):
            continue
        last = out[-1] if out else ""
        if (_prose(last) and not re.search(r"[.!?:;)\"”]$", last) and re.search(r"[.!][”\")]?$", b)
                and (b[:1].islower() and (_BULLET.match(last) or last.split()[-1].lower() in STOP)
                     or re.match(r"[£$€]?\d", b) and not re.match(r"\d{1,3}\s+[A-Z]", b)     # "28 The …" is a footnote
                     and last.split()[-1].lower() in STOP)):
            out[-1] = last + " " + b
        else:
            out.append(b)
    return out


def box_stream(boxes):
    """One stream from a page's text boxes: prose boxes are paragraphs (a box that ends mid-sentence runs on into
    the next), short boxes that state a figure are sentences, short boxes without figures are headings, and chart
    labels are left out."""
    parts = []
    for b in _whole_boxes(boxes):
        if _states_figure(b) or _prose(b) and (re.search(r"[.!?:;,)\"”]$", b) or _VERB.search(b) or len(b) > 120):
            if parts and parts[-1] not in ("\n", HEAD) and (parts[-1].endswith(",") or
                                                            (b[:1].islower() and not re.search(r"[.!?:;)\"”]$", parts[-1]))):
                parts[-1] = parts[-1] + " " + b
            else:
                parts += ["\n", b]
        elif len(b.split()) <= 12 and not _LABELISH.search(b) and b[:1].isupper():
            parts += [HEAD, b, HEAD]
    return " ".join(parts)


def page_streams(doc, p, text):
    """The page's running text: from its text boxes when the report has them, else from the line layout."""
    boxes = doc.blocks[p - 1] if getattr(doc, "blocks", None) and len(doc.blocks) >= p else None
    if boxes:
        return [box_stream(boxes)]
    return prose_streams(text)


def reading_text(page_text, boxes=None):
    """The page's running text in reading order, column by column, one paragraph or heading per block, for showing
    the report marked. Tables and chart labels are left out, as they are for claims."""
    blocks = []
    for s in ([box_stream(boxes)] if boxes else prose_streams(page_text.split(OCR_MARK)[0])):
        for part in s.replace(HEAD, "\n").split("\n"):
            part = part.strip()
            if part:
                blocks.append(part)
    return "\n\n".join(blocks)


_REFS_HEAD = re.compile(r"^\s*(\d+(\.\d+)*\.?\s+)?(references|bibliography|works cited|literature( cited)?|"
                        r"reference list|sources and references)\s*:?\s*$", re.I)
_REFS_END = re.compile(r"^\s*(annex|appendix|appendices|endnotes|notes|about the authors?)\b", re.I)
# A reference-list entry outside a list with its own heading: "Surname (2025) 'Title'".
_REF_ENTRY = re.compile(r"\(\d{4}[a-z]?\)[,.:]?\s*[‘'“\"]")
# A note on method, such as "Percentages are calculated using rounded figures" or "Numbers may not sum due to
# rounding", which describes how figures were made and states no claim.
_METHOD_NOTE = re.compile(r"^\W*\d{0,2}\s*(?:Note:?\s*)?(?:Percentages|Numbers|Figures|Totals|Values|Sums)\s+"
                          r"(?:are|were|may|might|do|have been)\b[^.]*\b(?:round|calculat|sum|add up|total)", re.I)

# A publication listing such as "CRS Report R48941, Title, by Name" ("related products"), which states no claim.
_PUB_ENTRY = re.compile(r"^\W*(?:[\w.-]+\s+){0,3}?(?:CRS|GAO|NAO)\s+(Report|In Focus|Insight|Legal Sidebar)\s+[A-Z]{1,4}[-\d]{3,9}\b[^.]*,\s+by\s+[A-Z]")


def blocks(stream):
    """The stream as (is_heading, text) pairs."""
    return [(bool(i % 2), b) for i, b in enumerate(stream.split(HEAD)) if b.strip()]


def split_sentences(block):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(•])|\s\n\s|•", block)
    return [p.strip() for p in parts if p and (len(p.strip()) > 12 or _states_figure(p.strip()))]


def sentences(stream):
    """The stream's sentences. Headings are left out: they state no claim."""
    return [s for head, b in blocks(stream) if not head for s in split_sentences(b)]


def source_note(page_text):
    m = _SOURCE_LINE.search(page_text)
    return m.group(1).strip() if m else ""


def extract(doc, pages=None):
    """Claims in the document, page by page."""
    claims, n = [], 0
    state = {"refs": False}                 # inside a reference list, which states no claims
    for p, text in enumerate(doc.pages, 1):
        if pages and p not in pages:
            continue
        text = text.split(OCR_MARK)[0]      # text read from images is a source, not a claim
        note = source_note(text)
        for stream in page_streams(doc, p, text):
            for s in _claim_sentences(stream, state):
                cites = [m.group(0) for m in _CITE.finditer(s)]
                nums = meaningful(find_numbers(s))
                for q in _QUOTE.finditer(s):
                    if len(q.group(1).split()) >= 3:
                        n += 1
                        claims.append(Claim(f"C{n:04d}", "quote", q.group(0), p, "; ".join(cites)))
                if nums:
                    n += 1
                    claims.append(Claim(f"C{n:04d}", "number", s, p, "; ".join(cites) or note, nums))
                elif cites:
                    n += 1
                    claims.append(Claim(f"C{n:04d}", "citation", s, p, "; ".join(cites)))
    return claims


def _claim_sentences(stream, state):
    """Sentences that can hold a claim: not headings, not the reference list and not its entries."""
    out = []
    parts = blocks(stream)
    for i, (head, b) in enumerate(parts):
        if head:
            # A "References" heading starts a reference list only when years follow it: in a table of contents
            # it is just an entry.
            if _REFS_HEAD.match(b) and len(re.findall(r"\b(?:19|20)\d{2}\b", " ".join(x for _, x in parts[i + 1:])[:3000])) >= 3:
                state["refs"] = True
            elif state["refs"] and _REFS_END.match(b):
                state["refs"] = False
            continue
        if state["refs"]:
            continue
        out += [s for s in split_sentences(b) if not _REF_ENTRY.search(s) and not _PUB_ENTRY.search(s)
            and not _METHOD_NOTE.search(s)]
    return out


def words(text):
    return [w for w in re.findall(r"[A-Za-z][A-Za-z\-']+", text) if w.lower() not in STOP and len(w) > 2]


def anchors(text):
    """Names in the claim (Ada, Bellmont, Ohio): capitalised words that aren't at a sentence start
    and aren't generic table words."""
    generic = {"County", "State", "City", "Table", "Figure", "Chart", "Report", "Page", "Total", "The", "Source",
               "United", "States", "Both", "Neither", "Only", "Department", "January", "February", "March", "April",
               "May", "June", "July", "August", "September", "October", "November", "December", "Tab"}
    out = []
    for m in re.finditer(r"\b([A-Z][a-z]{2,}(?:-[A-Z]?[a-z]+)?)\b", text):
        w = m.group(1)
        # a capital that only marks a sentence start ("The", "Both") isn't a name; "Bellmont's" at the start is
        if w in generic or w.lower() in STOP or w not in out and w.lower() in _COMMON:
            continue
        if w not in out:
            out.append(w)
    return out


_COMMON = set("""according although because before despite during every following however including meanwhile most
nearly overall since still today while what when where which whose yet""".split())
