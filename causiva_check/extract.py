"""Find the checkable claims in a document by rule: numbers stated in the text, quotes, and citations.
Tables are treated as sources, not claims: a figure in a table is what text claims are checked against."""
import re
from collections import Counter
from dataclasses import dataclass, field

from .numbers import find_numbers, meaningful
from .sources import OCR_MARK

STOP = set("""a an the and or of to in on for by with at from as is are was were be been this that these those it its
which who whom than then there their they we our you your he she his her not no but if so such also into over under
about more most less least per each other only same both all any some very can could would should may might will
has have had do does did up down out new between among within during after before since until while where when""".split())

_COMMON = set("""according although because before despite during every following however including meanwhile most
nearly overall since still today while what when where which whose yet""".split())

MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|"
         r"Nov(?:ember)?|Dec(?:ember)?)")
# "(March 2023)" and "(FY 2023)" are periods, not an author and a year.
_DATE = rf"(?:{MONTH}|Spring|Summer|Fall|Autumn|Winter|Early|Late|Mid|Fiscal|Since|Until|FY|CY|SY|AY|[QH][1-4]),? (?:19|20)\d\d"
_YEAR = r"(?:(?:19|20)\d\d[a-z]?|n\.d\.)"
# One word of an author's or an organisation's name: "Marlowe", "U.S.", "O'Brien-Hill", "eSafety", "van der Hill".
_NAME = (rf"(?:(?:van|von|de|del|della|den|der|du|da|di|la|le|el|al) )*(?!{_DATE})"
         r"[a-z]{0,2}[A-ZÀ-ÖØ-ÞĀ-Ž](?:[^\W\d_]|[.'’&\-])*")
# An author or an organisation, then the year: "Marlowe, Okafor, & Carver, 2023", "Office for Town Kitchens 2023". An
# abbreviation before the year is a court, not an author: "(Wyo. 1995)".
_WORK = (rf"{_NAME}(?:(?: et al\.?)?,? (?:(?:and|&|of|for|the|on|in) ){{0,2}}{_NAME}){{0,12}}"
         rf"(?: et al\.?|(?<![a-z]\.)|(?<=Inc\.)|(?<=Ltd\.)|(?<=Co\.)|(?<=Corp\.)),? {_YEAR}")
_CITE = re.compile(
    rf"[(\[](?:[^()\[\]]{{0,200}}?[;,:] )?(?:(?:see|see also|e\.g\.|cf\.|cited in|quoted in|as cited in|from|based on) )?{_WORK}"
    r"(?:[,;:][^()\[\]]{0,600})?[)\]]"
    # named in the sentence itself: "Ashby Institute (2023, p. 4)", "Marlowe et al.'s (2023)", "Marlowe et al., 2023"
    rf"|(?!(?i:{'|'.join(sorted(STOP | _COMMON))})\b)\b{_NAME}(?: (?:(?:and|&|of|for|the) ){{0,2}}{_NAME}){{0,7}}"
    rf"(?: et al\.?(?:['’]s)?)? \({_YEAR}(?:[,;:] [^()]{{0,60}})?\)"
    rf"|\b{_NAME} et al\.?,? {_YEAR}"
    r"|\[\d{1,3}(?:[,–-]\s?\d{1,3})*\]"
    # a file or a link named in brackets: "(acs-riverside.csv)", "(County Permits Report, https://…/permits.pdf)"
    r"|\((?:[^()]{0,80}?,\s*)?(?:https?://[^\s()]+|[\w\-.]+\.(?:csv|pdf|xlsx?|json|txt|html?|docx?))\)")
_SOURCE_LINE = re.compile(r"^[^\S\n]*(?:Sources?|Data|Data source)\s*:\s*(.{4,200})", re.I | re.M)
# A straight mark opens a quotation only after a space or a bracket: in 'an "early" kitchen, known as "late"' the words
# between the two quotations are none.
_QUOTE = re.compile(r"(?:“|(?<![^\s(\[–—/\-])\"(?=\S))([^\"“”]{12,400})(?:”|\"(?!\w))")
# "The same report stressed …" speaks of the work cited just before it, at most this many sentences back.
_SAME_WORK = re.compile(r"\W*(?:[a-z0-9]{1,3}[.)]\s+)?(?:(?:in|according to)\s+)?(?:the|that|this)\s+same\s+(?:report|study|article|paper|"
                        r"survey|brief|analysis|review|poll|publication|source|authors?|researchers?)\b", re.I)
SAME_WORK_REACH = 6


@dataclass
class Claim:
    id: str
    kind: str            # number | quote | citation
    text: str
    page: int
    cited: str = ""
    numbers: list = field(default_factory=list, repr=False)
    odd: object = field(default=None, repr=False)        # for a table row: what about it doesn't fit (tables.Odd)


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
# A line that starts a new bullet or a numbered point. A dash counts only before a capital or a figure: "kitchens served /
# – as ever – 412 meals" goes on.
_NEW_POINT = re.compile(r"^\s*(?:[•●◦▪‣∙·*]\s+|(?:[\-–]|\d{1,2}[.)])\s+(?=[*_“\"(]*[A-Z0-9$€£]))")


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


# A word broken at the end of a line: "sur-" / "rounding". "pre-" / "and post-2020" and "town -" / "served" are none.
LINE_END = "\x1f"   # where a line ended, in a text put together from lines
_BROKEN = re.compile(r"(?<=[A-Za-z])-[ \t]*[\n" + LINE_END + r"][ \t]*(?!(?:and|or|to)\b)([a-z]\S*)")
# One beside a figure or before a scale word stays: "$412-" / "million", "K-" / "12", "12-" / "month".
_BESIDE_A_FIGURE = re.compile(r"(?:(?<=[A-Za-z\d])-(?=\s*(?:[$£€]?\d|(?:thousand|million|billion|trillion)\b))"
                              r"|(?<=\d)-(?!\s*(?:and|or|to)\b)(?=\s*[a-z]))[ \t]*[\n" + LINE_END + r"][ \t]*")
_HYPHENED = set("""one two three four five six seven eight nine twenty thirty forty fifty sixty seventy eighty ninety first third half
self""".split())      # "two-" + "thirds", "self-" + "employed"


def _join_broken(text, known=frozenset()):
    """Joins the words broken at a line end: "sur-" + "rounding". A file name or link keeps its hyphen ("acs-" +
    "riverside.csv"). known: the words the report writes inside a line, which tell a word that has a hyphen ("long-" +
    "term", "state-of-" + "the-art", "ready-" + "made") from a broken one ("high-" + "way", "sur-" + "rounding")."""
    def join(m):
        rest, before = m.group(1), re.search(r"[A-Za-z\-]*$", text[max(0, m.start() - 40):m.start()]).group(0).lower()
        after = re.match("[a-z-]*", rest).group(0)
        last, first = before.split("-")[-1], after.split("-")[0]
        keep = re.search(r"\.\w{2,4}\b|/", rest) or last + first not in known and (
            f"{last}-{first}" in known or f"{before}-{after}" in known or last in _HYPHENED and not re.match("teen|ty$", first)
            or "-" in before and (first in known or last in STOP) or {last, first} <= known and len(first) > 2)
        return ("-" if keep else "") + rest
    return _BROKEN.sub(join, _BESIDE_A_FIGURE.sub("-", text))


def _words_of(pages):
    """The words a report writes inside its lines, with and without a hyphen, in small letters."""
    found = set()
    for t in pages:
        found.update(re.findall(r"[a-z]+(?:-[a-z]+)*", re.sub(r"(?<![a-z\-])[a-z\-]*-[ \t]*\n\s*[a-z]+", " ", t.lower())))
    return frozenset(found | {"-".join(pair) for w in found if w.count("-") > 1 for pair in zip(w.split("-"), w.split("-")[1:])})


def prose_streams(page_text, known=frozenset()):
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
            if not at_start and (states and _BULLET.match(cell) or _NEW_POINT.match(cell)):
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
        text = _join_broken(LINE_END.join(_paragraphs(parts)), known)
        streams.append(re.sub(r"[^\S\n]+", " ", text).strip())
    return streams


def _paragraphs(parts):
    """A column's lines without the breaks inside a sentence: one whose sentence clearly goes on after an empty line, a
    table or a picture ("… cooked by all of the" / "Ashby kitchens …")."""
    out = []
    for i, part in enumerate(parts):
        if part == "\n" and out and out[-1] not in ("\n", HEAD):
            after = next((x for x in parts[i + 1:] if x != "\n"), HEAD)
            if after != HEAD and not _NEW_POINT.match(after) and not re.search(r"[.!?:;][”\"’)]?$", out[-1]) and (
                    after[:1].islower() or out[-1].split()[-1].lower() in STOP or re.search(r"[,\-–—&]$", out[-1])):
                continue
        out.append(part)
    return out


_LABELISH = re.compile(r"[£$€%]|\d[\d,.]*\s*(mn|bn|m|k|billion|million)?\b")


_SIGNS = re.compile(r"(?:^|\n)[ \t]*(?:[●○◦▪‣∙·■□➢➤✓❖\uf000-\uf0ff]|\(cid:\d+\))\s+(?=\S)")
_DASHES = re.compile(r"(?:^|\n)[ \t]*[o*\-–\xad][ \t]+(?=[“\"(]?[A-Z0-9$€£])")


_POINTS = re.compile(r"(?:^|\n)[ \t]*(?=(\d{1,2})[.)][ \t]+[“\"(]?[A-Z0-9$€£])")


def _bullets(box):
    """The box with one sign for every kind of bullet, so that points without a full stop stay apart. A dash or an "o" is
    one only beside others: a line can start with a dash that belongs to its sentence. Lines numbered one after the other
    are points too, unless they are the notes of the page."""
    box = _SIGNS.sub("\n• ", box)
    if "•" in box or len(_DASHES.findall(box)) > 1:
        box = _DASHES.sub("\n• ", box)
    points = [int(n) for n in _POINTS.findall(box)]
    if len(points) > 1 and all(b == a + 1 for a, b in zip(points, points[1:])) and not _starts_a_note(" ".join(box.split())):
        box = _POINTS.sub("\n• ", box)
    return box


_LAST_MARK = re.compile(r"(?:(?<=[A-Za-z%)\]”\"’][.!?])\s?|(?<=\b(?:19|20)\d\d\.)|(?<=[”\")]))"
                        r"\d{1,3}(?:[,–-]\s?\d{1,3})*$|\s?\[\d{1,3}(?:[,–-]\s?\d{1,3})*\]$")


def _says_it_in_short(box):
    """A short box that states a figure, though it ends on the mark of a note ("… in its first year.5", "… the season [12]") or
    has no full stop ("• Served 412 meals to older residents"). "Homes sold 1,240" is a label."""
    bare = _LAST_MARK.sub("", box)
    if bare != box and _prose(bare) and _ANY_VERB.search(bare) or any(map(_states_figure, split_sentences(bare))):
        return True
    return box.startswith("•") and any(
        len(p.split()) >= 4 and _ANY_VERB.search(" " + p[:1].lower() + p[1:]) and meaningful(find_numbers(p))
        for p in (x.strip() for x in box.split("•")))


_OF_A_POINT = re.compile(r"^\W*(\d{1,2})[.)]\s+(?=[“\"(]?[A-Z$€£\d])")          # "10. Marlowe has 50 kitchens"


def _goes_on(last, b):
    """True when a sentence or a bullet runs over from one box to the next: "• … a table went up from" + "$31 to $40.",
    "• … lent 35% of its spare" + "tables to schools.", "• … guests who pay 45%" + "ARP or less;",
    "… up to 46%" + "(Marlowe, 2024)."."""
    if not _prose(last) or re.search(r"[.!?:;][)\"”]?$|[)\"”]$", last) or _SIGNS.match(b) or re.match(r"•|o\s+[A-Z]", b):
        return False
    if b[0] in "([" and _CITE.match(b):
        return True
    small, bullet, hangs = b[:1].islower(), bool(_BULLET.match(last)), last.split()[-1].lower() in STOP
    if small and re.search(r"[a-z]-$", last):
        return True
    if last.count("(") > last.count(")") and b.count(")") > b.count("("):
        return True
    if bullet and re.search(r";(?: and| or)?$", b) and len(b.split()) < 30:
        return True
    if hangs and re.match(r"[£$€]?\d", b) and not re.match(r"\d{1,3}\s+[A-Z]", b) and not _starts_a_note(b):
        return True
    return small and (hangs or (bullet or len(last.split()) > 7) and bool(re.search(r"[.!][”\")]?(?:\d{1,3})?$", b)))


def _join_boxes(a, b, known):
    return " ".join(_join_broken(a + LINE_END + b, known).split())


def _whole_boxes(boxes, known=frozenset()):
    """The page's text boxes, cleaned, with a sentence that runs over several of them put back together."""
    out = [" ".join(_join_broken(_bullets(b), known).split()) for b in boxes]
    out = [b for b in out if re.search(r"\w", b) and not b.startswith(OCR_MARK) and not b.isdigit()]    # a page number between two halves
    points = [int(m.group(1)) if m else None for m in map(_OF_A_POINT.match, out)]
    for i in range(len(out) - 2, -1, -1):               # from the end, where the full stop is that shows a sentence went on
        while i + 1 < len(out) and _goes_on(out[i], out[i + 1]) and not (
                points[i + 1] and points[i + 1] - 1 in (0, *points[:i + 1])):   # the next point of a numbered list
            out[i:i + 2], points[i:i + 2] = [_join_boxes(out[i], out[i + 1], known)], points[i:i + 1]
    return out


def _labels(b):
    """A long box of table cells or chart labels run together: no verb, no bullet and no full stop inside, and mostly capitals
    or figures."""
    if "•" in b or re.search(r"[a-z)][.!?]\s+[A-Z]", b) or any(r.search(b) for r in (_VERB, _STATES, _ANY_VERB, _SAYS)):
        return False
    found, small = re.findall(r"[^\W\d_]{2,}", b), re.findall(r"\b[a-z]{2,}", b)
    return len(small) < 0.55 * len(found) or len(re.findall(r"\S*\d\S*", b)) > 0.35 * len(b.split())


def _under_the_text(b):
    """True for a note or a source line, which stands under the text of a page."""
    return bool(_NOTE_AT.match(b) or re.match(r"(?:Notes?|Sources?)\b", b))


def _starts_a_note(box):
    """True when a box starts with the number of a footnote that names a source: never the rest of the sentence above it."""
    return box[:1].isdigit() and _names_a_source(*reversed(_by_note(box)[0]))


def box_stream(boxes, known=frozenset(), repeated=()):
    """One stream from a page's text boxes: prose boxes are paragraphs (a box that ends mid-sentence runs on into
    the next), short boxes that state a figure are sentences, short boxes without figures are headings, and chart
    labels are left out. repeated: how many boxes at the top and the bottom of the page are lines that other pages have too;
    they stay by themselves, like headings."""
    top, bottom = repeated or (0, 0)
    parts = [x for b in boxes[:top] for x in (HEAD, " ".join(b.split()), HEAD)]
    texts = _whole_boxes(boxes[top:len(boxes) - bottom], known)
    end = max((i for i, b in enumerate(texts) if not _under_the_text(b)), default=-1)
    for i, b in enumerate(texts):
        cut = i == end and b.split()[-1].lower() in STOP                    # it goes on on the next page
        if _states_figure(b) or _says_it_in_short(b) or _prose(b) and (
                cut or re.search(r"(?:[.!?:;,)\"”]|[;,] (?:and|or)|[a-z]-)$", b) or _VERB.search(b) or _STATES.search(b)
                or len(b) > 120 and not _labels(b)):
            if parts and parts[-1] not in ("\n", HEAD) and not _starts_a_note(b) and (
                    parts[-1].endswith(",") or (b[:1].islower() or _CITE.match(b)) and not re.search(r"[.!?:;)\"”]$", parts[-1])):
                parts[-1] = _join_boxes(parts[-1], b, known)
            else:
                parts += ["\n", b]
        elif len(b.split()) <= 12 and not _LABELISH.search(b) and b[:1].isupper():
            parts += [HEAD, b, HEAD]
    return " ".join(parts + [x for b in boxes[len(boxes) - bottom:] for x in (HEAD, " ".join(b.split()), HEAD)])


def page_streams(doc, p, text, known=frozenset(), repeated=()):
    """The page's running text: from its text boxes when the report has them, else from the line layout."""
    boxes = doc.blocks[p - 1] if getattr(doc, "blocks", None) and len(doc.blocks) >= p else None
    if boxes:
        return [box_stream(boxes, known, repeated)]
    return prose_streams(text, known)


def _repeated(blocks):
    """For each page, how many of its first and of its last boxes are lines that stand there on at least three pages (on both
    of two), such as the report's title, and page numbers. A statement with a figure counts as text on the first page that
    has it, and with another figure it is another statement. The number before or after a title is the page's."""
    def says(b):
        b = " ".join(b.split())
        return _states_figure(b if re.search(r"[.!?]$", b) else re.sub(r"^\d{1,3}\s|\s\d{1,3}$", "", b))

    def same(b):
        return re.sub(r"\W+" if says(b) else r"[\W\d_]+", "", b).lower() if len(b) < 200 else None
    seen = Counter(k for boxes in blocks for k in {same(b) for b in (*boxes[:2], *boxes[-2:])} if k)
    out, told = [], set()

    def run(boxes):
        n = 0
        for b in boxes[:2]:
            k = same(b)
            if k is None or k and (seen[k] < min(3, len(blocks)) or k not in told and says(b)):
                break
            n += 1
        return n
    for boxes in blocks:
        top = run(boxes)
        out.append((top, run(boxes[top:][::-1])))
        told.update(same(b) for b in (*boxes[:2], *boxes[-2:]))
    return out


def _parts(stream):
    """The stream's headings and paragraphs as (is a heading, text)."""
    return [(head, p.strip()) for head, b in blocks(stream) for p in ([b] if head else b.split("\n")) if p.strip()]


def _over_the_page_end(here, there, repeated, known):
    """Two pages' streams with a sentence that runs from one to the other put together where it starts. Between its halves
    can stand notes and the lines that every page has."""
    a, b = _parts(here), _parts(there)
    (_, bottom), (top, _) = repeated
    end = len(a) - bottom
    while end > 0 and not a[end - 1][0] and _under_the_text(a[end - 1][1]):
        end -= 1
    if not end or len(b) <= top or a[end - 1][0] or b[top][0]:
        return here, there
    last, first = a[end - 1][1], b[top][1]
    broken = bool(re.search(r"[a-z]-$", last))
    if not _prose(last) or re.search(r"[.!?:;][”\"’)\]]*(?:\d{1,3})?$|[”\")]$", last) or _starts_a_note(first) or not (
            first[:1].islower() or last.split()[-1].lower() in STOP and re.match(r"[£$€]?\d(?!\d{0,2}\s+[A-Z])", first)
            ) or broken and not first[:1].islower():
        return here, there
    _, cut = _spans(first)[0]
    rest = re.sub(r"^\d{1,3}(?=\s+[A-Z“\"(])", "", first[cut:].lstrip()).strip()
    a[end - 1] = (False, _join_boxes(last, first[:cut], known))
    b[top:top + 1] = [(False, rest)] if rest else []
    return tuple(" ".join(f"{HEAD} {t} {HEAD}" if head else f"\n {t}" for head, t in parts) for parts in (a, b))


def report_streams(doc):
    """The running text of every page of a report, [[stream, …], …], with the words broken at a line end and the sentences
    that run over a page end put together. What was read from pictures is left out: it is a source, not a claim."""
    texts = [t.split(OCR_MARK)[0] for t in doc.pages]
    boxes = getattr(doc, "blocks", None) or []
    known, repeated = _words_of(texts), _repeated(boxes) if len(boxes) > 1 else [(0, 0)] * len(boxes)
    out = [page_streams(doc, p, t, known, repeated[p - 1] if p <= len(repeated) else ()) for p, t in enumerate(texts, 1)]
    for p in range(len(out) - 1):
        if p + 1 < len(repeated) and boxes[p] and boxes[p + 1]:
            out[p][0], out[p + 1][0] = _over_the_page_end(out[p][0], out[p + 1][0], repeated[p:p + 2], known)
    return out


def report_text(doc):
    """Each page of a report as it is read for claims, for showing it marked: in reading order, one paragraph or heading per
    block, without tables and chart labels."""
    return ["\n\n".join(part.strip() for s in page for part in s.replace(HEAD, "\n").split("\n") if part.strip()) for page in report_streams(doc)]


def reading_text(page_text, boxes=None, known=frozenset()):
    """The page's running text in reading order, column by column, one paragraph or heading per block, for showing
    the report marked. Tables and chart labels are left out, as they are for claims."""
    blocks = []
    for s in ([box_stream(boxes, known)] if boxes else prose_streams(page_text.split(OCR_MARK)[0], known)):
        for part in s.replace(HEAD, "\n").split("\n"):
            part = part.strip()
            if part:
                blocks.append(part)
    return "\n\n".join(blocks)


_REFS_HEAD = re.compile(r"^\s*(\d+(\.\d+)*\.?\s+)?(references|bibliography|works cited|literature( cited)?|"
                        r"reference list|sources and references)\s*:?\s*$", re.I)
_REFS_END = re.compile(r"^\s*(annex|appendix|appendices|endnotes|notes|about the authors?)\b", re.I)
# A reference-list entry outside a list with its own heading: "Surname (2025) 'Title'" or "Surname, A. B. (2025, March 3).
# Title."
_REF_ENTRY = re.compile(r"\(\d{4}[a-z]?\)[,.:]?\s*[‘'“\"]"
                        r"|^\W*[A-Z][\w'’\-]+, (?:[A-Z]\.[\s,&]*)+.{0,200}?\((?:19|20)\d\d[a-z]?(?:, [A-Z][a-z]+\.?(?: \d{1,2})?)?\)\.")
# "References Marlowe, J. (2023). …" in one paragraph, and what an entry of a list holds besides its names and title.
_REFS_START = re.compile(r"\s*(?:references|bibliography|works cited|literature cited)\s*:?\s+(?=[*“\"]?[A-Z])", re.I)
_NO_NAME = r"(?!(?:In|By|On|As|At|Of|For|From|Since|During|Between|Until|After|Before|Over|With|Through|Under|According|Following)\b)"
_ENTRY_SIGN = re.compile(
    r"https?:|www\.|\bdoi\b|\b(?i:retrieved (?:from|on)|(?:accessed|viewed) (?:on )?(?:\d|[A-Z]))|\bpp?\.\s?\d|\bVol\b\.?\s?\d|\b\d+\s?\(\d+\)"
    r"|\b(?:Press|Journal|Publish(?:ing|ers?))\b|^\W*—{2}"
    r"|^\W*" + _NO_NAME + r"[A-Z](?:(?!\s(?:is|are|was|were|has|have|had)\s).){0,200}?"
    r"(?:\((?:19|20)\d\d[a-z]?(?:,[^()]{1,20})?\)[.,:]|[.,]\s(?:19|20)\d\d[a-z]?[.,:]\s)(?!\s*[a-z])"
    # "Ashby Council 2023, Kitchens", "Okafor, L and Tilbury, M 2021, What", but "In May 2024, Ashby" is a sentence
    r"|^\W*" + _NO_NAME + r"(?!The\b|This\b)"
    r"(?:[A-Z][\w’'&.\-]*,?\s|\([^()]{1,80}\)\s|(?:and|of|the|for|on|in|et|al\.|&)\s){1,14}(?:19|20)\d\d[a-z]?,\s[A-Z0-9‘“]")
# A note on method, such as "Percentages are calculated from the rounded counts" or "Numbers may not add up
# because of rounding", which describes how figures were made and states no claim.
_METHOD_NOTE = re.compile(r"^\W*\d{0,2}\s*(?:Note:?\s*)?(?:Percentages|Numbers|Figures|Totals|Values|Sums)\s+"
                          r"(?:are|were|may|might|do|have been)\b[^.%$€£]*\b(?:round(?:ed|ing)|calculated|sum|add(?: up)?)\b", re.I)

# A publication listing such as "CRS Report R48941, Title, by Name" ("related products"), which states no claim.
_PUB_ENTRY = re.compile(r"^\W*(?:[\w.-]+\s+){0,3}?(?:CRS|GAO|NAO)\s+(Report|In Focus|Insight|Legal Sidebar)\s+[A-Z]{1,4}[-\d]{3,9}\b[^.]*,\s+by\s+[A-Z]")


def _reads_as(text):
    """"entry" for a paragraph that reads like an entry of a reference list, "text" for running text, "" for anything else."""
    if _REF_ENTRY.search(text) or _ENTRY_SIGN.search(text):
        return "entry"
    found = re.findall(r"[A-Za-z]{2,}", text)
    return "text" if _states_figure(text.strip()) or len(found) > 6 and sum(w.islower() for w in found) > 0.6 * len(found) \
        and _VERB.search(text) and re.search(r"[.!?]", text) else ""


def _list_is_over(paragraphs):
    """True when the paragraphs that follow on this page are running text again and not more entries of the list."""
    kinds = [k for k in map(_reads_as, paragraphs[:10]) if k][:4]
    return kinds[:1] == ["text"] and 2 * kinds.count("text") >= len(kinds)


def blocks(stream):
    """The stream as (is_heading, text) pairs."""
    return [(bool(i % 2), b) for i, b in enumerate(stream.split(HEAD)) if b.strip()]


# A sentence ends at a full stop and a space, with the number of a footnote between them ("early.12 The", "in 2024.56 The",
# "early.iv The", "early.[12] The") or a closing quotation mark ("“… early.” The"), and where a paragraph or a bullet starts.
_MARK = r"\d{1,3}(?:[,–-]\s?\d{1,3})*"
_END = re.compile(
    r"(?<=[.!?])\s+(?=[A-Z“\"(•])|(?<=\.[”\"])\s+(?=[A-Z“\"(])"
    r"|(?:(?<=[A-Za-z)%\]”\"’][.!?])|(?<=[.!?][”\"’])|(?<=\d\.))(?P<mark>" + _MARK + r"|[ivx]{1,6})(?=\s+[A-Z“\"(•]|\s*$|\s\n)"
    r"|(?:(?<=[a-z]{3}[.!?])|(?<=[%)\d][.!?])|(?<=[.!?][)\]]))\s+(?P<figure>(?=[$£€]?\d[\d,.]*%?\s+[A-Za-z]))"
    r"|(?<=[.!?][)\]])\s+(?=[A-Z“\"(•])"
    r"|(?<=[.!?])(?P<ref>(?:\s?\[" + _MARK + r"\])+)(?=\s+[A-Z“\"(•]|\s*$|\s\n)"
    r"|\s\n\s|•")
_NUMBERED = re.compile(r"\b(?:[Nn]os?|pp?|[Ff]igs?|[Ss]ecs?|[Vv]ols?|[Cc]h|[Aa]rts?|[Pp]aras?|ss?|vs?|ver|Jan|Feb|Mar|Apr|Ju[nl]|Aug|Sept?|Oct|Nov|Dec|"
                       r"Blvd|Ave|Rd|Hwy|Dist|hrs?|mins?|secs?)\.$")     # "No.5", "Sept. 12"
# After a figure only a year ("in 2024.56 The") or a code ("Rule C-31-47.58 The", "Covid-19.4 The") can end there: "3.4 The".
_ENDS_IN_A_CODE = re.compile(r"(?:(?<![\d.,])(?:19|20)\d\d(?:[-–/]\d\d(?:\d\d)?)?|\b[A-Za-z]\w*(?:-\w+){2,}|\bcovid-19)\.$", re.I)
# Full stops that belong to a short form or to a name, not to the end of a sentence: "the U.S. Department", "Dr. Okafor",
# "Pub. L. No. 118-412", "Marlowe et al. (2023)", "J. R. Marlowe", "Marlowe, J. (2023)".
_SHORT_FORM = re.compile(
    r"(?:\b(?:Dr|Mrs?|Ms|Prof|Sen|Rep|Gov|Gen|Hon|Rev|St|Ft|Mt|Jr|Sr|Pub|Pub\. L|Exec|Vol|Figs?|Secs?|Arts?|Ch|Eds?|Div|Dept|Univ|"
    r"Assn|Inc|Corp|Co|Ltd|Bros|GOV|Stat|Reg|Cong|Sess|vs?|cf|al|e\.g|i\.e|approx|est|incl|excl|min|max|avg|sub|ext|cap|reg)|(?<![\w.])(?:[A-Z]\.)+[A-Z])\.$")
_INITIAL = re.compile(r"(?:^|[(\[,;&/“\"]\s?|\b(?:by|and|from|with|of)\s|(?<![\w.])[A-Z]\.\s?|\b(?!(?:Group|Plan|Phase|Type|Class|Option|"
                      r"Section|Appendix|Table|Figure|Exhibit|Annex|Part|Grade|Scenario|Category|Zone|Building|Unit|Block|Route|"
                      r"Tier|Level|Schedule|Title|Site|Area|Ward|Vitamin)\s)[A-Z][a-z][\w'’\-]*,?\s)[A-Z]\.$")
_STARTERS = STOP | _COMMON | set("""additionally another currently finally furthermore however instead moreover one similarly
there therefore these throughout thus today together two three several""".split())


# The number of the next point after a bracket or a quotation: "(18 percent) 12. Halls …".
_NEXT_NUMBER = re.compile(r"(?<=[”\")])\s+(?P<n>\d{1,2}[.)])$")


def _runs_on(before, after):
    """True when the full stop at the end of before doesn't end a sentence."""
    if not (_SHORT_FORM.search(before) or _INITIAL.search(before)):
        return False
    if re.match(r"Nos?\.\s?\d", after):          # "Pub. L. No. 118-412"
        return True
    word = re.match(r"[“\"]?([A-Za-z]+)", after)
    return not (word and word.group(1).lower() in _STARTERS)


def _spans(block):
    """Where the block's sentences start and end."""
    spans, start = [], 0
    quoted = [m.span() for m in _QUOTE.finditer(block)]
    for m in _END.finditer(block):
        if m.start() < start:                                   # inside a citation that went with the sentence before
            continue
        end = m.start()
        if "\n" not in m.group(0) and m.group(0) != "•":
            if any(a < end < b for a, b in quoted):             # a quotation of two sentences is one quotation
                continue
            before, after = block[max(0, end - 60):end], block[m.end():].lstrip()[:30]
            if _runs_on(before.rstrip(")]"), after) or (m.group("mark") or m.group("figure") is not None) and (
                    _NUMBERED.search(before) or re.search(r"\d\.$", before) and not _ENDS_IN_A_CODE.search(before)):
                continue
            if m.group("figure") is not None and (block.count("(", start, end) > block.count(")", start, end)):
                continue                                        # "(… in the plan. 30 cooks …)" stays one
            number = _NEXT_NUMBER.search(block, max(start, end - 12), end)
            if number:
                spans.append((start, number.start()))
                start = number.start("n")
                continue
            cite = _CITE.match(block, m.end()) if after[:1] == "(" else None
            if cite:                                            # "… every day. (Marlowe 2023, p. 5) Cooks …"
                spans.append((start, cite.end()))
                start = cite.end()
                continue
            if after[:1] == "(" and before[-1:] in "”\"":
                continue
            if m.group("ref"):
                end = m.end()
        spans.append((start, end))
        start = m.end()
    return [*spans, (start, len(block))]


def split_sentences(block):
    parts = [block[a:b].strip() for a, b in _spans(block)]
    return [p for p in parts if len(p) > 12 or _states_figure(p)]


# A line of a table of contents.
_LEADERS = re.compile(r"(?:\.\s?){5,}|…\s?…|_{5,}")
_CODE = re.compile(r"\(cid:\d+\)")           # a letter in a font the file doesn't explain


def _unreadable(s):
    """True when a line is mostly letters that couldn't be read."""
    codes = len(_CODE.findall(s))
    return codes >= 3 and codes > len(re.findall(r"[A-Za-z]{2,}", _CODE.sub(" ", s)))


# A note that only names a publication ("Marlowe, “Kitchens of the County,” Ashby Institute, March 3, 2021, p. 12.") is a
# source, like an entry of a reference list: around its title, date and web address stand names, not a statement.
_LINK = re.compile(r"(?:https?://|www\.|\bdoi:|(?<![\w.\-])[\w\-]{1,63}(?:\.[\w\-]{1,63}){0,8}\.[a-z]{2,6}/)\s?\S*"
                   r"(?:\s(?:[\w%.#=~+\-]*(?:/|%[0-9A-F]{2})\S*|#\S+|\w+(?:[-_]\w+){2,}\S*))*", re.I)     # "www.example.org/ council/the-list"
_TITLE = re.compile(r"(?P<by>^\W*|[,;.)\]–—]\s?|\b[A-Z][\w.’'&\-]*,?\s|\b(?:see|also|in|and)\s)"
                    r"(?:[“\"](?P<double>[A-Z0-9][^“”\"]{5,300}[,.?!])[”\"]|‘(?P<single>[A-Z0-9][^‘]{5,300}?)’(?=[,.;]|\s\())")
_DATED = re.compile(r"\b(?:19|20)\d\d\b|\b(?:pp?|Vol|No)\.\s?\d")
_PUBLISHED = re.compile(r"\([^()]*(?:\bPress\b|\bPublish|\bBooks\b|D\.C\.:)[^()]*\b(?:19|20)\d\d\)")     # "(Washington, D.C.: May 3, 2020)"
_ENDS_IN_A_DATE = re.compile(r",(?:\s(?:\d{1,2}\s)?(?:" + MONTH + r"\s)?(?:\d{1,2},\s)?(?:19|20)\d\d[.,]?)?$")
# "updated 5 September 2024", "(accessed 14 March 2025)", "archived at": no verbs there. "Ashby published 412 recipes" has one.
_NOTE_WORD = re.compile(
    r"(?:^|(?<=[,;:(\[.”’\"'>])|(?<=[,;:(\[.”’\"'>]\s)|\b(?:last|as|peer|first)[\s-])(?:accessed|adapted|adopted|amended|archived|"
    r"cited|codified|edited|effective|filed|introduced|issued|modified|posted|prepared|published|quoted|released|reprinted|"
    r"retrieved|reviewed|revised|submitted|translated|updated|visited)\b"
    r"(?=\s*(?:(?:on|at|by|in|from|as)\b\s*)?(?:$|\W|[A-Z]|(?:19|20)\d\d|\d{1,2}\s" + MONTH + "))")
# "412 kitchens", "12 of 412 towns": a count of something, once the numbers of pages, volumes, bills and dates are out.
_COUNT = re.compile(r"(?:^|\b[a-z][\w’'\-]*\s|[,;:)”\"’—–]\s)(?!(?:19|20)\d\d\b)\d[\d,]*(?:\.\d+)?\s(?:of\s\d|(?!and\b|from\b|with\b)[a-z]{4,})")
_NUMBERED_THING = re.compile(
    r"\b(?:pp?|paras?|vol|no|nos|issue|number|ss?|secs?|sections?|ch|chapters?|articles?|art|part|title|rule|bill|act|report|paper|tables?|"
    r"figures?|figs?|appendix|annex|notes?|nn?|at|series|edition|" + MONTH + r")\b\.?\s?[A-Z]{0,4}-?\d[\d.,:()–\-]*", re.I)
_MADE_FROM = re.compile(r"\b(?:based|derived|compiled|calculated|adapted|collected|supplied|provided|obtained|estimated)\s(?:on|from|by|with|using)\b")
# Words of a statement, in lower case only: "May 12, 2024" and "Will Marlowe" say nothing.
_SAYS = re.compile(
    _VERB.pattern + r"|\b[Aa]ccording\b|\b(?:that|who|which|because|while|says?|tells?|told|writes?|wrote|argues?|claims|states|"
    r"describes?|defines?|refers?|means|calls?|suggests?|indicates?|implies|imply|requires?|assumes?|considers?|serves?|opens?|"
    r"runs?|ran|makes?|gives?|gave|given|gets?|got|goes|went|gone|comes?|came|keeps?|kept|takes?|taken|allows?|helps?|leads|"
    r"causes?|affects?|receives?|identif(?:y|ies)|reflects?|exists?|seems?|appears?|continues?|begins?|began|equals?|equates?|"
    r"yields?|compares?|produces?|employs?|operates?|offers?|left|met|bought|brought|rel(?:y|ies)|var(?:y|ies)|agrees?|known|"
    r"shown|seen|works?|lives?|feeds?|hires?|raises?|ranks?|lists|puts|highlights?|summari[sz]es?|supports?|sends?|sent|stands?|stood|wants?)\b")


def _is_title(m):
    """A quoted string is a title in capitals ("Kitchens of the County,") or after the author's name ("Marlowe K, ‘The county
    should open its kitchens’,")."""
    words = re.findall(r"\b[A-Za-z][\w’'\-]{3,}", m.group("double") or m.group("single"))
    return (sum(w[0].isupper() for w in words) >= 0.6 * len(words)
            or bool(re.search(r"\w", m.group("by"))) or m.group("by").strip() in (",", ".", ")") and len(words) <= 20)


def _names_a_source(s, note=False):
    """note: the line is known to be a note, whose title needs no date beside it ("42 Marlowe, “Fixing the Kitchens.”")."""
    line = re.match(r"\W*(?:Sources?|Data sources?)\s*:", s)
    # a web address in brackets stands beside a statement: "Ashby serves 412 meals (https://…)"
    link = any(s.count("(", 0, m.start()) <= s.count(")", 0, m.start()) for m in _LINK.finditer(s))
    bare = " ".join(_LINK.sub(" ", s).split())
    rest = _TITLE.sub(lambda m: m.group("by") + " " if _is_title(m) else m.group(0), bare)
    numbered = note or bool(_LEAD.match(s))
    small, names = len(re.findall(r"\b[a-z]{4,}\b", rest)), len(re.findall(r"\b[A-Z][\w’'&.\-]*", rest))
    if not (line or rest != bare and (note or link or _DATED.search(rest)) or _PUBLISHED.search(rest)
            or link and (not small or re.search(r"[,;:]\s*\w", rest))
            or numbered and rest.count(",") > 1 and names > small and _ENDS_IN_A_DATE.search(rest)):
        return False
    rest = " ".join(re.sub(r"\bto\s[a-z]+", " ", _MADE_FROM.sub(" ", rest) if line else rest).split())   # "How to run a kitchen"
    rest = _NOTE_WORD.sub(" ", rest)
    return small <= names and not (_COUNT.search(_NUMBERED_THING.sub(" ", rest)) or re.search(r"[$€£¥%]|\bper\s?cent\b", rest) or _SAYS.search(rest) or _STATES.search(rest)
                                   or _ANY_VERB.search(rest))


def _says_something(s):
    """A sentence says something about the work it cites; a title with a year ("Household Income (2024)") and an entry of a
    reference list only name something."""
    rest = _CITE.sub(" ", s)
    return bool(_SAYS.search(rest) or _STATES.search(rest) or _ANY_VERB.search(rest)
                or re.search(r"^[a-z]|[.!?][”\")\]]*$", s) and len(re.findall(r"\b[a-z][\w’'\-]{3,}", rest)) > 1)


# The number of a note: "9 Okafor", "9. Okafor" or, as some agencies print it, "9Okafor".
_NUMBER_OF = r"(\d{1,3})(?:[.)]\s*|\s+|(?=(?!(?:[KMGT]Wh|[MG]bps|[MG]Hz)\b)[A-Z][A-Za-z]{2}))"
_NOTE_AT = re.compile(r"(?<!\S)" + _NUMBER_OF + r"(?=[“\"‘'(\[]?[A-Z]|https?:|www\.)")
_AFTER_A_LINK = re.compile(_LINK.pattern + "$", re.I)


def _by_note(block, marks=()):
    """The block's paragraphs as (is a note, text), with the notes that share a text box taken apart: "8 Ashby Institute, …
    https://example.org/a. 9 Okafor, …". A number starts a note after a web address, and after a full stop when it goes on
    from the note before it or the page marks it."""
    out = []
    for text in block.split("\n"):
        start, last, note = 0, None, False
        for m in _NOTE_AT.finditer(text):
            n, before = int(m.group(1)), text[max(0, m.start() - 400):m.start()].rstrip()
            if not before.strip():
                first, last = m.end(), n
                continue
            if last is not None and n == last + 1 and not note:  # "12 States have laws. 13 States have none." are counts
                opening = text[first:m.start()].strip()
                known = (str(last) in marks or _AFTER_A_LINK.search(before) or _names_a_source(opening, True)
                         or not {w.lower() for w in opening.split()[:3]} & {w.lower() for w in text[m.end():].split()[:3]})
            goes_on = last is not None and n == last + 1 and (note or known)
            if not (_AFTER_A_LINK.search(before)
                    or (goes_on or m.group(1) in marks) and re.search(r"[.!?;][”\"’')\]]*$|,[”\"’]$", before)):
                continue
            if goes_on and not note:                            # so the number the text starts with is a note's too
                start, note = first, True
            out.append((note, text[start:m.start()].strip()))
            start, last, note = m.end(), n, True
        out.append((note, text[start:].strip()))
    return out


# The number a footnote starts with: "22 TASTE brings cooks together", when the page marks a note 22, and "26 These towns …".
_LEAD = re.compile(r"\W*" + _NUMBER_OF + r"(?!" + MONTH + r"\b)(?=([A-Z][\w’']*))")
_NOTE_MARK = re.compile(r"(?:(?<=[a-z)\]”’\"%!?;:])|(?<=[A-Za-z)\]”’\"%][.,]))(\d{1,3})(?![\d%]|[.,]\d)")


# The mark of a note set apart from its sentence by a space: "… in the town. 21 Throughout the year, …".
_APART = re.compile(r"(?:(?<=[a-z%)\]][.!?])|(?<=[.!?][”\"’)])|(?<=\b(?:19|20)\d\d\.))\s+(\d{1,3})"
                    r"(?=\s+[“\"(]?(?!" + MONTH + r"\b)([A-Z][\w’']*)|\s*$)")
_LINE_OF_A_NOTE = re.compile(r"(?m)^[^\S\n]*" + _NUMBER_OF + r"(?=[“\"‘'(\[]?[A-Z]|https?:|www\.)")


def _notes(texts, streams):
    """For each page two sets of numbers: of the notes that stand on it ("12 Okafor …" starts a line, the text has a mark 12, and
    there is a note 11 or 13 as well), and these together with the marks that follow one another in the text."""
    marks = [[int(a or b) for s in page for a, _, b in re.findall(_APART.pattern + "|" + _NOTE_MARK.pattern, s)] for page in streams]
    notes = [{int(n) for n in _LINE_OF_A_NOTE.findall(t)} & {*m, *map(int, _NOTE_MARK.findall(t))} for t, m in zip(texts, marks)]
    known, out = set().union(*notes), []
    for p, here in enumerate(notes):
        near = sum(marks[max(0, p - 1):p + 2], [])
        row = {n for a, b, c in zip(near, near[1:], near[2:]) if (b, c) == (a + 1, a + 2) for n in (a, b, c)}
        here = {n for n in here if {n - 1, n + 1} & known}
        out.append(({str(n) for n in here}, {str(n) for n in here | row}))
    return out


def _close_up(text, known):
    """The text with the marks of notes that stand apart put right behind their sentences, where one is known for a mark: nothing
    or a word that no count has after it follows ("15", "21 The cooks"), or its number is one of the known ones."""
    def mark(m):
        before = text[max(0, m.start() - 60):m.start()]
        if any(r.search(before) for r in (_SHORT_FORM, _NUMBERED, _INITIAL)) or m.group(2) and not (
                m.group(2).lower() in _STARTERS or m.group(1) in known):
            return m.group(0)
        return m.group(1)
    return _APART.sub(mark, text)


def _without_its_number(s, notes):
    m = _LEAD.match(s)
    return s[m.end():] if m and (m.group(1) in notes or m.group(2).lower() in _STARTERS) else s


# Figures that state nothing: a place in the document ("Section 3.4.1", "Tables 11 and 12", "pages 61-64"), a number in a
# name ("K-12", "Covid-19"), the mark of a source ("[12]") and a sign that couldn't be read ("(cid:190)", often a bullet).
# "Section 12 of the Act" and "Section 1204" are places in another work, which can be checked.
_AT = r"(?:[A-Z]{1,4}[-–.]?)?\d+(?:[.\-–]\d+)*[a-z]?(?!\d|\s?%)"
_PLACE = re.compile(
    r"\b(?:(?P<many>(?:sections|chapters|figures|figs\.|tables|charts|exhibits|appendices|annexes|boxes|pages|paragraphs|paras\.)\s+)"
    r"|(?:sections?|chapters?)\s+(?!\d{3})|(?:figure|fig\.|table|chart|exhibit|appendix|annex|box|page|paragraph|para\.)\s+)" + _AT +
    # "Tables 11, 12 and 14", but "In Table 3, 45 to 54 kitchens …" and "In Tables 2 and 3, 45 kitchens …" go on with figures
    r"(?:(?:,?\s(?:to|through)\s|\s?[–-]\s?)" + _AT + r"|(?(many),\s" + _AT + r"(?=,|\s(?:and|or|to|through|&)\s)|(?!)))*"
    r"(?:,?\s(?:and|or|&)\s" + _AT + r"(?:(?:\s(?:to|through)\s|\s?[–-]\s?)" + _AT + r")?)*"
    r"(?!(?:\([a-z0-9]+\))*\s+of\s+(?!this\b|our\b))", re.I)
_IN_A_NAME = re.compile(_CODE.pattern + r"|\[" + _MARK + r"\]|(?<=[A-Za-z])(?<!\bin)(?<!\bmid)(?<!\bearly)(?<!\blate)(?<!\bunder)(?<!\bover)(?<!\baged)[-–]\d{1,3}(?![\d\-–.,]*\d|\s?(?:%|percent\b|per cent\b|thousand\b|million\b|billion\b))")

# The mark of a note inside a sentence ("winter dinners:45", "that winter;52 but", "38%24 of the people") and a numbered aim
# of the report itself ("Objective 4.2"), the number of a submission ("sub. 612") and the day a page was read.
_NO_FIGURE = re.compile(
    r"\b[Ss]ub(?:s?\.|missions?)\s(?:[Nn]o\.?\s)?\d+(?:(?:,|\sand|\s?[-–])\s?\d+)*\b(?!\s?%)|\b(?:[Aa]ccessed|[Rr]etrieved|[Vv]iewed)(?:\son)?:?\s\d{1,2}(?=\s[A-Z]|\s*$)"
    r"|\b[a-z]{1,4}\.\s\d+(?=,\spp?\.)|"
    r"(?:(?<=[a-z)\]”%][;:])|(?<=%))\d{1,3}(?![\d%]|[.,:]\d|[A-Za-z])"
    r"|\b(?:Objective|Strategy|Goal|Action|Recommendation|Standard|Priority|Principle|Criterion|Indicator|Measure|Requirement|Task|"
    r"Step|Milestone|Finding|Question|Option|Scenario|Phase|Activity|Outcome|Output|Policy)\s\d+(?:\.\d+)+"
    # the version of a licence, where its name or the word "version" says so: "CC BY 4.0", "Apache License, Version 2.0". With
    # a unit it is a figure: "under CC BY 4.5 million photos"
    # The end of the name alone counts too, where the layout cuts it: "Derivatives 3.0 Scotland Licence"
    r"|(?:\bCC[ -]?(?:BY|0)(?:[ -](?:SA|NC|ND))*|\bCreative Commons(?:[ -](?:[A-Z]\w*|and|&|licen[cs]e))*|\b(?:Derivatives|Non[ -]?[Cc]ommercial|Share[ -]?[Aa]like)(?=\s\d\.\d\s(?:(?:[A-Z]\w+|and)\s){1,5}Licen[cs]e\b)|\bApache(?:\s[Ll]icen[cs]e)?|\bOpen\s(?:[A-Z]\w+\s){1,3}Licen[cs]e|\b[A-Z]\w+\sPublic\sLicen[cs]e|[Ll]icen[cs]e,?\s(?=[Vv]))"
    r",?[\s-]?(?:[Vv]ersion\s|[Vv]\.?(?=\d))?\d\.\d(?![\w%]|[.,]\d|-\w|\s?(?:[%$\u20ac\u00a3\u00a5]|(?!IGO\b)[A-Z]{2,4}\b|(?i:percent|per cent|thousand|million|billion|trillion)\b)|"
    r"\s(?!(?:licen[cs]e|international|unported|generic|deed|and|or|but|which|that|unless|for|by|in|with|as|from|is|are|was|were|may|can|if|when|where|see|except|only)\b)[a-z])")

# The page, paragraph or volume in a citation: "(Marlowe, 2023, p. 45)".
_PAGE = re.compile(r"\b(?:pp?|paras?|paragraphs?|pages?|ss?|secs?|sections?|ch|chapters?|vol|no|notes?|nn?|fn|slides?|at)\b\.?\s?\d[\d.,–\-]*", re.I)
_N = "one|two|three|four|five|six|seven|eight|nine|ten"
# Figures without a figure: "one in four", "1 in 7", "two-thirds of", "more than half of", "doubled", "three times as many".
_IN_WORDS = re.compile(
    rf"\b(?:{_N}|\d)[ \-](?:in|out of)[ \-](?:every )?(?:{_N}|twenty|\d{{1,2}})\b(?![.,]?\d)"
    r"|(?<!\bfirst )(?<!\blast )(?<!\brecent )(?<!\bnext )\b(?:a|one|two|three|four)[ \-](?:thirds?|quarters?|fifths?|tenths?)\b(?= of\b(?! a century)|[^.]*\b(?:said|were|was|are|had|have)\b)"
    r"|(?<!\bfirst )(?<!\bsecond )(?<!\blatter )(?<!\blast )(?<!\bother )(?<!\btop )(?<!\bbottom )(?<!\bupper )(?<!\blower )(?<!\bbetter )(?<!-income )"
    r"\b(?:one-)?half of\b"
    r"|\b(?:doubled|tripled|quadrupled|halved)\b(?![ \-](?:up|down|as)\b)|\b(?:doubling|tripling|halving) of\b"
    rf"|\b(?:twice|(?:{_N}|\d) times) (?:as|more|the|higher|longer|larger|greater|faster|likelier|lower|less|what|that)\b"
    rf"|\b(?:{_N})-?fold (?:increase|decrease|rise|drop|fall|growth|jump|gain|reduction)\b", re.I)


def _blank(m):
    return " " * len(m.group(0))


def stated(sentence):
    """The figures the sentence states: not the number of a place ("Table 12"), a name ("K-12") or a page it cites."""
    nums = meaningful(find_numbers(sentence))
    if not nums:
        return []
    bare = _NO_FIGURE.sub(_blank, sentence)
    bare = _IN_A_NAME.sub(_blank, _CITE.sub(lambda m: _PAGE.sub(_blank, m.group(0)), _OF_A_POINT.sub(_blank, bare, count=1)))
    if _LEAD.match(sentence) and not re.search(r"\b[a-z]{4,}\b", sentence):       # "34 National Coalition of Town Kitchens."
        bare = re.sub(r"\d", " ", bare, count=len(_LEAD.match(sentence).group(1)))
    # a source named in a note ("Marlowe, Kitchens of the County, Table 12") is all names; what it cites can be checked
    if _PLACE.match(sentence) or _VERB.search(sentence) or re.search(r"\b[a-z]{4,}\b|\b[Ss]ee\b", sentence):
        bare = _PLACE.sub(_blank, bare)
    return [n for n in nums if bare[n.start:n.end] == sentence[n.start:n.end]]


def key_figures(text):
    """The figures a claim states, without rate bases ("per 1,000")."""
    return [n for n in stated(text) if not re.search(r"\bper\s*$", text[max(0, n.start - 6):n.start], re.I)]


def sentences(stream):
    """The stream's sentences. Headings are left out: they state no claim."""
    return [s for head, b in blocks(stream) if not head for s in split_sentences(b)]


def source_note(page_text):
    m = _SOURCE_LINE.search(page_text)
    if not m:
        return ""
    note, rest = m.group(1).strip(), page_text[m.end():].lstrip("\n").split("\n")[0].strip()
    if re.search(r"(?:https?://|www\.)\S*[/\-_=&?]$", note) and re.match(r"[\w%~.-]+", rest):
        note += rest.split()[0]                              # a link cut at the line end goes on in the next line
    return note


def extract(doc, pages=None):
    """Claims in the document, page by page."""
    claims, n = [], 0
    state = {"refs": False}                 # inside a reference list, which states no claims
    last, since = "", 0                     # the work cited last, and how many sentences ago
    texts = [t.split(OCR_MARK)[0] for t in doc.pages]           # text read from images is a source, not a claim
    streams = report_streams(doc)
    numbers = _notes(texts, streams)
    headings = {_letters(part) for page in streams for stream in page for _, b in blocks(stream)
                for part in split_sentences(b) + [b] if len(part.split()) <= 15 and not re.search(r"[“”\"]", part)}
    for p, text in enumerate(texts, 1):
        if pages and p not in pages:
            continue
        note, (notes, known) = source_note(text), numbers[p - 1]
        for stream in streams[p - 1]:
            for s in _claim_sentences(stream, state, notes, known):
                cites = [m.group(0) for m in _CITE.finditer(s)]
                since += 1
                if cites:
                    last, since = cites[-1], 0
                elif last and since <= SAME_WORK_REACH and _SAME_WORK.match(s):
                    cites, since = [last], 0
                nums = stated(s)
                for q in _QUOTE.finditer(s):
                    if len(re.findall(r"\S*\w\S*", q.group(1))) >= 3 and not _all_capitals(q.group(1)) and (
                            cites or _letters(q.group(1)) not in headings):
                        n += 1
                        claims.append(Claim(f"C{n:04d}", "quote", q.group(0), p, "; ".join(cites)))
                if nums or _IN_WORDS.search(s):
                    n += 1
                    claims.append(Claim(f"C{n:04d}", "number", s, p, "; ".join(cites) or note, nums))
                elif cites and _says_something(s):
                    n += 1
                    claims.append(Claim(f"C{n:04d}", "citation", s, p, "; ".join(cites)))
    return claims


def _all_capitals(quote):
    """True for the title of a work or a programme ("Kitchens of the County"): it starts with a capital and has one on every
    word but the small ones, and no verb in small letters."""
    found = re.findall(r"[^\W\d_][\w’'\-]*", quote)
    small = [w for w in found if not w[0].isupper()]
    return bool(found) and found[0][0].isupper() and not any(w.lower() not in STOP or _VERB.fullmatch(w) for w in small)


def _letters(text):
    return re.sub(r"\W+", " ", text).strip().lower()


def _claim_sentences(stream, state, notes=(), known=()):
    """Sentences that can hold a claim: not headings, not the reference list and its entries, not a note that only names a
    source. notes: the numbers of the notes on the page, known: the numbers that can be the mark of one."""
    out = []
    parts = [(head, p) for head, b in blocks(stream) for p in ([b] if head else b.split("\n")) if p.strip()]
    for i, (head, b) in enumerate(parts):
        after = [p for h, p in parts[i:] if not h]
        if head:
            # A "References" heading starts a reference list only when years follow it: in a table of contents
            # it is just an entry.
            if _REFS_HEAD.match(b) and len(re.findall(r"\b(?:19|20)\d{2}\b", " ".join(after)[:3000])) >= 3:
                state["refs"] = True
            elif state["refs"] and _REFS_END.match(b):
                state["refs"] = False
            continue
        begins = _REFS_START.match(b)
        if begins and _reads_as(b[begins.end():]) == "entry":
            state["refs"] = True
        if state["refs"]:
            if begins or not _list_is_over(after):
                continue
            state["refs"] = False
        others = set(notes) - set(_NOTE_MARK.findall(b))        # a paragraph that holds a mark is not the note it points to
        for note, text in _by_note(b, others):
            for s in split_sentences(_close_up(text, known)):
                s = _without_its_number(s, others)
                if not (_REF_ENTRY.search(s) or _PUB_ENTRY.search(s) or _METHOD_NOTE.search(s) or _LEADERS.search(s)
                        or _unreadable(s) or _names_a_source(s, note)):
                    out.append(s)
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

