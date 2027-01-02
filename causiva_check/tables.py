"""Tables and diagrams of the report that disagree with themselves or with each other.

A report's claims are in its words, and its tables are what they are checked against. But a table can be wrong too. This
looks for the arithmetic that a table itself shows: a column that is the sum of others, a total under its parts, a share,
a change, a column that another table splits up. Such a relation counts only when most rows (or columns) follow it; the
one that doesn't is the odd figure. Nothing is assumed from the names of rows and columns alone."""
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median

from .numbers import fmt

MAX_ODD = 40                # a report with more than this gets the first ones: the tables are probably misread
_CELL = re.compile(r"\S+(?: \S+)*")
_FIGURE = re.compile(r"(\()?([-–−]?)\s?(\$?)\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\))?\s?(%)?(?: ?[a-z]{2,12})?\s?[*†‡§]*", re.I)
_EMPTY = re.compile(r"[-–—]+|n/?a", re.I)
_TOTAL = re.compile(r"\btotals?\b", re.I)
_STEP = re.compile(r"\W*(?:times|plus|minus|less|equals?)\b", re.I)      # a step of a calculation, not a part of a total
# "Unduplicated count", "people may use more than one service": such a total is lower than the sum of its parts
_ONCE = re.compile(r"\bunduplicated\b|\bunique (?:visitors|people|persons|users|clients|households|individuals)\b|\bcounted (?:only )?once\b|\boverlap|\bmultiple (?:responses|answers)\b|\ball that appl(?:y|ied)\b|"
                   r"\bmore than one (?:service|program|programme|category|group|site|type|answer|response|option|race)\b", re.I)
_PEOPLE = re.compile(r"\b(?:people|persons?|individuals?|visitors?|users?|clients?|guests?|patients?|participants?|members?|students?|families|unique|distinct)\b", re.I)
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_PERIOD = re.compile(rf"\b(?:(?:{_MONTHS})(?=,? (?:19|20)\d\d)|q[1-4]|(?:first|second|third|fourth) quarter)\b", re.I)
_NOT_ADDED = re.compile(r"\b(?:median|mean|average|avg|rate|ratio|size|index|per|percent|share|min|max|minimum|maximum)\b", re.I)


@dataclass
class Fig:
    start: int
    end: int
    value: float
    percent: bool
    step: float             # one unit of the last digit written
    raw: str
    empty: bool = False


@dataclass
class Row:
    page: int
    line: int
    label: str
    figs: list              # in the order of the line
    text: str
    at: dict = field(default_factory=dict)     # column -> Fig


@dataclass
class Table:
    page: int
    rows: list
    percent: list           # column -> holds percentages
    grain: list             # column -> the figures are written in steps of this (1, 5, 10, 100 ...)
    worked_out: set = field(default_factory=set)        # columns that are a change or a share of other columns
    head: str = ""          # the lines above it: its title and the names of its columns


@dataclass
class Odd:
    """A figure that breaks the arithmetic around it. where: [(page, line of text, what it is)], the row itself first. It is
    a question, never a result: a note, a heading or the row's own name can explain it, so the AI step or a reader decides.
    sure: the other rows or columns show the relation, so it comes first when a report has many."""
    page: int
    text: str
    finding: str
    calculation: str
    where: list
    sure: bool = True
    less: bool = False      # the stated total is lower than the sum of its parts


# ---------- reading the tables ----------

def _figure(start, end, cell):
    if _EMPTY.fullmatch(cell):
        return Fig(start, end, 0.0, False, 1, cell, True)
    m = _FIGURE.fullmatch(cell)
    if not m:
        return None
    opened, minus, _, whole, decimals, closed, percent = m.groups()
    value = float(whole.replace(",", "") + (decimals or ""))
    if minus or opened and closed:
        value = -value
    return Fig(start, end, value, bool(percent), 10.0 ** -(len(decimals) - 1 if decimals else 0), cell)


def _is_year(f):
    return not f.empty and re.fullmatch(r"(?:19|20)\d\d", f.raw) is not None


def _lines(text):
    """[(line number, label, figures, text up to the last figure, whole line)] of a page."""
    out = []
    for n, line in enumerate(text.split("[image text (OCR)]")[0].splitlines(), 1):
        label, figs, end = [], [], 0
        for m in _CELL.finditer(line.replace("|", "  ")):
            f = _figure(m.start(), m.end(), m.group())
            if f:
                figs.append(f)
                end = m.end()
            elif not figs:
                label.append(m.group())
        if all(f.empty or _is_year(f) for f in figs):
            figs = []                                     # a header: "2015  2020  2025"
        out.append((n, " ".join(label), figs, " ".join(line[:end].split()), line))
    return out


def _grain(values):
    values = [v for v in values if v]
    if len(set(values)) >= 4:
        for g in (1000, 500, 100, 50, 10, 5):
            if all(abs(v / g - round(v / g)) < 1e-9 for v in values):
                return g
    return 0


def _table(page, rows):
    """The rows with their figures put in columns, or None when they don't line up."""
    counts = Counter(len(r.figs) for r in rows if len(r.figs) > 1)
    if not counts:
        return None
    k = max(counts, key=lambda c: (counts[c], c))
    if counts[k] < 3:
        return None
    middle = [median((r.figs[j].start + r.figs[j].end) / 2 for r in rows if len(r.figs) == k) for j in range(k)]
    if any(b - a < 3 for a, b in zip(middle, middle[1:])):
        return None
    lined_up = []
    for r in rows:
        first = r.figs[0]
        if not r.label and re.search("[a-z]", first.raw, re.I) and (first.start + first.end) / 2 < middle[0] - 0.6 * (middle[1] - middle[0]):
            r.label, r.figs = first.raw, r.figs[1:]        # "2 units" is the name of this row, not its first figure
        for f in r.figs:
            at = (f.start + f.end) / 2
            j = min(range(k), key=lambda j: abs(middle[j] - at))
            room = min([abs(middle[j] - middle[i]) for i in (j - 1, j + 1) if 0 <= i < k])
            if abs(middle[j] - at) > 0.6 * room or j in r.at:
                r.at = {}
                break
            r.at[j] = f
        if not r.at:
            continue
        last = lined_up[-1] if lined_up else None
        # a row written over two lines: the second has no label and fills the cells the first left open
        if last and not r.label and r.line - last.line <= 2 and not set(last.at) & set(r.at):
            last.at.update(r.at)
        else:
            lined_up.append(r)
    if not lined_up:
        return None
    share = [sum(r.at[j].percent for r in lined_up if j in r.at) for j in range(k)]
    size = [sum(j in r.at and not r.at[j].empty for r in lined_up) for j in range(k)]
    return Table(page, lined_up, [2 * a > b for a, b in zip(share, size)],
                 [_grain([r.at[j].value for r in lined_up if j in r.at]) for j in range(k)])


def _tables(page, lines):
    out, rows, names, gap = [], [], set(), 0

    def close():
        t = _table(page, rows) if len(rows) >= 3 else None
        if t:
            out.append(t)
        rows.clear()
        names.clear()
    for n, label, figs, text, line in lines:
        if not figs:
            gap += bool(line.strip())
            if gap > 10 or len(re.findall(r"[A-Za-z]{2,}", max(_CELL.findall(line) or [""], key=len))) >= 10:
                close()                                   # running text ends a table
            continue
        name = _name(label)
        if name and name in names:
            close()                                       # the same names again: the next table, or its next part
        if name:
            names.add(name)
        rows.append(Row(page, n, label, figs, text))
        gap = 0
    close()
    end = 0
    for t in out:
        first = t.rows[0].line
        t.head = "\n".join(line for *_, line in lines[max(end, first - 9):first - 1])
        end = t.rows[-1].line
    return out


def _name(label):
    return " ".join(re.findall(r"[a-z0-9$%]+", label.lower()))


# ---------- the arithmetic ----------

def _sum_range(cells):
    """(sum, how far rounding can move it)."""
    return sum(f.value for f, _ in cells), sum(0 if f.empty else max(f.step, g) / 2 for f, g in cells)


def _plus(figs):
    return " + ".join(fmt(f.value) if f.value >= 0 else f"({fmt(f.value)})" for f in figs)


def _formulas(t):
    """(target column, kind, columns it is worked out from) worth trying on each row of the table."""
    plain = [j for j, p in enumerate(t.percent) if not p]
    for i, j in enumerate(plain):
        for m in range(2, len(plain)):
            if i - m >= 0:
                yield j, "sum", plain[i - m:i]
            if i + m < len(plain):
                yield j, "sum", plain[i + 1:i + 1 + m]
        for a in plain[:i]:                              # a change stands after the figures it comes from
            for b in plain[:i]:
                if a != b:
                    yield j, "difference", [a, b]
    for j in (j for j, p in enumerate(t.percent) if p):
        before = [a for a in plain if a < j]
        for a in before:
            for b in before:
                if a != b:
                    yield j, "change", [a, b]
        for b in plain:
            if before and b != before[-1]:
                yield j, "share", [before[-1], b]        # a share stands after the figure it belongs to


def _expect(kind, cells):
    """(value, how far rounding can move it) for one row, or None when it says nothing."""
    if kind == "sum":
        return _sum_range(cells) if sum(1 for f, _ in cells if f.value) > 1 else None
    (a, ga), (b, gb) = cells
    if a.empty or b.empty or not a.value or not b.value or a.value == b.value:
        return None
    pa, pb = max(a.step, ga) / 2, max(b.step, gb) / 2
    if kind == "difference":
        return a.value - b.value, pa + pb
    if b.value <= 0 or a.value < 0 or b.value <= pb:
        return None
    less = 1 if kind == "change" else 0
    if kind == "share" and a.value > b.value:
        return None
    value = (a.value / b.value - less) * 100
    ends = [((a.value + x * pa) / (b.value + y * pb) - less) * 100 for x in (1, -1) for y in (1, -1)]
    return value, max(abs(e - value) for e in ends)


def _way(kind, figs, value):
    """The calculation, written out."""
    if kind == "sum":
        return f"{_plus(figs)} = {fmt(value)}"
    a, b = (fmt(f.value) for f in figs)
    if kind == "difference":
        return f"{a} - {b} = {fmt(value)}"
    return f"{f'({a} - {b})' if kind == 'change' else a} / {b} = {value:.1f}%"


def _fits(f, grain, value, play, left_open=False):
    """True when the figure is what it should be, False when it isn't, None when this row says nothing: small figures agree
    with each other by chance, a difference of next to nothing is not worth a finding, and a part may be left open."""
    off, room = abs(f.value - value), play + max(f.step, grain) / 2 + 1e-6
    if abs(value) < (1 if f.percent else 10):
        return None
    if off <= room:
        return True if off <= f.step / 2 + 1e-6 or room <= 0.02 * abs(value) else None     # right to the last digit, or a tight fit
    return False if off > 0.003 * abs(value) and not left_open else None


def _an_average(f, figs):
    """A figure between the smallest and the largest of the others is their average or median, not their sum."""
    values = [x.value for x in figs if not x.empty]
    return len(values) > 1 and min(values) > 0 and min(values) <= f.value <= max(values)


def _unsigned(f, grain, kind, value, play, figs, signs):
    """A change written as its size alone ("1,020 to 1,680: 660" in a column without a minus sign), or three figures of
    which another one is the sum."""
    if kind == "sum":
        return len(figs) == 2 and abs(f.value - abs(figs[0].value - figs[1].value)) <= play + max(f.step, grain) / 2 + 1e-6
    return not signs and bool(_fits(f, grain, abs(value), play))


def _most(ok, bad):
    return ok >= 4 and ok >= 3 * bad


_SAYS = {"sum": "The figures in this row add up to", "difference": "The difference between the figures in this row is",
         "change": "The change between the figures in this row is", "share": "The share the figures in this row give is"}


def _in_rows(t):
    """Rows that break a relation between the columns that the other rows follow."""
    signs = {j for r in t.rows for j, f in r.at.items() if f.value < 0}
    holds, few = defaultdict(list), len(t.rows) // 4       # column -> [(how many rows agree, kind, {row that doesn't: what it should be}, those that do, those that may)]
    for j, kind, cols in _formulas(t):
        ok, near, bad, averages = set(), set(), {}, 0
        for n, r in enumerate(t.rows):
            if j not in r.at or r.at[j].empty or any(c not in r.at or r.at[c].percent and not t.percent[c] for c in cols):
                continue                                   # also a row of percentages, whose change is given in points
            figs = [r.at[c] for c in cols]
            e = _expect(kind, [(f, t.grain[c]) for f, c in zip(figs, cols)])
            fits = e and _fits(r.at[j], t.grain[j], *e, any(f.empty for f in figs))
            if fits is False and _unsigned(r.at[j], t.grain[j], kind, *e, figs, j in signs) or (
                    fits and kind in ("sum", "difference") and any(abs(r.at[j].value - f.value) <= max(r.at[j].step, t.grain[j]) for f in figs)):
                fits = None                                # also when the result is one of the figures: the others are next to nothing
            if fits is False and not r.at[j].value and e[0] < 0 and j not in signs:
                fits = None                                # a gap of less than nothing, written as 0
            if e and fits is not False:
                near.add(n)
            if fits:
                ok.add(n)
            elif fits is False and not _NOT_ADDED.search(r.label):
                if kind == "sum" and _an_average(r.at[j], figs):
                    averages += 1                          # not reported, but it speaks against the relation
                else:
                    bad[n] = e[0], figs
                if len(bad) + averages > max(few, averages):
                    break
        if _most(len(ok), len(bad) + averages):
            if kind == "sum":
                # a part that is nothing in the rows that agree may be one that is taken off
                bad = {n: b for n, b in bad.items() if not any(t.rows[n].at[c].value and not any(t.rows[m].at[c].value for m in ok) for c in cols)}
            holds[j].append((len(ok), kind, bad, ok, near))
    t.worked_out = {j for j, found in holds.items() if any(kind != "sum" for _, kind, *_ in found)}
    for j, found in holds.items():
        fits = set().union(*(near for *_, near in found))  # a row that follows any of the relations is fine
        n_ok, kind, bad, ok, _ = max(found, key=lambda x: (x[0], x[1] == "sum"))
        usual = Counter(t.rows[n].at[j].step for n in ok).most_common(1)[0][0]
        for n, (value, figs) in bad.items():
            r = t.rows[n]
            if n not in fits and r.at[j].step == usual:
                yield Odd(r.page, r.text, f"{_SAYS[kind]} {fmt(round(value, 1))}{'%' if t.percent[j] else ''}, not {r.at[j].raw}. "
                          f"{n_ok} other rows of the table are worked out this way and agree.", _way(kind, figs, value),
                          [(r.page, r.text, "the row")], sure=kind != "sum" or not _PEOPLE.search(r.label),     # people may stand in two columns
                          less=kind == "sum" and r.at[j].value < value)


def _in_columns(t):
    """Rows that are the sum of the rows above (or below) them in most columns, but not in all."""
    rows = [r for r in t.rows if not all(f.percent or f.empty for f in r.at.values()) and not _NOT_ADDED.search(r.label)]
    if any(_STEP.match(r.label) for r in rows):
        return
    signs, totals = {j for r in rows for j, f in r.at.items() if f.value < 0}, []
    for i, r in enumerate(rows):
        # a row called a total, or the first or last of its table, is one; any other row has to show it in more columns
        need, best = 3 if _TOTAL.search(r.label) or i in (0, len(rows) - 1) else 5, None
        cols = [j for j, f in r.at.items() if not f.empty and not t.percent[j] and j not in t.worked_out]
        if len(cols) < need:
            continue
        for side in (rows[:i][::-1], rows[i + 1:]):             # the rows above it, from the nearest up, and those below
            runs = {j: _Run(t.grain[j]) for j in cols}
            for m, x in enumerate(side, 1):
                for j in [j for j in runs if j not in x.at]:
                    del runs[j]                                 # a part without a figure: longer runs say nothing here
                for j, run in runs.items():
                    run.add(x.at[j])
                if sum(j in signs or run.value - run.play <= r.at[j].value + max(r.at[j].step, t.grain[j]) for j, run in runs.items()) < need:
                    break                                       # past the total in too many columns, and it only grows
                ok, bad = [], []
                for j, run in runs.items() if m > 1 else ():
                    if run.filled < 2 or run.known > 1 and 0 < run.low <= r.at[j].value <= run.high:       # an average, no sum
                        continue
                    fits = _fits(r.at[j], t.grain[j], run.value, run.play, run.known < m)
                    if fits is not None:
                        (ok if fits else bad).append((j, run.value))
                        if 4 * len(bad) > len(cols):
                            break
                # growth rates and averages stand in columns written another way than the counts beside them
                steps = {r.at[j].step for j, _ in ok}
                bad = [b for b in bad if r.at[b[0]].step in steps]
                if len(ok) >= need and len(ok) >= 3 * len(bad) and (best is None or (len(ok), -m) > best[:2]):
                    best = (len(ok), -m, bad, side, {j for j, _ in ok})
        if best:
            totals.append((r, *best))
    for r, n_ok, less, bad, side, ok in totals:
        for j, value in bad:
            part, rest = side[:-less], side[-less:]
            if _adds_up_with(r.at[j], t.grain[j], part, rest, j):
                continue                                        # one more part has a figure in this column alone
            if any(x.at[j].value and not any(x.at[k].value for k in ok) for x in part):
                continue                                        # a part that is nothing elsewhere may be one that is taken off
            if side[0].line < r.line:
                part = part[::-1]
            parts = [(x.page, x.text, "one of its parts") for x in part] if len(part) <= 4 else []
            yield Odd(r.page, r.text, f"The rows that make up this total add up to {fmt(value)}, not {r.at[j].raw}. In {n_ok} other "
                      f"columns of the table they do add up.", _way("sum", [x.at[j] for x in part], value),
                      [(r.page, r.text, "the total"), *parts], less=r.at[j].value < value,
                      # a column of its own kind (visitors, the busiest day) may not add up at all: one that does elsewhere is no such column
                      sure=any(j in x[-1] for x in totals if x[0] is not r))


class _Run:
    """The figures of one column over a run of rows, added up as the run grows."""
    def __init__(self, grain):
        self.grain, self.value, self.play, self.filled, self.known, self.low, self.high = grain, 0, 0, 0, 0, float("inf"), float("-inf")

    def add(self, f):
        self.value += f.value
        self.filled += bool(f.value)
        if not f.empty:
            self.play += max(f.step, self.grain) / 2
            self.known, self.low, self.high = self.known + 1, min(self.low, f.value), max(self.high, f.value)


def _adds_up_with(f, grain, part, rest, j):
    """True when the column gives its total once the rows next to the parts are counted too, those without a figure as none."""
    run = _Run(grain)
    for x in part:
        run.add(x.at[j])
    for x in rest:
        if j in x.at:
            run.add(x.at[j])
            if abs(f.value - run.value) <= run.play + max(f.step, grain) / 2 + 1e-6:
                return True
    return False


def _parts_missing(t):
    """A total of 100% over rows whose shares and counts both add up to less, or more, by the same part."""
    for i, r in enumerate(t.rows):
        part = t.rows[:i]
        if not _TOTAL.search(r.label) or len(part) < 3:
            continue
        for p in (j for j, f in r.at.items() if t.percent[j] and abs(f.value - 100) < 0.6):
            for c in (j for j, f in r.at.items() if not t.percent[j] and f.value > 0):
                if any(p not in x.at or c not in x.at for x in part):
                    continue
                share, count = sum(x.at[p].value for x in part), sum(x.at[c].value for x in part)
                under, below = 0, False           # a total can also stand over its parts
                for x in t.rows[i + 1:]:
                    under += x.at[p].value if p in x.at else 0
                    below = below or abs(under - 100) < 1
                if below:
                    continue
                if (50 < share < 97 or 103 < share < 130) and abs(share - count / r.at[c].value * 100) < 1:
                    yield Odd(r.page, r.text, f"The {len(part)} rows above add up to {fmt(count)} and {share:.1f}%, not "
                              f"{r.at[c].raw} and {r.at[p].raw}.",
                              f"{_plus([x.at[c] for x in part])} = {fmt(count)}", [(r.page, r.text, "the total")], sure=False,
                              less=count > r.at[c].value)
                    return


def _between(tables):
    """Rows where two tables give different figures for what is the same figure in the other rows they share: a column of
    one is the sum of several columns of the other."""
    named = [{_name(r.label): r for r in t.rows if re.search("[a-z]{3}", _name(r.label))} for t in tables]
    where = defaultdict(set)
    for n, names in enumerate(named):
        for name in names:
            where[name].add(n)
    pairs = Counter((a, b) for ns in where.values() for a in ns for b in ns if a != b)
    added = {}              # (table, row name) -> its sums over every run of two or more columns: [(sum, run, play)], sorted

    def sums(b, name):
        if (b, name) not in added:
            t, r = tables[b], named[b][name]
            plain, out = [j for j, p in enumerate(t.percent) if not p], []
            for i in range(len(plain)):
                for m in range(i + 2, len(plain) + 1):
                    run = tuple(plain[i:m])
                    if all(c in r.at for c in run) and sum(1 for c in run if r.at[c].value) > 1:
                        out.append((*_sum_range([(r.at[c], t.grain[c]) for c in run]), run))
            added[b, name] = sorted(out)
        return added[b, name]
    when = [({*re.findall(r"\b(?:19|20)\d\d\b", t.head)}, {m.lower() for m in _PERIOD.findall(t.head)}) for t in tables]
    disputed = set()
    for (a, b), shared in pairs.items():
        if shared < 5 or any(x and y and not x & y for x, y in zip(when[a], when[b])):
            continue                                       # tables of two different years
        one, names = tables[a], [x for x in named[a] if x in named[b]]
        for j in (j for j, p in enumerate(one.percent) if not p):
            agree, got = Counter(), [(x, named[a][x].at[j]) for x in names if j in named[a][x].at and not named[a][x].at[j].empty]
            for x, f in got:
                near = sums(b, x)
                room = max((play for _, play, _ in near), default=0) + max(f.step, one.grain[j]) / 2
                for value, play, run in near[bisect_left(near, (f.value - room - 1e-6,)):]:
                    if value > f.value + room + 1e-6:
                        break
                    if _fits(f, one.grain[j], value, play):
                        agree[run] += 1
            if not agree or agree.most_common(1)[0][1] < 4:
                continue
            run, ok = agree.most_common(1)[0]
            bad = []
            for x, f in got:
                r, s = named[a][x], named[b][x]
                if all(c in s.at for c in run) and not _NOT_ADDED.search(r.label):
                    figs = [s.at[c] for c in run]
                    value, play = _sum_range([(x, tables[b].grain[c]) for x, c in zip(figs, run)])
                    if _fits(f, one.grain[j], value, play, any(x.empty for x in figs)) is False:
                        bad.append((f.value, r, s, value, figs))
            if not bad or not _most(ok, len(bad)):
                continue
            bad.sort(key=lambda x: x[0])
            if len(bad) > 1 and abs(bad[-1][0] - bad[-1][3] - sum(v - w for v, _, _, w, _ in bad[:-1])) < 1e-6:
                bad.pop()                                  # the total is off only because another row is
            for v, r, s, value, figs in bad:
                both = _name(r.label), min(a, b), max(a, b)
                if both not in disputed:                   # which of the two is wrong, no arithmetic can say: never sure
                    disputed.add(both)
                    yield Odd(r.page, r.text, f"The table on page {s.page} gives {fmt(value)} for this row, not {r.at[j].raw}. In {ok} other "
                              f"rows the two tables agree.", _way("sum", figs, value),
                              [(r.page, r.text, "the row"), (s.page, s.text, "the same row in another table")], sure=False)


def _split_twice(tables):
    """One total that two tables split into different parts."""
    seen = []
    for t in tables:
        for r in t.rows:
            figs = [r.at[j] for j in sorted(r.at) if not t.percent[j]]
            if not _TOTAL.search(r.label) or not 3 <= len(figs) <= 5 or figs[0].value < 100:
                continue
            whole, parts = figs[0].value, [f.value for f in figs[1:]]
            if abs(sum(parts) - whole) > 0.002 * whole + len(parts):
                continue
            for s, other_whole, other in seen:
                if other_whole == whole and len(other) == len(parts) and max(
                        abs(x - y) for x, y in zip(sorted(parts), sorted(other))) > 0.01 * whole:
                    yield Odd(r.page, r.text, f"Page {s.page} splits the same total of {fmt(whole)} into "
                              f"{' and '.join(fmt(v) for v in other)}, not {' and '.join(fmt(v) for v in parts)}.",
                              "", [(r.page, r.text, "the total"), (s.page, s.text, "the same total in another table")], sure=False)
                    break
            else:
                seen.append((r, whole, parts))


def _diagrams(page, lines):
    """A diagram of boxes, one figure over its parts over their parts, where the two lower rows add up to the same and
    the top box says something else."""
    found, levels, label, gap = [], [], "", 0              # levels: [(figures, text, the words above)]

    def close():
        if len(levels) >= 3 and len(levels[0][0]) == 1:
            top, low = levels[0][0][0], [sum(f.value for f in lv[0]) for lv in levels[1:]]
            if low[0] >= 10 and all(abs(x - low[0]) < 1e-6 for x in low) and abs(top.value - low[0]) > len(levels[1][0]) / 2 + 0.5:
                found.append(Odd(page, f"{levels[0][2]} {levels[0][1]}".strip(), f"The boxes under it add up to {fmt(low[0])}, not "
                                 f"{top.raw}.", f"{_plus(levels[1][0])} = {fmt(low[0])}", [(page, levels[0][1], "the box"), (page, levels[1][1], "the boxes under it")]))
        levels.clear()
    for _, words, figs, text, line in lines:
        bare = figs and not words and not any(f.percent or f.empty for f in figs) and text == " ".join(line.split())
        gap = 0 if bare else gap + 1
        if figs and not bare or gap > 6 or bare and levels and len(figs) <= len(levels[-1][0]):
            close()
        if bare:
            levels.append((figs, text, label))
        label = words or label
    close()
    return found


def odd_figures(doc):
    """The figures in the report's tables and diagrams that don't fit the others, in page order, each row once."""
    if doc.odd is None:
        found, tables = [], []
        for p, text in enumerate(doc.pages, 1):
            lines = _lines(text)
            tables += _tables(p, lines)
            found += _diagrams(p, lines)
        for t in tables:
            found += [*_in_rows(t), *_in_columns(t), *_parts_missing(t)]
        found += [*_between(tables), *_split_twice(tables)]
        rows = {}
        for o in sorted((o for o in found if not (o.less and _ONCE.search(doc.pages[o.page - 1]))), key=lambda o: not o.sure):
            rows.setdefault((o.page, o.text), o)
        doc.odd = sorted(rows.values(), key=lambda o: o.page)[:MAX_ODD]
    return doc.odd
