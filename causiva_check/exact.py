"""The exact layer: results reached by direct comparison, with no AI. Each returns a result dict in the
check record's shape, or None when the rule can't decide (the claim then goes to the judged layer or is
listed as not checked)."""
import re

from .extract import anchors, words
from .numbers import find_numbers, fmt, is_year, key_numbers, pct_change

UP = r"\b(?:rose|risen|increase[ds]?|increasing|grew|grown|growth|gain(?:s|ed)?|up|climbed|jumped)\b"
DOWN = r"\b(?:fell|fallen|decrease[ds]?|decreasing|decline[ds]?|declining|dropped|drops?|down|lost)\b"

# a percentage states the change when it follows a change word ("grew 18%", "increased by about 9%", "an increase of
# 35%", "(22%)") or comes before one ("a 146.6% increase"); "households below 30% of median income" does not
_SAID_BEFORE = re.compile(rf"(?:\bby|(?:{UP}|{DOWN})(?:\s+of)?|\()\s*(?:(?:an?|about|approximately|around|roughly|nearly|"
                          r"almost|close to|over|more than|less than|under|at least|up to|some|just|~)\s*)*$", re.I)
_SAID_AFTER = re.compile(r"[\s-]*(?:increase|decrease|growth|gain|rise|jump|decline|drop|fall|change|more|higher|less|"
                         r"lower|fewer)\b", re.I)


def _result(result, evidence, finding, calculation=""):
    r = {"result": result, "method": "exact", "evidence": evidence, "finding": finding}
    if calculation:
        r["calculation"] = calculation
    return r


# ---------- arithmetic inside the claim's own words ----------

def arithmetic(claim):
    """Checks a figure the claim works out from figures it also states: a percent change between two values,
    or an average of listed values. The claim is its own source, so the evidence is the claim's words."""
    text = claim.text
    nums = [n for n in find_numbers(text) if not is_year(n)]

    # "rose 60% from $200,000 in 2015 to $300,000" / "from A to B, an increase of 60%"
    m = re.search(r"\bfrom\b(.{0,60}?)\bto\b(.{0,60})", text, re.I)
    pct = [n for n in nums if n.percent]
    if m and len(pct) == 1 and re.search(UP + "|" + DOWN, text, re.I):
        a_txt, b_txt = m.group(1), m.group(2)
        # ranks ("from 25th to 18th", "from No. 3 to No. 1") are positions, not amounts: no percent change
        rank = lambda t, n: re.match(r"(st|nd|rd|th)\b", t[n.end:]) or re.search(r"(No\.|#|rank(ed)?)\s*$", t[:n.start], re.I)
        a = [n for n in find_numbers(a_txt) if not is_year(n) and not n.percent and not rank(a_txt, n)]
        b = [n for n in find_numbers(b_txt) if not is_year(n) and not n.percent and not rank(b_txt, n)]
        if a and b and a[0].currency == b[0].currency:
            a, b, p = a[0], b[0], pct[0]
            change = pct_change(a.value, b.value)
            if change is None:
                return None
            if not (_SAID_BEFORE.search(text[:p.start]) or _SAID_AFTER.match(text[p.end:])):
                return None  # the percentage describes something else
            up, down = re.search(UP, text, re.I), re.search(DOWN, text, re.I)
            if (up and not down and change < 0) or (down and not up and change > 0):
                return None  # the words and the figures go opposite ways: not for a rule to settle
            calc = f"({fmt(b.value)} - {fmt(a.value)}) / {fmt(a.value)} = {change:+.1f}%"
            size, said = abs(change), abs(p.value)
            before = text[max(0, p.start - 14):p.start].lower()
            if re.search(r"(more than|over|at least)\s*$", before) and size >= said or \
                    re.search(r"(less than|under|nearly|almost|up to)\s*$", before) and size <= said:
                return None  # a bound that holds ("more than 20%" for 25%) is not an error
            ev = [{"source": "D", "where": f"page {claim.page}", "quote": text}]
            # Matches only when the figures as written give the percentage as written, to its last digit
            tol = max(10 ** -p.decimals / 2, said * 0.05 if p.hedged else 0) + 1e-9
            if abs(size - said) <= tol:
                return _result("matches", ev, f"The {p.raw} change matches the figures it is worked out from.", calc)
            # a near miss may come from inputs the writer rounded: neither a match nor an error, so left undecided
            ends = [abs(pct_change(a.value + d * a.step / 2, b.value - d * b.step / 2)) for d in (1, -1)]
            if min(ends) - tol <= said <= max(ends) + tol:
                return None
            return _result("doesnt_match", ev,
                           f"The change from {a.raw} to {b.raw} is {size:.1f}%, not {p.raw}.", calc)

    # "1,250 units in 2020, 980 in 2021, ... or an average of more than 800"
    # Only "an average of", "averaged" or "averaging" states the mean of the figures listed before it; "the average
    # household" does not, and a footnote list (with links) is never a list of values.
    m = re.search(r"\b(?:averag(?:ed|ing)\b|average\s+of\b)", text, re.I)
    if m and "http" not in text:
        before = [n for n in nums if n.end <= m.start() and not n.percent]
        after = [n for n in nums if n.start >= m.end() and not n.percent]
        if len(before) >= 3 and after:
            mean = sum(n.value for n in before) / len(before)
            target = after[0]
            calc = f"({' + '.join(fmt(n.value) for n in before)}) / {len(before)} = {fmt(round(mean, 1))}"
            ctx = text[max(0, target.start - 20):target.start].lower()
            if "more than" in ctx or "over" in ctx:
                ok = mean > target.value
            elif "less than" in ctx or "under" in ctx:
                ok = mean < target.value
            else:
                ok = target.same_as(mean)
            ev = [{"source": "D", "where": f"page {claim.page}", "quote": text}]
            if ok:
                return _result("matches", ev, f"The average of the listed figures is {fmt(round(mean))}, as stated.", calc)
            return _result("doesnt_match", ev,
                           f"The listed figures average {fmt(round(mean, 1))}, not {target.raw}.", calc)
    return None


# ---------- a figure looked up in a source ----------

def _window(lines, i, span=1):
    lo, hi = max(0, i - span), min(len(lines), i + span + 1)
    return " ".join(lines[j][2] for j in range(lo, hi) if lines[j][0] == lines[i][0])


def _has(word, text):
    return re.search(r"\b" + re.escape(word) + r"\b", text, re.I) is not None


def _stem(w):
    w = re.sub(r"['’]s$", "", w.lower())
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def _near(text, n, reach=55):
    """The claim's words around one figure, cut at the clause edges and at the figures beside it: in "Owner-occupied
    homes make up 71% of the county's 48,300 households", 48,300 gets "of the county's … households"."""
    lo, hi = max(0, n.start - reach), min(len(text), n.end + reach)
    for m in find_numbers(text):
        if m.end <= n.start and not is_year(m):
            lo = max(lo, m.end)
        elif m.start >= n.end and not is_year(m):
            hi = min(hi, m.start)
    left, right = text[lo:n.start], text[n.end:hi]
    left = re.split(r"[;(]|,\s+(?:and|but|while)\b|\band\s+(?=\$?\d)", left)[-1]
    right = re.split(r"[;(]|,\s+(?:and|but|while)\b|\band\s+(?=\$?\d)", right)[0]
    return left + n.raw + right


def _score(words_, years, row):
    """How well a source row fits one figure: content words in common, plus the claim's years the row also has."""
    have = {_stem(w) for w in re.findall(r"[A-Za-z][A-Za-z\-']+", row)}
    return sum(1 for w in words_ if _stem(w) in have) + sum(1 for y in years if re.search(r"\b" + y + r"\b", row))


def _same_kind(n, m, ln):
    return (m.percent == n.percent or (n.percent and re.search(r"%|percent", ln, re.I))) and \
        (not n.currency or not m.currency or m.currency == n.currency)


def lookup(claim, source, exclude=None):
    """Looks for each of the claim's figures in the source, in a row that fits the words around that figure.
    Matches: every figure is found in a fitting row. Doesn't match: the figure's name has a row in the source and the
    figure isn't in it but is on another name's row (taken from the wrong row), or a row that clearly fits the figure
    gives a different figure and the claim's figure is nowhere in the source. Otherwise None, and the judged layer
    decides. exclude(page, line) skips the claim's own place when the source is the document."""
    if source.error or not source.pages:
        return None
    key = key_numbers(claim.text)
    if not key:
        return None
    lines = [ln for ln in source.all_lines() if not (exclude and exclude(ln[0], ln[1]))]
    names = [a for a in anchors(claim.text) if any(_has(a, ln[2]) for ln in lines)]
    found, wrong_row, other_value = [], [], []
    for n in key:
        local = _near(claim.text, n)
        mine = [a for a in names if _has(a, local)]
        rare = sorted(mine, key=lambda a: sum(1 for ln in lines if _has(a, ln[2])))[:2]
        content = [w for w in words(re.sub(r"\d", " ", local)) if w not in mine][:10]
        years = [y for y in re.findall(r"\b(?:19|20)\d\d\b", local)]
        hit, elsewhere = None, None
        for i, (p, ln_no, ln) in enumerate(lines):
            ocr = source.is_ocr(p, ln_no)
            for m in find_numbers(ln):
                if _same_kind(n, m, ln) and n.same_as(m.value):
                    # a row that names something is judged on its own; a bare row of figures borrows its neighbours' labels
                    win = ln if re.search(r"[A-Za-z]{3,}", re.sub(r"\d", "", ln)) else _window(lines, i)
                    if rare and any(_has(a, win) for a in rare):
                        hit = (p, ln, ocr)
                    elif not rare and _score(content, years, win) >= 2:
                        hit = (p, ln, ocr)
                    elif elsewhere is None:
                        elsewhere = (p, ln, ocr)
                    break
            if hit:
                break
        if hit:
            found.append((n, hit))
            continue
        if elsewhere and rare:
            own = [(p, ln, source.is_ocr(p, k)) for (p, k, ln) in lines if _has(rare[0], ln) and
                   any(m.decimals == n.decimals and m.percent == n.percent and not is_year(m) for m in find_numbers(ln))]
            if own:
                wrong_row.append((n, elsewhere, own[0], rare[0]))
        elif not elsewhere and not is_year(n):
            # the right row, a different figure: a row that fits on names or on 3+ words, with one figure of the kind
            fits = []
            for (p, k, ln) in lines:
                vals = [m for m in find_numbers(ln) if not is_year(m) and _same_kind(n, m, ln)
                        and not re.search(r"(?:over|under|than|above|below)\s*$", ln[:m.start], re.I)]
                if len(vals) != 1 or vals[0].same_as(n.value):
                    continue
                named = rare and any(_has(a, ln) for a in rare)
                if named and _score(content, years, ln) >= 1 or not rare and _score(content, years, ln) >= 3:
                    fits.append((p, k, ln, vals[0]))
            if len(fits) == 1:
                other_value.append((n, fits[0]))

    def where(p, ocr=False):
        w = f"page {p}" if len(source.pages) > 1 else "the page"
        return w + (", image (OCR)" if ocr else "")
    if wrong_row:
        n, (p1, ln1, o1), (p2, ln2, o2), name = wrong_row[0]
        return _result("doesnt_match",
                       [{"source": source.id, "where": f"{where(p2, o2)}, the row for {name}", "quote": ln2.strip()},
                        {"source": source.id, "where": f"{where(p1, o1)}, another row", "quote": ln1.strip()}],
                       f"The source's row for {name} doesn't show {n.raw}; {n.raw} is on another row.")
    if other_value:
        n, (p, k, ln, v) = other_value[0]
        return _result("doesnt_match", [{"source": source.id, "where": where(p, source.is_ocr(p, k)), "quote": ln.strip()}],
                       f"The source gives {v.raw} here, not {n.raw}.")
    if len(found) == len(key):
        return _result("matches", [{"source": source.id, "where": where(p, o), "quote": ln.strip()} for _, (p, ln, o) in found],
                       "The source gives the same figure" + ("s" if len(found) > 1 else "") + ".")
    return None
