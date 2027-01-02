"""Find numbers in text and compare them the way a careful reader would: exact value, unit and the rounding the
writer used. No AI: every comparison here can be repeated by hand."""
import re
from dataclasses import dataclass

SCALES = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9,
          "trillion": 1e12, "tn": 1e12}
_SOME = r"(?:\b(?:about|approximately|approx\.|around|roughly|nearly|almost|close to|circa|some|estimated|just|an average of)|~)"
_ABOUT = re.compile(_SOME + r"\s*$", re.I)
_NEARLY = re.compile(r"\b(?:nearly|almost)\s*$", re.I)
# A bound: "more than 300" says nothing against 450, and 290 doesn't fit it. 1: this figure or more, -1: this or less;
# "more than" leaves out the figure itself, "at least" doesn't.
_BOUNDS = [(way, without, re.compile(rf"(?P<no>\b(?:not?|never|without|fail(?:s|ed)? to)\s+(?:[a-z]+\s+)?|n['\u2019]t\s+)?\b(?:{words})(?:\s*{_SOME})?\s*$", re.I))
           for way, without, words in (
    (1, False, "no(?:t)? (?:fewer|less|lower) than|as (?:few|little|low) as|at least|upwards? of|minimum of"),
    (-1, False, "no(?:t)? (?:more|greater|higher) than|as (?:many|much|high) as|up to|at most|maximum of"),
    (1, True, "(?:more|greater|higher|larger|older) than|over|above|in excess of|exceed(?:s|ed|ing)?|topp(?:ed|ing)|tops|(?:sur)?pass(?:es|ed|ing)"),
    (-1, True, "(?:less|fewer|lower|smaller|younger) than|under|below"))]
_BOUND_AFTER = ((1, re.compile(r"\+(?!\s?\d)|-plus\b|\s+(?:or|and)\s+(?:more|over|above|up|higher|greater|older|larger)\b", re.I)),
                (-1, re.compile(r"\s+(?:or|and)\s+(?:fewer|less|under|below|lower|smaller|younger)\b", re.I)))

_NUM = re.compile(
    r"(?P<cur>[$€£¥])?\s?"
    r"(?P<num>(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.,])\d+(?:\.\d+)?)"
    r"(?:(?P<pts>\s?(?:percentage|basis|%)[\s\-]?points?\b|\s?ppts?\b|\s?pp\b)|(?P<pct>\s?%|\s?percent\b|\s?per\s?cent\b))?"
    r"(?:(?:\s?(?P<scale>thousand|million|billion|trillion|bn|mn|tn|[kKmMbB])|-(?P<word>thousand|million|billion|trillion))\b)?",
    re.I)


# "2023-24", "2022/3", "FY23-24": the second half of a span of years, or of a date, is no figure
_YEAR_BEFORE = re.compile(r"(?:(?<!\d)(?:19|20)\d\d(?:-\d\d)?|\bFY\s?\d\d|['\u2019]\d\d)[-\u2010-\u2015/]\s?$")


# The number of a footnote is no figure: "(Marlowe)14", "“early”15", "in 2024.56 The next". After a letter, a full stop
# or a comma ("early.12", "towns,13") _NUM leaves it out by itself.
_CLOSED = re.compile(r"(?:[)\]”’]|[\w.,!?%)][\"'])$")
_ADDRESS = re.compile(r"(?:https?://|www\.)\S+", re.I)         # digits in a web address state nothing
_YEAR_MARK = re.compile(r"(?:19|20)\d\d\.\d{1,3}(?=\s+[A-Z“\"(])")


@dataclass
class Num:
    value: float          # in base units (3.2 million -> 3200000)
    raw: str
    start: int
    end: int
    decimals: int         # digits after the point as written
    step: float           # the rounding step the writer used, in base units
    percent: bool
    currency: str
    hedged: bool
    points: bool = False  # percentage points: a difference between two percentages, never a percent change
    bound: int = 0        # 1: "at least", "more than"; -1: "at most", "fewer than"
    without: bool = False # "more than 300" is not 300
    nearly: bool = False  # "nearly 300" is not 310
    minus: bool = False   # "-3.2%"
    unit: float = 0       # one unit of the last digit that isn't a zero: 100 for 48,300
    also: float = 0       # "7.5m" may be 7.5 metres or 7.5 million: the second reading
    span: tuple = ()      # "200 to 300": both ends

    def same_as(self, other_value, other_percent=None):
        """True if other_value, rounded the way this number was written, gives this number."""
        if other_percent is not None and other_percent != self.percent:
            return False
        return self._fits(self.value, self.step, other_value) or bool(self.also) and self._fits(
            self.also, self.step * self.also / self.value, other_value)

    def room(self, value=None, step=None):
        """How far the source's figure may be off: what the writer's rounding allows, and for "about 50,000" half a unit
        of the last digit that counts, at most 5%."""
        value, step = self.value if value is None else value, self.step if step is None else step
        scale = value / self.value if self.value else 1
        return max(step / 2, min(abs(value) * 0.05, self.unit / 2 * scale) if self.hedged else 0) + 1e-9 * max(1.0, abs(value))

    def _fits(self, value, step, other):
        exact, room = 1e-9 * max(1.0, abs(value)), self.room(value, step)
        if self.without and abs(other - value) <= exact:
            return False
        return value - (exact if self.bound > 0 else room) <= other <= value + (exact if self.bound < 0 or self.nearly else room)

    def allows(self, other):
        """True if the source's figure doesn't speak against this one: it keeps the bound or lies in the range."""
        return (self.bound > 0 and other.value >= self.value or self.bound < 0 and other.value <= self.value
                or bool(self.span) and self.span[0] <= other.value <= self.span[1])


def _step(digits, decimals, scale):
    if decimals:
        return 10 ** -decimals * scale
    stripped = digits.rstrip("0")
    zeros = len(digits) - len(stripped) if stripped else 0
    # 250,000 -> rounded to the thousand; 3,740 -> to the ten; 1,000 or 2020 -> taken as exact-ish
    zeros = min(zeros, max(0, len(digits) - 2))
    return 10 ** zeros * scale


_MINUS = re.compile(r"(?:^|[\s(=|:])[-\u2010-\u2012\u2212]$")


def _bound(before, after):
    """(1, -1 or 0, whether the figure itself is left out) from the words around a figure."""
    for way, words in _BOUND_AFTER:
        if words.match(after):
            return way, False
    for way, without, words in _BOUNDS:
        m = words.search(before)
        if m:
            return (-way, not without) if m.group("no") else (way, without)
    return 0, False


def find_numbers(text):
    """Every number in text, with what the writer meant by it. Years (1900-2099 without a unit) and
    list or footnote markers are kept but marked as plain integers; callers decide what to skip."""
    out = []
    addresses = [m.span() for m in _ADDRESS.finditer(text)]
    for m in _NUM.finditer(text):
        while addresses and addresses[0][1] <= m.start("num"):
            addresses.pop(0)
        if addresses and addresses[0][0] <= m.start("num"):
            continue
        digits_full = m.group("num")
        plain = not (m.group("cur") or m.group("pct") or m.group("pts") or m.group("scale"))
        if plain and len(digits_full) <= 3 and digits_full.isdigit() and _CLOSED.search(text[max(0, m.start("num") - 2):m.start("num")]):
            continue
        if plain and _YEAR_MARK.match(text, m.start("num")):
            digits_full = digits_full[:4]
        digits = digits_full.replace(",", "")
        try:
            v = float(digits)
        except ValueError:
            continue
        if len(digits_full) <= 2 and plain and \
                _YEAR_BEFORE.search(text[max(0, m.start("num") - 9):m.start("num")]):
            continue
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        scale_word = (m.group("scale") or m.group("word") or "").lower()
        # single letters only count as a scale right after a currency figure ("$1.2B"), never "5 m" of distance
        also = 0
        if scale_word in ("k", "m", "b") and not m.group("cur"):
            # "7.5m visitors", "5k meals"; "phase 2b" and the company 3M are names
            if text[m.end() - 2].isdigit() and not (v < 10 and not decimals and (scale_word == "b" or m.group(0).strip() in ("3M", "4K"))):
                also = v * SCALES[scale_word]
            scale_word = ""
        scale = SCALES.get(scale_word, 1.0)
        before = text[max(0, m.start() - 40):m.start()]
        end = m.end() if (m.group("pct") or m.group("pts") or scale_word or m.group("cur")) else m.start("num") + len(digits_full)
        bound, without = _bound(before, text[end:end + 16])
        step = _step(digits.split(".")[0], decimals, scale)
        counted = digits.replace(".", "").rstrip("0")
        out.append(Num(value=v * scale, raw=text[m.start():end].strip(), start=m.start(), end=end, decimals=decimals, step=step,
                       percent=bool(m.group("pct")), currency=m.group("cur") or "",
                       hedged=bool(bound or _ABOUT.search(before)), points=bool(m.group("pts")), bound=bound, without=without,
                       nearly=bool(_NEARLY.search(before)), minus=bool(_MINUS.search(text[:m.start("cur") if m.group("cur") else m.start("num")][-3:])), also=also,
                       unit=10.0 ** (len(digits.replace(".", "")) - len(counted) - decimals) * scale if counted else step))
    for a, b in zip(out, out[1:]):
        if a.value < b.value and not is_year(a) and re.fullmatch(r"\s?(?:[-\u2010-\u2015]|to|and)\s?", text[a.end:b.start]) and (
                text[a.end:b.start].strip() != "and" or re.search(r"\bbetween\s*$", text[:a.start], re.I)):
            a.span = b.span = (a.value, b.value)
    return out


def is_year(n):
    return not n.percent and not n.points and not n.currency and n.decimals == 0 and 1900 <= n.value <= 2099 and "," not in n.raw


def meaningful(nums):
    """Numbers worth checking: not years, not single digits used as list or footnote markers."""
    return [n for n in nums if not is_year(n) and not (
        n.value < 10 and n.decimals == 0 and not n.percent and not n.points and not n.currency and not n.also)]


def pct_change(a, b):
    return (b - a) / a * 100 if a else None


def fmt(v):
    if abs(v - round(v)) < 1e-9:
        return f"{round(v):,}"
    return f"{v:,.2f}".rstrip("0").rstrip(".")
