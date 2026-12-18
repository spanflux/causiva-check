"""Find numbers in text and compare them the way a careful reader would: exact value, unit and the rounding the
writer used. No AI: every comparison here can be repeated by hand."""
import re
from dataclasses import dataclass

SCALES = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9,
          "trillion": 1e12, "tn": 1e12}
HEDGES = ("about", "approximately", "around", "roughly", "nearly", "almost", "close to", "over", "more than",
          "less than", "under", "some", "just over", "just under", "~")

_NUM = re.compile(
    r"(?P<cur>[$€£¥])?\s?"
    r"(?P<num>(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.,])\d+(?:\.\d+)?)"
    r"(?P<pct>\s?%|\s?percent\b|\s?per\s?cent\b)?"
    r"(?:\s?(?P<scale>thousand|million|billion|trillion|bn|mn|tn|[kKmMbB])\b)?",
    re.I)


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

    def same_as(self, other_value, other_percent=None):
        """True if other_value, rounded the way this number was written, gives this number."""
        if other_percent is not None and other_percent != self.percent:
            return False
        tol = self.step / 2 + 1e-9 * max(1.0, abs(self.value))
        if self.hedged:
            tol = max(tol, abs(self.value) * 0.05)
        return abs(other_value - self.value) <= tol


def _step(digits, decimals, scale):
    if decimals:
        return 10 ** -decimals * scale
    stripped = digits.rstrip("0")
    zeros = len(digits) - len(stripped) if stripped else 0
    # 250,000 -> rounded to the thousand; 2,960 -> to the ten; 1,000 or 2020 -> taken as exact-ish
    zeros = min(zeros, max(0, len(digits) - 2))
    return 10 ** zeros * scale


def find_numbers(text):
    """Every number in text, with what the writer meant by it. Years (1900-2099 without a unit) and
    list or footnote markers are kept but marked as plain integers; callers decide what to skip."""
    out = []
    for m in _NUM.finditer(text):
        digits_full = m.group("num")
        digits = digits_full.replace(",", "")
        try:
            v = float(digits)
        except ValueError:
            continue
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        scale_word = (m.group("scale") or "").lower()
        # single letters only count as a scale right after a currency figure ("$1.2B"), never "5 m" of distance
        if scale_word in ("k", "m", "b") and not m.group("cur"):
            scale_word = ""
        scale = SCALES.get(scale_word, 1.0)
        before = text[max(0, m.start() - 14):m.start()].lower()
        hedged = any(before.rstrip().endswith(h) for h in HEDGES)
        end = m.end() if (m.group("pct") or scale_word or m.group("cur")) else m.start("num") + len(digits_full)
        out.append(Num(value=v * scale, raw=text[m.start():end].strip(), start=m.start(), end=end,
                       decimals=decimals, step=_step(digits.split(".")[0], decimals, scale),
                       percent=bool(m.group("pct")), currency=m.group("cur") or "", hedged=hedged))
    return out


def is_year(n):
    return not n.percent and not n.currency and n.decimals == 0 and 1900 <= n.value <= 2099 and "," not in n.raw


def meaningful(nums):
    """Numbers worth checking: not years, not single digits used as list or footnote markers."""
    return [n for n in nums if not is_year(n) and not (n.value < 10 and n.decimals == 0 and not n.percent and not n.currency)]


def key_numbers(text):
    """The figures a claim states, without rate bases ("per 1,000") or years."""
    return [n for n in meaningful(find_numbers(text))
            if not re.search(r"\bper\s*$", text[max(0, n.start - 6):n.start], re.I)]


def pct_change(a, b):
    return (b - a) / a * 100 if a else None


def fmt(v):
    if abs(v - round(v)) < 1e-9:
        return f"{round(v):,}"
    return f"{v:,.2f}".rstrip("0").rstrip(".")
