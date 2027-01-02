"""Find a passage in a source's text, allowing for line breaks, hyphenation and ligatures, so an evidence quote can
be checked word for word against the saved source. Adapted from the Causiva audit toolkit."""
import difflib
import re
import unicodedata
from bisect import bisect_left
from functools import lru_cache
from itertools import islice
from typing import NamedTuple


def plain(s):
    """The text with plain quotes and dashes and without ligatures. Lines, gaps and capitals stay as they are."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("­", "").replace("‑", "-")
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"[‐-–−]", "-", s).replace("―", "—")       # a long dash is punctuation, never a minus or a hyphen


def in_one_line(s):
    s = re.sub(r"(?<=\d)-\s*\n\s*(?=[^\W\d_])", "-", s)          # "the 30-day limit"
    s = re.sub(r"-\s*\n\s*(?=[^\W\d_])", "", s)      # a word split over two lines; never a label or year before a number
    return re.sub(r"\s+", " ", s).strip()


def norm(s):
    return in_one_line(plain(s)).lower()


def tokens(s):
    return re.findall(r"\w+|[%€$£¥]", norm(s))


# ---------- a quote word for word ----------

PIECE = re.compile(r"[^\W\d_]+|(?:(?<![^\s$€£¥(|—-])\.)?\d+(?:[.,]\d+)*|[%€$£¥]")
NOTE = re.compile(r"\[\d{1,3}(?:\s*[,-]\s*\d{1,3})*\]")       # "[12]", "[3, 4]"
NUMBERS = r"\d{1,3}(?:,\d{1,3})*"                           # of one note or of several: "12", "12,13"
# A footnote's number right after a word, a % sign or the punctuation that closes a phrase: "kitchens12", "kitchens.12".
# Never after a dash, a slash, a colon or an apostrophe between digits, as in "2020-25", "10:30" and "412'030", nor after
# a word of one or two letters or in capitals, which the digits are a part of: "CO2", "Q3", "FY25".
MARK = re.compile(r"(?:(?<=[^\W\d_]|%)|(?<=[\w%.,;:!?)\]'\"][.,;!?)\]'\"])(?<!\d['\"])|(?<=[^\W\d]:))" + NUMBERS)
THOUSANDS = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")
# A figure with more of it behind an apostrophe, a space or a line break: "412'030", "412 030", "412," and then "030".
GOES_ON = re.compile(r"\d{1,3}(?:['\x20]\d{3}(?!\d|,\d)|(?:,\d{3})*,[^\S\n]*\n\s*\d{3}(?!\d))")
SPLIT = re.compile(r"-[^\S\n]*\n\s*")
DASH = re.compile(r"-[€$£¥]?\Z")
NOT = re.compile(r"\b(?:not|no(?!\.\s*\d)|nor|never|hardly|cannot|without)\b|n't\b", re.I)
OMISSION = re.compile(r"\.(?:\s?\.){2,}")
YEAR = re.compile(r"(?:1[5-9]|20)\d\d")


class Piece(NamedTuple):
    """A word, a whole figure or a sign of a text, with where it stands."""
    text: str        # as it is compared: lower case, no thousands commas
    raw: str
    after: str       # the character right after it
    sign: str        # before a figure: "-" for a dash, "minus" when the dash can't be that of a range or a name, or ""
    start: int
    end: int
    gap: str         # what comes before it: "line" (a line break), "split" (a word's hyphen and a line break), "cell" (the edge
                     # of a table cell) or ""
    mark: bool       # can be the number of a note
    joins: bool      # a figure that goes on in the next piece: "412'030", "412 030", or "412," and "030" in the next line


@lru_cache(maxsize=32)
def pieces(s):
    """A plain() text cut into its words, whole figures and the signs % € $ £ ¥, without other punctuation."""
    notes = {i for m in NOTE.finditer(s) for i in range(*m.span())}
    out, end = [], 0
    for m in PIECE.finditer(s):
        raw, start, between, before = m[0], m.start(), s[end:m.start()], out[-1].raw if out else ""
        figure = raw[-1].isdigit()
        gap = ("split" if before.isalpha() and raw.isalpha() and SPLIT.fullmatch(between) else
               "line" if "\n" in between or not out else "cell" if re.search(r"[|\t]|  ", between) else "")
        name = not between and before.isalpha() and (len(before) < 3 or before.isupper())
        mark = figure and (start in notes or not name and (note := MARK.match(s, start)) is not None and note.end() == m.end()
                           or gap == "line" and bool(re.fullmatch(r"\d{1,3}", raw)) and s[m.end():m.end() + 1].isupper())
        joins = not mark and bool(GOES_ON.match(s, start))
        text = raw.replace(",", "") if THOUSANDS.fullmatch(raw) else raw.lower()
        dash = figure and DASH.search(s, max(0, start - 3), start)
        sign = "" if not dash else "minus" if dash.start() == 0 or s[dash.start() - 1] in " \t\n(|€$£¥" else "-"
        out.append(Piece(text, raw, s[m.end():m.end() + 1], sign, start, m.end(), gap, mark, joins))
        end = m.end()
    return out


@lru_cache(maxsize=2048)
def letters(s):
    """A text's letters and digits without anything between them, and its letters alone, for a quick look at a page."""
    s = re.sub(r"[\W_]+", "", plain(s)).lower()
    return s, re.sub(r"\d+", "", s)


@lru_cache(maxsize=32)
def _asked(quote):
    """A quote cut up: the pieces of each part around an omission, its different words and figures without points and commas,
    and the letters of each part."""
    quote = plain(quote)
    parts = [p for p in map(pieces, OMISSION.split(quote)) if p]
    bare = {re.sub(r"[.,]", "", p.text) for p in pieces(quote) if p.text[-1].isalnum()}
    return parts, bare, ["".join(p.text for p in part if p.text.isalpha()) for part in parts]


def share(quote, text):
    """How much of the quote's words and figures, by length from 0 to 1, occurs in the letters and digits of the text."""
    bare, there = _asked(quote)[1], letters(text)[0]
    return sum(len(w) for w in bare if w in there) / (sum(map(len, bare)) or 1)


def quoted(quote, text):
    """The text's own words for the quote, or "" when the text doesn't say it. Words, figures and % and currency signs
    must be the same and follow one another as in the text. Allowed for are line breaks and punctuation, a word split or
    glued, the number of a footnote, and figures left out between the cells of a table's row. "..." in the quote is an
    omission: its parts must stand in order, near each other and in one sentence or one row of a table."""
    parts, bare, words = _asked(quote)
    there, only_letters = letters(text)
    # only figures and signs can stand between the quote's words, so a text without these letters in a row can't have it
    if not bare or any(w not in only_letters for w in words) or any(w not in there for w in bare):
        return ""
    text = plain(text)
    t = pieces(text)
    if len(parts) == 1:
        spans = next(([(i, end)] for i in range(len(t)) if (end := _end(parts[0], t, i))), None)
    else:
        spans = _places(parts, _starts(parts, t), t, text, None, set())
    return " ... ".join(in_one_line(text[t[a].start - (_minus(t, a) and text[t[a].start - 1] == "-"):t[b - 1].end]) for a, b in spans or [])


def _minus(t, i):
    """True when the figure at piece i, or right after the currency sign there, has a minus."""
    return any(p.sign == "minus" for p in t[i:i + 1 + (t[i].text in "€$£¥")])


# The edge of a table cell: "|", a tab or a wide gap. The two spaces some writers put after a full stop are none.
EDGE = re.compile(r"[|\t]|(?<=[^\s.!?]) {2,}(?=\S)|(?<=\S) {3,}(?=\S)")
GAP = re.compile(r"(?<=\S) {2,}(?=\S)")
# The sign of a point in a list, at the start of its line: "• ", "- ". \ue000-\uf8ff: the signs of a font of its own, as many PDFs have them.
BULLET = re.compile(r"[•‣⁃∙·*\u2190-\u21ff\u25a0-\u27bf\ue000-\uf8ff]|[-o][\s\u200b]")
# Its number or letter: "2. ", "2.those", "(a) ", "ii. ", "II. ", "B. those". Not "p. 12", nor the "v. Carver" of a case or the "B. Carver" of a name.
POINT = re.compile(r"(?:\d{1,3}(?:\.\d{1,3})*\.|\(?\d{1,3}\))(?=[\s\u200b]|[^\W\d_])|(?:(?!v\.\s[A-Z]|[cnpsv]\.\s*\d)(?:[a-z]|[ivx]{2,4})\.|[IVX]{2,4}\.|"
                   r"[A-Z]\.(?=\s[a-z])|\(?(?:[A-Za-z]|[ivx]{2,4})\))(?=[\s\u200b])")
# What is the sign of a point only when the line of the one before or after it begins alike: "» ", "— ", "ü ", and "B. ", "1.2 ", "[2] ", "Step 2. ". In a line
# alone it can stand in a sentence: a dash, the initial of a name, "1.2 million", the number of a source.
LIST_MARK = re.compile(r"(?:[^\w\s\"'$€£¥%&.,;:!?()\[\]{}|-]+|-(?![\d$€£¥.])|\[[ xX]?\])(?=[\s\u200b]|[^\W\d_])|[b-hj-np-zü](?=[\s\u200b])")
LIST_NUMBER = re.compile(r"((?:[A-Z][a-z]*\.?\s?(?=\d))??[(\[]?)(\d{1,4}(?:\.\d{1,3})*|[A-Za-z]|[ivx]{2,5}|[IVX]{2,5})([.:)\]]+(?=[\s\u200b]|[^\W\d_])|[/-]?(?=[\s\u200b]))")
AMOUNT = re.compile(r"\s*(?:%|(?:percent|per\scent|thousand|million|billion|trillion|bn|[ap]\.?m)\b)")
ROMAN = "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv".split()
# The bullet, number or letter of a paragraph, set off by a gap as a cell is: "•  ", "12   ", "2.9  ", "(a)\t".
LABEL = re.compile(r"[^\S\n]*(?:[^\w\s|]|o|\d{1,3}(?:\.\d{1,3})*|\(?(?:\d{1,3}|[a-z]|[ivx]{1,4})[.)])(?=[^\S\n]*?(?:\t|  ))[^\S\n]+(?=\S)", re.I)
# In a sentence before "(b) free" or "(3) halls": another sign of the row, or the number as a word. ROW: the next sign of it.
IN_THE_SENTENCE = re.compile(r"\S[^\S\n]\((?:\d{1,3}|[a-z]|[ivx]{2,4})\)\s|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|\w+(?:teen|ty))\Z")
ROW = re.compile(r"\S[^\S\n](?=\((?:\d{1,3}|[a-z]|[ivx]{2,4})\)\s)")
SMALL_WORD = re.compile(r"\b(?:an?|and|as|at|by|for|from|in|of|on|or|that|the|to|with)\Z")
# What bears a letter or a number: "Hall B", "Table 12", "section (c)". With a small letter LABELLED can also stand before a name: "the order J. Carver gave".
NAMED = (r"(?:annex|appendix|area|attachment|block|building|category|class|column|exhibit|figure|floor|gate|grade|group|hall|level|line|mark|option|part|phase|plan|rating|"
         r"room|row|scenario|schedule|score|section|site|table|team|tier|type|unit|vitamin|ward|wing|zone)")
LABELLED = (r"(?:Article|Avenue|Band|Bay|Book|Box|Case|Chapter|Circuit|Clause|Cohort|Course|Court|Deck|District|Division|Dock|Door|Entrance|Exit|Factor|Field|Form|Item|Label|Lane|Layer|List|Lot|"
            r"Method|Model|Module|Order|Panel|Period|Pier|Platform|Plot|Point|Pool|Precinct|Problem|Product|Program|Project|Question|Region|Road|Round|Route|Rule|Sample|Sector|Segment|"
            r"Series|Set|Stage|Stand|Station|Step|Stop|Store|Strand|Street|Study|Suite|System|Terminal|Test|Title|Tower|Track|Train|Treatment|Trial|Variant|Version|Volume|Yard)")
# "J. R. Carver", "the W. K. Carver Trust" and "the U. S. Census": full stops that end no sentence. What stands before tells a name from "a grade of C. J. R.
# Carver said", and a letter that is no grade does.
INITIALS = re.compile(rf"((?:\bthe\s+[A-Z]\.\s+|(?:[(\[,;&/]\s?|\b(?:and|as|at|by|for|from|in|like|of|on|or|than|that|to|when|with|(?!(?i:{NAMED}|{LABELLED})s?\s+)[a-z]+(?=\s+[G-Z])|"
                      r"[A-Z][a-z][\w'-]*,?)\s+)(?:[A-Z]\.\s+){2})(?:[A-Z]\.\s+)*|\bU\.\s+S\.\s+|"
                      r"\b(?:Dr|Mrs?|Ms|Prof)\.\s+(?:[A-Z]\.\s+)+)(?=([A-Z][a-z]+))")
# A sentence that ends in a letter: "in Hall B. Carver said", "in District C. Carver said", "a grade of C. Carver said", "in A or B. Carver said", "got a C. Carver
# said". Group 1 is none: "in Annex B and J. Carver Hall".
LETTER = re.compile(rf"\b(?:({NAMED}\s+(?-i:[A-Z])\s+and\s+(?-i:[A-Z]\.\s+))|(?:an?(?=\s+(?-i:[A-F]))|{NAMED}s?(?:\s+of)?|(?-i:{LABELLED}s?)|(?-i:[A-Z])(?:,|,?\s+(?:and|or|to)))\s+(?-i:[A-Z]\.)(?=\s+(?-i:[A-Z])))", re.I)
NUMBERED = re.compile(rf"(?:\b(?:{NAMED}|{LABELLED}|fig|footnote|note|page|para(?:graph)?|sec|sub(?:paragraph|section)|U\.\s?S\.\s?C|C\.\s?F\.\s?R)s?\.?|§)(\s+\d[\w.]*|\s+[A-Z]\b)?\Z", re.I)


def _line_end(text, at):
    end = text.find("\n", at)
    return len(text) if end < 0 else end


def _words(s):
    return len(re.findall(r"[^\W\d_]{2,}", s))


def _fills(text, gap):
    """True when a gap can be there only to make its line as long as the others: "all year for  everyone", "of  Ashby"."""
    before, after = text[max(0, gap.start() - 5):gap.start()], text[gap.end():gap.end() + 1]
    return gap[0] == "  " and bool(after.islower() and re.search(r"[a-z\d,)]\Z", before) or SMALL_WORD.search(before))


def _lines_from(text, line, step):
    """(start, end) of the lines above (step -1) or below (step 1) the one that starts at line, up to an empty one."""
    while True:
        if step < 0:
            line, end = text.rfind("\n", 0, max(0, line - 1)) + 1, line - 1
        else:
            line = _line_end(text, line) + 1
            end = _line_end(text, line)
        if end < 0 or line > len(text) or not text[line:end].strip():
            return
        yield line, end


def _gutter(text, line, place):
    """True when the gap that ends at this place of a line is the one between two columns or cells: in the lines right above and
    below it a gap ends there too, in one of them a wide one or in two of them."""
    seen = []
    for step in (-1, 1):
        for a, b in islice(_lines_from(text, line, step), 2):
            gap = re.search(r" +\Z", text[a:min(a + place, b)])
            if not gap or len(gap[0]) < 2 or b <= a + place or text[a + place] == " ":
                break
            seen.append(len(gap[0]))
    return len(seen) > 1 or any(n > 2 for n in seen)


def _edges(text, start, end):
    """The edges of the cells from start to the end of its line: none in a long line of text whose gaps only fill it. They don't
    when the line above or below has gaps at the same places, as two columns of text have."""
    edges = list(EDGE.finditer(text, start, end))
    if edges and _words(text[start:end]) >= 8 and all(_fills(text, e) for e in edges):
        line = text.rfind("\n", 0, start) + 1
        above, here, below = ({m.end() for m in GAP.finditer(text[a:b])} for a, b in (
            (text.rfind("\n", 0, max(0, line - 1)) + 1, max(0, line - 1)), (line, end), (end + 1, _line_end(text, end + 1))))
        return edges if here <= above or here <= below else [e for e in edges if _gutter(text, line, e.end() - line)]
    return edges


def _two_columns(text, start, end):
    """True when a line with wide gaps is no row of a table but two columns of text: two long cells and none with only a figure.
    A narrow gap that only fills one of them, with no gap at its place in the lines around, doesn't count."""
    line = text.rfind("\n", 0, start) + 1
    edges = list(EDGE.finditer(text, start, end))
    for some in (edges, [e for e in edges if len(e[0]) > 3 or _gutter(text, line, e.end() - line)]):
        cells = [text[a:b] for a, b in zip([start] + [e.end() for e in some], [e.start() for e in some] + [end])]
        if not (re.search(r"[|\t]", text[start:end]) or any(re.search(r"\d", c) and not re.search(r"[^\W\d_]", c) for c in cells)) \
                and sum(_words(c) >= 4 for c in cells) > 1:
            return True
    return False


def _in_a_cell(text, line, place):
    """True when the text at this place of a line, with nothing before it, goes on from a cell of a table in the lines above."""
    for a, b in islice(_lines_from(text, line, -1), 60):            # no cell is longer, and a long text may have no empty line
        before = text[a:min(a + place, b)]
        if before.strip():
            return before.endswith("  ") and text[a + place:a + place + 1].strip() != ""
    return False


def _had_room(text, line, place, first, word):
    """True when the word a line begins with had room at the end of the line before it, which has first letters from its place on:
    so that line isn't cut but ends there. The nearest lines at the same place show how long a line can be."""
    longest = 0
    for a, b in [(line, _line_end(text, line)), *islice(_lines_from(text, line, -1), 3), *islice(_lines_from(text, line, 1), 3)]:
        here = text[a:b].expandtabs()
        if here[:place].strip() == "" and here[place:place + 1].strip():
            cell = EDGE.search(here, place)
            longest = max(longest, (cell.start() if cell else len(here.rstrip())) - place)
    return first + 1 + len(word) <= longest * 0.85


def _sign(words):
    """(the kind of sign these words begin with, [its number as it can be read]) for what may be the sign of a point in a list, or
    None: ("»", []), (("(", "a", ")"), [(3,), (100,)]) for "(c) " as a letter and as 100, (("", "9", ""), [(1, 2)]) for "1.2 "."""
    if m := LIST_MARK.match(words):
        return "[]" if m[0][0] == "[" else m[0], []
    m = LIST_NUMBER.match(words)
    if not m or not m[3] and (m[1] or not m[2][0].isdigit() or re.fullmatch(r"\d{4}", m[2]) or AMOUNT.match(words, m.end())):
        return None
    n = m[2].lower()
    if n[0].isdigit():
        return (m[1], "9", m[3]), [tuple(map(int, n.split(".")))]
    return (m[1], "a" if m[2].islower() else "A", m[3]), [(ord(c),) for c in n if len(n) == 1] + [(i,) for i, x in enumerate(ROMAN, 1) if x == n]


def _follows(one, other):
    return any(a[:-1] == b[:-1] and b[-1] == a[-1] + 1 for a in one for b in other)


def _alike(text, line, sign):
    """True when one of the lines around this one begins with the sign before or after this one: "A. " above "B. ", "» " above "» ". Not when
    both belong to a sentence: "open for" and "12 weeks", then "and for" and "13 weeks"."""
    inside, first, end = _in_the_sentence(text, line, sign), max(0, line - 1500), _line_end(text, line)
    above, below = ([(at + m.start(), m[0].lstrip()) for m in re.finditer(r"[^\n]+", part) if m[0].strip()]
                    for at, part in ((first, text[first:line]), (end, text[end:line + 1500])))
    for lines, step in ((above[::-1], 1), (below, -1)):
        for start, words in lines[:12]:
            other = _sign(words)
            if other and other[0] == sign[0] and (not sign[1] or _follows(*(other[1], sign[1])[::step])) and not (inside and _in_the_sentence(text, start, other)):
                return True
    return False


def _open(s):
    """True when a bracket is open at the end of s."""
    depth = 0
    for c in re.findall(r"[()]", s):
        depth = depth + 1 if c == "(" else max(0, depth - 1)
    return depth > 0


def _in_the_sentence(text, line, sign):
    """True when the number or the initial a line begins with can belong to the sentence in the line before: after a small word
    ("open for" and "12 weeks", "run by" and "A. Carver") or in a bracket that is open ("(see Okafor," and "2031)").
    Not after "and" or "or", which the last point but one of a list can end in, and never for "(2)" and "Step 2"."""
    if not sign[1] or sign[0][0]:
        return False
    before = text[max(0, line - 200):line].rstrip()
    (_, kind, end), cut = sign[0], SMALL_WORD.search(before) and not re.search(r"\b(?:and|or)\Z", before)
    if cut and (kind + end in ("9", "A.")):
        return True
    if not _open(before):
        return False
    if end == ")":
        place = NUMBERED.search(before)
        return bool(cut or place and not place[1] or before[-1:] == "," and YEAR.match(text[line:line + 200].lstrip()))
    return kind + end == "9" and re.sub(r"[^()]", "", text[line:line + 200])[:1] == ")"


def _begins_a_point(text, begin, last, line, words):
    """True when the line with these words begins a point of a list, None when nothing in them says so. False when their number or letter
    belongs to the sentence before them, from begin to last: in a bracket that is open ("(see Table" and "12)"), after what bears it
    ("in section" and "(c)"), in a row ("(a) open and (b) free") or in a name ("by" and "A. Carver")."""
    sign, before = _sign(words), text[begin:last].rstrip()
    if re.match(r"\w{1,4}\)[.,;:]", words) and _open(text[max(0, last - 200):last]):          # "(see Table" and "12), which"
        return False
    if BULLET.match(words) or sign and _alike(text, line, sign):
        return True
    point, place = POINT.match(words), NUMBERED.search(before)
    if not point:
        return None
    if _open(text[max(0, last - 200):last]) or place and point[0][-1] == ")" and (words[0] == "(" or not place[1]):      # not "Phase 2" and "1. "
        return False
    if words[0] == "(":
        return not (IN_THE_SENTENCE.search(before) or any(_follows(sign[1], _sign(text[m.end():m.end() + 9])[1]) for m in ROW.finditer(text, line, line + 300)))
    return not (words[0].isupper() and words[1] == "." and (before[-1:] in (",", "&", ".") or SMALL_WORD.search(before)))


def _last_line(text, start, cell, stop):
    """Where the lines end that go on with the words from start to the end of its line: the whole line, or what stands in it after
    a label or in its last cell. A row of a table and a point of a list begin something new. So does a line whose first word had
    room in the line before: in a list, in a table, after an empty line or with a capital. And after a label or in a cell a line
    at another place or with a capital, unless the line before breaks off ("the town of") or is a long one."""
    line, end, begin = text.rfind("\n", 0, start) + 1, _line_end(text, start), start
    blank = len(text[line:end]) - len(text[line:end].lstrip())
    under = line == start and blank > 0 and _in_a_cell(text, line, blank)         # the cell begins in a line above
    place = len(text[line:max(start, line + blank)].expandtabs()) if under or line < start else 0
    before, last = text[start:end].strip(), end
    table = any(_edges(text, a, b) for step in (-1, 1) for a, b in islice(_lines_from(text, line, step), 3))
    far = (place or blank) + 8
    while end < min(stop, len(text)):
        empty, line, end = not text[line:end].strip(), end + 1, _line_end(text, end + 1)
        words = text[line:end].lstrip()
        if not words:
            continue
        small, at = words[0].islower(), len(text[line:end - len(words)].expandtabs())
        label, edges = LABEL.match(text, line, end), _edges(text, end - len(words) if small else line, end)
        point = _begins_a_point(text, begin, last, line, words)
        goes_on = point is False or before[-1:] in (",", "&", "-", ".") or SMALL_WORD.search(before)
        room = not goes_on and (empty or cell or label or under or table or not small) and _had_room(text, line, at, len(before), words.split()[0])
        if point or room or empty and not small:
            return last
        if edges and small and at >= place - 1 and not (cell or label) and _words(text[line:edges[0].start()]) >= 4 \
                and (not _words(text[edges[0].end():end]) or not any(text[a:b][:edges[0].end() - line].endswith("  ") for a, b in islice(_lines_from(text, line, -1), 9))):
            return edges[0].start()                             # the end of a column of text, with other text that begins beside it
        below, goes_on = at >= place - 1, small or goes_on
        if edges or label or at > far or place and not (below if under else below and small if cell else goes_on or below and _words(before) >= 8):
            return last
        place, before, last = min(place, at), words.rstrip(), end
    return stop


def _statement_end(text, here, stop):
    """Where the sentence or the table row that goes on at here ends, or stop when that comes first. Words left out beyond it
    would join two statements: "Ashby served ... 412 meals" for "Ashby served 300 meals; Marlowe served 412 meals"."""
    from .extract import _STARTERS, _spans                      # not above: extract itself needs this file
    line, end = text.rfind("\n", 0, here) + 1, _line_end(text, here)
    label = LABEL.match(text, line, end)
    start = label.end() if label and label.end() <= here else line
    edges = _edges(text, start, end)
    edge = next((e for e in edges if e.start() >= here), None)
    if edge:
        around = [next(_lines_from(text, line, step), (start, end)) for step in (-1, 1)] if _gutter(text, line, edge.end() - line) else []
        ends = [stop, edge.start() if any(_two_columns(text, a, b) for a, b in [(start, end), *around]) else end]
    else:
        ends = [stop, _last_line(text, edges[-1].end() if edges else start, bool(edges), stop)]
    clause = re.compile(r";(?=\s)").search(text, here, edge.start() if edge else stop)        # a cell can say "small; old"
    begin = max(0, here - 200)
    near = re.sub(r'["\n]', " ", re.sub(r'"([.,!?])', r"\1 ", text[begin:stop + 30]))
    letters = []
    if re.search(r"\b[A-Z]\.\s", near):                         # a quick look first: most sentences have no single letter
        letters = [m.end() for m in LETTER.finditer(near) if not m[1]]
        near = INITIALS.sub(lambda m: m[0] if m[2].lower() in _STARTERS else m[0].replace(".", " "), near)
    ends += ([clause.start()] if clause else []) + [begin + b for b in letters + [b for _, b in _spans(near)[:-1]] if begin + b >= here]
    return min(ends)


REACH = 400             # characters between two parts of a quote, at most


def _starts(parts, t):
    """For each part of a quote [(first piece, end)] where the text has it with the next part near behind it. Looked up from the last part
    back, so that a part that stands in every row of a long table is followed up only where the rest can be."""
    found = []
    for part in reversed(parts):
        word, here = part[0].text, []
        for i, p in enumerate(t):
            if (p.text.startswith(word) or word.startswith(p.text)) and (end := _end(part, t, i)):
                n = bisect_left(found[-1], (end,)) if found else 0
                if not found or n < len(found[-1]) and t[found[-1][n][0]].start <= t[end - 1].end + REACH:
                    here.append((i, end))
        found.append(here)
    return found[::-1]


def _places(parts, starts, t, text, last, failed):
    """[(first piece, end)] of each part in the text, or None. A part stands within REACH characters of the one before, in
    the same sentence or table row, on the same line unless both have at least four words or figures, and no "not" or "never"
    is left out between them.
    failed: the ends of a part after which the rest wasn't found, so that none is tried twice."""
    state = len(parts), last and last[1:]
    if not parts or state in failed:
        return None if parts else []
    first, stop, known = 0, len(text), not last
    if last:
        first, here = last[1], t[last[1] - 1].end
        line = text.find("\n", here)
        stop = here + REACH if line < 0 or last[2] and _long(parts[0]) else min(line, here + REACH)
    for n in range(bisect_left(starts[0], (first,)), len(starts[0])):
        i, end = starts[0][n]
        if t[i].start > stop:
            break
        if not known:                                   # looked up only now: it takes longer than finding the words
            stop, known = _statement_end(text, here, stop), True
            left_out = NOT.search(text, here, stop)
            stop = left_out.start() if left_out else stop
            if OMISSION.search(text, here, t[first].start):     # the text itself has the "..." here
                stop = max(stop, t[first].start)
            if t[i].start > stop:
                break
        rest = _places(parts[1:], starts[1:], t, text, (i, end, _long(parts[0])), failed)
        if rest is not None:
            return [(i, end), *rest]
    failed.add(state)
    return None


def _long(part):
    """True for a part of at least four words or figures, one of them a word."""
    return sum(p.text[-1].isalnum() for p in part) >= 4 and any(p.text.isalpha() for p in part)


def _end(q, t, i):
    """Where the quote ends in the text's pieces when it starts at piece i, or None."""
    if i and (_cut(t, i) or _glued(t, i) and t[i].text[-1].isdigit()):       # "5" is not what "A5" says; "c" is a part of "5c"
        return None
    if _minus(q, 0) and not _minus(t, i):                     # "-12%" is not what "10-12%" says
        return None
    todo, seen = [(0, i)], set()
    while todo:
        state = k, j = todo.pop()
        if k == len(q):
            shown = j < len(t) and t[j].gap == "split" and q[-1].after == "-"       # the quote ends in the hyphen: "un-"
            if j < len(t) and not shown and (_cut(t, j) or _glued(t, j) and not t[j].mark):
                continue
            return j
        if j == len(t) or state in seen:
            continue
        seen.add(state)
        if k:
            if t[j].mark:
                todo.append((k, j + 1))
            if t[j].gap == "cell":
                n = j
                while n < len(t) and not t[n].text.isalpha() and t[n].gap != "line":
                    n += 1
                    if n < len(t) and t[n].gap == "cell":
                        todo.append((k, n))
        step = _same(q, k, t, j)
        if step:
            todo.append(step)
    return None


def _glued(t, j):
    """True when piece j and the one before it are one run of letters and digits, such as "10k"."""
    return t[j].start == t[j - 1].end and t[j].text[0].isalnum() and t[j - 1].text[-1].isalnum()


def _cut(t, j):
    """True when piece j goes on with the figure or the word before it: "412 030", "un-" and "lawful" in the next line."""
    return t[j - 1].joins or t[j].gap == "split"


def _run(t, j):
    """The pieces of the word or figure that starts at piece j."""
    end = j + 1
    while t[end - 1].joins:
        end += 1
    return [p.text for p in t[j:end]]


def _same(q, k, t, j):
    """(k, j) after the next word or figure, when it is the same in the quote and the text, or None."""
    a, b = q[k].text, t[j].text
    if {q[k].sign, t[j].sign} == {"", "minus"}:
        return None
    if q[k].joins or t[j].joins:
        one, other = _run(q, k), _run(t, j)
        if "".join(one) == "".join(other):
            return k + len(one), j + len(other)
        n = max(len(one), len(other))                  # or the same figures one by one: "30 412" for the cells 30 and 412
        one, other = ([(p.text, i and p.sign == "minus") for i, p in enumerate(x)] for x in (q[k:k + n], t[j:j + n]))
        return (k + n, j + n) if one == other else None
    if a.isalpha() and b.isalpha():
        k, j = k + 1, j + 1
        while a != b:                                  # a word split or glued on one side: compare the letters joined
            if len(a) < len(b) and b.startswith(a) and k < len(q) and q[k].text.isalpha():
                a, k = a + q[k].text, k + 1
            elif len(b) < len(a) and a.startswith(b) and j < len(t) and t[j].text.isalpha():
                b, j = b + t[j].text, j + 1
            else:
                return None
        return k, j
    if a == b:
        return k + 1, j + 1
    return (k + 1, j + 1) if _with_note(q[k], t, j) else None


def _with_note(figure, t, j):
    """True when piece j of the text is this figure of the quote with the number of a note glued to it: "2024.56" for the
    year 2024, "9,310.17 However" for a quote that says "9,310.", and "30,12 which" for "30, which"."""
    there, end = t[j].raw, figure.after
    if YEAR.fullmatch(figure.raw) and re.fullmatch(figure.raw + r"[.,]" + NUMBERS, there):
        return not j or t[j - 1].text not in "€$£¥"
    if end not in (".", ",") or t[j].after.strip() or not re.fullmatch(re.escape(figure.raw + end) + NUMBERS, there):
        return False
    return not THOUSANDS.fullmatch(there) if end == "," else j + 1 == len(t) or t[j + 1].raw[0].isupper()


def find(needle, hay, min_score=0.85):
    """(start, end, score) of the needle's words in the haystack's words, or None. Exact first, then the best
    near match anchored on the needle's rarest words. Quotes with '...' are matched part by part."""
    parts = [p for p in re.split(r"\s*(?:\.\.\.|…)\s*", needle) if p.strip()]
    if len(parts) > 1:
        res = [find(p, hay, min_score) for p in parts]
        if all(res):
            return res[0][0], res[-1][1], min(r[2] for r in res)
        return None
    n, h = tokens(needle), tokens(hay)
    if not n or not h:
        return None
    pos = {}
    for i, t in enumerate(h):
        pos.setdefault(t, []).append(i)
    k = len(n)
    for i in pos.get(n[0], []):
        if h[i:i + k] == n:
            return i, i + k, 1.0
    anchors = sorted({(len(pos.get(t, [])), j, t) for j, t in enumerate(n) if pos.get(t)})[:3]
    best, seen = None, set()
    for _, j, t in anchors:
        for p in pos[t][:400]:
            start = max(0, p - j - 2)
            if start in seen:
                continue
            seen.add(start)
            window = h[start:start + int(k * 1.4) + 4]
            sm = difflib.SequenceMatcher(None, window, n, autojunk=False)
            blocks = [b for b in sm.get_matching_blocks() if b.size]
            score = sum(b.size for b in blocks) / k
            if blocks and score >= min_score and (best is None or score > best[2]):
                best = (start + blocks[0].a, start + blocks[-1].a + blocks[-1].size, score)
    return best
