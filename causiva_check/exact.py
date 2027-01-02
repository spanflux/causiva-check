"""The exact layer: results reached by direct comparison, with no AI. Each returns a result dict in the
check record's shape, or None when the rule can't decide (the claim then goes to the judged layer or is
listed as not checked)."""
import re
from bisect import bisect_left
from dataclasses import dataclass, replace

from .extract import (_ANY_VERB, _CITE, _COMMON, _INITIAL, _NUMBERED, _SAYS, _SHORT_FORM, _STARTERS, _STATES, _VERB, MONTH, STOP, _spans,
                      anchors, key_figures, words)
from .numbers import SCALES, find_numbers, fmt, is_year, pct_change
from .sources import OCR_MARK

UP = r"\b(?:rose|risen|increase[ds]?|increasing|grew|grown|growth|gain(?:s|ed)?|up|climbed|jumped)\b"
DOWN = r"\b(?:fell|fallen|decrease[ds]?|decreasing|decline[ds]?|declining|dropped|drops?|down|lost)\b"

_ABOUT = (r"(?:(?:an?|about|approximately|around|roughly|nearly|almost|close to|over|more than|less than|under|at least|"
          r"up to|some|just|~)\s*)*")
# a percentage states the change when it follows a change word ("rose 12%", "increased by about 7%", "an increase of
# 40%", "(25%)") or comes before one ("a 12.5% increase"); "kitchens below 30% of the town's need" does not
_SAID_BEFORE = re.compile(rf"(?:\bby|(?:{UP}|{DOWN})(?:\s+of)?|\()\s*{_ABOUT}$", re.I)
_SAID_AFTER = re.compile(r"[\s-]*(?:increase|decrease|growth|gain|rise|jump|decline|drop|fall|change|more|higher|less|"
                         r"lower|fewer)\b", re.I)

# What may stand between the percentage and its two figures. "grew 25% between 2015 and 2020, from 120 to 150":
# a time and punctuation, nothing else.
_YEARS = r"(?:19|20)\d\d(?:\s*(?:and|to|[-\u2013/])\s*(?:19|20)?\d\d)?"
_TIME = (r"(?:on average|overall|(?:since|over|in|between|during|within|by)\s+(?:the\s+)?"
         rf"(?:[\w-]+\s+){{0,3}}?(?:years?|decades?|months?|periods?|{_YEARS}))")
_SPAN = re.compile(r"\b(?:(?:between|from)\s+(?:19|20)\d\d\s+(?:and|to)\s+(?:19|20)\d\d|on average|overall|(?:over|during|in) (?:that|this|the) (?:same )?(?:period|time))\b", re.I)
_ASIDE = re.compile(rf"[\s,:()\u2013\u2014-]*(?:{_TIME}[\s,:()\u2013\u2014-]*)*", re.I)
# "went from 120 visits to 150 visits in 2020, or a 25% increase": a verb of change before "from"; after the figures
# their unit and year, then a break, then the percentage.
_MOVED = re.compile(r"\b(?:(?:ris|rose|gr[eo]w|f[ae]ll|drop|declin|decreas|increas|climb|jump|gain|los[et]|shr[aiu]nk|expand|"
                    r"soar|surg|plung|slid|slip|chang|mov|shift)[a-z]*|went|go(?:es|ing|ne)?)"
                    r"(?:\s+(?:up|down|back|[a-z]+ly))?[\s(]*$", re.I)
# a second part of the same amount: "1 hour and 20 minutes", "6 feet 2 inches"
_AND_MORE = re.compile(r"\s*(?:[a-z]+,?\s+(?:and|plus)|hours?|minutes?|years?|months?|weeks?|days?|feet|foot|yards?|miles?|pounds?|stones?|degrees?),?\s+(?!(?:19|20)\d\d\b)\d", re.I)
# "1 500" may be one number or two, so a rule leaves such a claim alone
_SPACED = re.compile(r"(?<![\d.,])\d{1,3}[ \u00a0\u2009\u202f]\d{3}(?![\d.,]\d|\d)")
# after the percentage nothing else may say what it is a percentage of: "(62.5% women)", "up 15% in Marlowe", "10% per cook"
_DONE = re.compile(rf"\s*(?:$|[)\].,;:!?\"\u201d\u2019\u2013\u2014]|(?:and|but|while|whereas|from|than before)\b|{_TIME})", re.I)
_SO = re.compile(r"(?:\s+(?!(?:and|but|while|whereas|as|al?though|when|because|after)\b)[\w/-]+){0,6}?"
                 r"(?:\s*[,;:(\u2013\u2014-]+\s*|\s+(?=(?:or|representing|which is|that is)\b))"
                 r"(?:(?:or|representing|marking|meaning|which is|that is|equal to|equivalent to)\s+)?"
                 rf"(?:(?:an?|the)\s+)?(?:(?:total|overall|net)\s+)?(?:(?:{UP}|{DOWN})(?:\s+(?:of|by))?\s+)?{_ABOUT}", re.I)

# a percentage that is right on another basis than the two figures as they stand: a yearly rate, prices adjusted
_A_YEAR = re.compile(r"annual|yearly|\bCAGR\b|compound|year[- ]o|\b(?:per|a|each|every)\s+(?:year|month|week|quarter|annum)\b", re.I)
_ADJUSTED = re.compile(r"inflation|deflat|\breal\b(?!\s+estate)|\bnominal|\badjust|constant (?:prices|dollars)|seasonal|like[- ]for[- ]like|"
                       r"\d\s?dBA?\b|\bdecibels?\b|\bp[hH]\b|\bmagnitude|\brichter", re.I)          # ten decibels more is ten times as much

# "from" and "to" are followed by the figure itself, and it is an amount: no date, rank, age, quarter or time of day
_LEAD = re.compile(rf"\s*{_ABOUT}(?:(?:average|total|median|mean|low|high|peak|record|estimated)\s+(?:of\s+)?)?{_ABOUT}", re.I)
_NO_AMOUNT = re.compile(rf"\s*(?:(?:st|nd|rd|th|a\.?m|p\.?m|o.clock|[QH]\d+|:\d+|(?:of\s+)?{MONTH})\b|-?\s?years?[\s-]olds?\b|"
                        r"(?:in|out of)\s+(?:every\s+)?(?:(?!(?:19|20)\d\d\b)\d[\d,]*|two|three|four|five|six|seven|eight|nine|ten)\b)", re.I)     # "1 in 4"
# the word or sign right after an amount, and what it is counted by: "1,500 MW", "400 per 100,000", "$500 a week"
_COUNTED = re.compile(r"\s*-?((?!(?:in|to|by|at|on|and|or|from|per|an?|each|every|over|during|between|for|of)\b)[a-z\u00b5][\w/\u00b2\u00b3]*)?", re.I)
_COUNTED_BY = re.compile(r"[^,;.]{0,25}?(?:\b(?:per|an?|each|every)\s+|/)(\d[\d,]*|[a-z]+)", re.I)
# the percentage of something, or against something else: "25% of capacity", "10% more than expected"
_OF_ANOTHER = re.compile(r"\s*(?:of\b|(?:more|higher|less|lower|fewer|larger|smaller)\s+than\b)", re.I)
# "from 1 hour to 90 minutes"
_MEASURE = re.compile(r"\s*-?(seconds?|minutes?|hours?|days?|weeks?|months?|years?|ounces?|pounds?|lbs?|grams?|kg|kilograms?|tons?|tonnes?|"
                      r"inch(?:es)?|feet|foot|yards?|miles?|km|kilomet(?:er|re)s?|met(?:er|re)s?|acres?|hectares?)\b", re.I)
_FRACTION = re.compile(r"\d\s?[\u2044\u00bc-\u00be\u2150-\u215e]")     # "7½", "71⁄2": can't be read reliably

# what stands between two figures of one list: "8.1 million in 2028 and 9.4 million in 2030", "40, 55 and 60"
_NEXT = re.compile(r"(?:(?:in|by|for)\s+(?:19|20)\d\d\s*)?(?:,\s*(?:(?:and|then|to)\b\s*)*|(?:(?:and|then|to)\b\s*)+)", re.I)


def _unit(n):
    return re.sub(r"[^a-z]", "", n.raw.lower())


def _series(text, nums, between=_NEXT):
    """The first figure, with the ones of its kind listed right after it: the same count in later years."""
    out = nums[:1]
    for n in nums[1:]:
        if (n.currency, _unit(n)) != (out[0].currency, _unit(out[0])) or not between.fullmatch(text[out[-1].end:n.start].strip()):
            break
        out.append(n)
    return out


def _result(result, evidence, finding, calculation=""):
    r = {"result": result, "method": "exact", "evidence": evidence, "finding": finding}
    if calculation:
        r["calculation"] = calculation
    return r


# ---------- arithmetic inside the claim's own words ----------

def arithmetic(claim):
    """Finds a percent change that doesn't follow from the two values the claim states with it. The claim is its own source, so
    the evidence is the claim's words. One that does follow says nothing of the sources yet, so it is never a result."""
    if _FRACTION.search(claim.text) or _SPACED.search(claim.text) or any(n.minus for n in find_numbers(claim.text)):
        return None
    return _change(claim)


def _amounts(text):
    """The amount right after "from" or "to", with the ones of its kind listed right after it; [] when it is none."""
    nums = find_numbers(text)
    if not nums or not _LEAD.fullmatch(text[:nums[0].start]) or _NO_AMOUNT.match(text[nums[0].end:]) or \
            is_year(nums[0]) or nums[0].percent:
        return []
    return _series(text, [n for n in nums if not is_year(n) and not n.percent])


def _in_scale(a, b):
    """a, read in b's scale when only b says one: "from $1.2 to $1.5 million". "From 900,000 to 1.2 million" stays."""
    scale = SCALES.get(_unit(b), 1)
    if _unit(a) or scale == 1 or a.value >= 1000:
        return a
    return replace(a, value=a.value * scale, step=a.step * scale)


def _change(claim):
    """"rose 25% from $240,000 in 2015 to $300,000" or "from A to B, an increase of 25%"."""
    text = claim.text
    m = re.search(r"\bfrom\b(.{0,60}?)\bto\b(.{0,60})", text, re.I)
    pct = [n for n in find_numbers(text) if n.percent]
    if not m or len(pct) != 1 or not re.search(UP + "|" + DOWN, text, re.I):
        return None
    p, a, b = pct[0], _amounts(m.group(1)), _amounts(m.group(2))
    if not a or not b or a[0].currency != b[0].currency or _NOT.search(text) or SCALES.get(_unit(a[0]), 1) > 1 and not _unit(b[0]) and b[0].value < 1000:
        return None                                          # "never rose 25%"; "from $1.5 million to $1.2"
    units = [u.group(1).lower().rstrip("s") for u in (_MEASURE.match(m.group(1)[a[-1].end:]), _MEASURE.match(m.group(2)[b[0].end:])) if u]
    if len(set(units)) > 1:
        return None
    tails = [m.group(1)[a[-1].end:], m.group(2)[b[0].end:]]
    if re.search(r"\b(?:thanks|due|owing|compared|according|relative|next|will|rise|fall|grow|drop|up|down)\s*$", tails[0], re.I):
        return None                                          # "from 400 in 2015 thanks to 500 volunteers"
    for what in (_COUNTED, _COUNTED_BY):                     # "from 1,500 MW to 1.2 GW", "from $500 a week to $2,253 a month"
        said = [(x.group(1) or "").lower().rstrip("s") if x else "" for x in map(what.match, tails)]
        if said[0] and said[0] != said[1]:
            return None
    after, before = _SAID_AFTER.match(text[p.end:]), _SAID_BEFORE.search(text[:p.start])
    if not after and not before:
        return None  # the percentage describes something else
    done, last = p.end + (after.end() if after else 0), m.start(2) + b[-1].end
    if p.end <= m.start():
        together = _ASIDE.fullmatch(text[done:m.start()])
    else:
        together = _MOVED.search(text[:m.start()]) and _SO.fullmatch(text[last:p.start].rstrip() + " ") and _DONE.match(text[done:])
    if not together or any(_AND_MORE.match(x) for x in (m.group(1)[a[-1].end:], text[last:p.start] or text[last:])):
        return None  # "deliveries rose 20%, and visits grew from 100 to 150"; "from 1 hour and 20 minutes to 1 hour"
    pairs = [(_in_scale(x, y), y) for x in a for y in b]
    a, b = pairs[0]
    if len(pairs) > 1:      # the change can be to or from any figure of the list: the one that gives it, if any does
        fit = [(x, y) for x, y in pairs if x.value and p.same_as(abs(pct_change(x.value, y.value)))]
        if not fit:
            return None
        a, b = fit[0]
    change = pct_change(a.value, b.value)
    if change is None:
        return None
    up, down = re.search(UP, text, re.I), re.search(DOWN, text, re.I)
    if up and down or up and change < 0 or down and change > 0:
        return None  # the words and the figures go opposite ways, or may: not for a rule to settle
    calc = f"({fmt(b.value)} - {fmt(a.value)}) / {fmt(a.value)} = {change:+.1f}%"
    size, said = abs(change), abs(p.value)
    ev = [{"source": "D", "where": f"page {claim.page}", "quote": text}]
    # Matches only when the figures as written give the percentage as written, to its last digit
    tol = max(10 ** -p.decimals / 2, min(said * 0.05, p.unit / 2) if p.hedged else 0) + 1e-9
    around = text[max(0, p.start - 40):p.start] + "|" + re.split(r"\bfrom\b", text[p.end:p.end + 50])[0]
    if _ADJUSTED.search(text) or _A_YEAR.search(around):
        return None
    if abs(size - said) <= tol and not (p.bound > 0 and size < said or (p.bound < 0 or p.nearly) and size > said + 1e-9 or p.without and abs(size - said) < 1e-9):
        return None
    if replace(p, value=said).allows(replace(p, value=size)) or _OF_ANOTHER.match(text[p.end:]):
        return None  # a bound that holds ("more than 20%" for 25%) is not an error
    # a near miss may come from inputs the writer rounded ("about 400" can be 412): neither a match nor an error, so left undecided
    room = [max(n.step / 2, n.room()) for n in (a, b)]
    way = 1 if change > 0 else -1                            # with both figures rounded the change can even go the other way
    ends = [way * (pct_change(a.value + d * room[0], b.value - d * room[1]) or 0) for d in (1, -1)]
    if a.bound or b.bound or any(re.match(r"-?[a-z]", t, re.I) for t in tails) or min(ends) - tol <= said <= max(ends) + tol:
        return None
    # an average for each year, or for any other two parts of the time or more, is half the change at most; "fell 29% a year" can halve it
    if said <= max(size / 2, 100 - 100 * (1 - min(size, 100) / 100) ** 0.5 if change < 0 else 0) + tol:
        return None
    if not after and before.group(0).startswith("("):
        return None  # "grew from 400 to 500 (125%)": nothing says that it is the change
    # "up 8% from 2019", "a 9% increase over the last year", "in 2020 dollars": the percentage may have another start or basis
    if p.end > m.start() and not re.match(r"\s*(?:$|[)\].,;:!?\"\u201d\u2019]|(?:and|but|while|whereas)\b)", text[done:]) or \
            p.end <= m.start() and re.search(r"[a-z]", re.sub(_SPAN, "", text[done:m.start()]), re.I):
        return None
    if abs(abs(b.value - a.value) - said) <= tol:
        return None                                          # "grew 8%, from 41 to 49": points, called percent
    if not _says_only(text, [(p.start, p.end), (m.start(1) + a.start, m.start(1) + a.end), (m.start(2) + b.start, m.start(2) + b.end)]):
        return None
    return _result("doesnt_match", ev, f"The change from {a.raw} to {b.raw} is {size:.1f}%{_not(text, p)}.", calc)


_CHANGE_ONLY = set("""from to by of a an the or and up down increase increased rise rose risen growth grew grow grown gain gained jump jumped
    climb climbed decrease decreased decline declined drop dropped fall fell fallen loss lost total overall net more less than over nearly
    almost about around roughly approximately""".split())
_OTHER_BASIS = re.compile(r"\b(?:each|every|per|annual\w*|yearly|monthly|weekly|daily|organic\w*|underlying|comparable|core|terms|exchange|today|money|"
                          r"constant|current|nominal|adjusted|weighted|relative|expected|planned|forecast|compared|years?|months?|weeks?|days?|hours?|"
                          r"decades?|quarters?|periods?|time|last|previous|prior|earlier|ago|since|same|existing|averag\w*|mean|median|rates?|pace|typical\w*|so|thereabouts|estimate[sd]?|provisional|round(?:ed|ing)|"
                          r"standardi[sz]ed)\b", re.I)


def _says_only(text, figures):
    """True when a sentence gives the change and its two figures and nothing else: "The rent rose 25% from $400 in 2015 to
    $500 in 2020." Any other word can say that the percentage has another start, basis or subject. figures: where they stand."""
    basis, text = _OTHER_BASIS.search(text), re.sub(r",?\s+according to [^,;:()\d]+$", "", text)
    verb = re.search(rf"\b(?:{_MORE}|{_FEWER})\b", text, re.I)
    if not verb or verb.start() > min(at for at, _ in figures) or re.search(r"[,;:()%\d]", text[:verb.start()]) or basis:
        return False
    last = max(end for _, end in figures)
    behind = {w.lower() for w in re.findall(r"[^\W\d_]+", re.sub(r"\bin\s+(?=(?:19|20)\d\d\b)", "", text[last:]))} - _CHANGE_ONLY
    if behind and (len(behind) > 1 or re.search(r"[$\u20ac\u00a3]", text) or not re.match(r"\s+[^\W\d_]", text[last:])):
        return False                                         # "to $500 in 2020 (real)", but "from 400 to 500 kitchens"
    rest = text
    for at, end in sorted(figures, reverse=True):
        rest = rest[:at] + " " + rest[end:]
    rest, between = re.subn(r"\bbetween\s+(?:19|20)\d\d\s+and\s+(?:19|20)\d\d\b", " ", rest[verb.start():])
    if not between:
        rest = re.sub(r"\bin\s+(?:19|20)\d\d\b", " ", rest)
    words_ = {w.lower() for w in re.findall(r"[^\W\d_]+|\d+", rest)} - _CHANGE_ONLY
    return len(words_) <= 1 and not any(w.isdigit() or w == "average" for w in words_)       # one word for what is counted


def _said(text, n):
    """A figure with the word that bounds it: "more than 300", "about 50,000"."""
    said = re.search(r"(?:\bno(?:t)?\s+|\bas\s+|\bat\s+|\bup\s+|\bin\s+excess\s+)?[\w]+(?:\s+(?:than|as|of|to))?\s*$", text[:n.start])
    after = re.match(r"\+|-plus\b|\s+(?:or|and)\s+[a-z]+", text[n.end:]) if n.bound else None
    return f"{n.raw}{after.group(0)}" if after else f"{' '.join(said.group(0).lower().split())} {n.raw}" if said else n.raw


def _not(text, n):
    """", not 300", or for a bound "; the claim says more than 300"."""
    return f"; the claim says {_said(text, n)}" if n.bound else f", not {n.raw}"


# ---------- a figure looked up in a source ----------
#
# Three findings, each of which a reader can confirm with one look at the quoted line, and nothing else:
# - the source says the same thing with the same figure: Matches;
# - the figure stands in the row of another name of the same table: Doesn't match;
# - the source says the same in the same words with another figure: Doesn't match.
# Whether two differently worded statements speak of the same thing is never for a rule to settle.

def _has(word, text):
    return re.search(r"\b" + re.escape(word) + r"\b", text, re.I) is not None


def _stem(w):
    w = re.sub(r"['’]s?$", "", w.lower())
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def _stems(text):
    return {_stem(w) for w in words(re.sub(r"\d", " ", text))}


def _all_stems(text):
    return {_stem(w) for w in re.findall(r"[A-Za-z][A-Za-z\-'’]*", text)}


def _beside(text, n, reach=70):
    """The words before and after one figure, cut at the clause edges and at the figures beside it: in "Owner-occupied
    homes make up 71% of the county's 48,300 households", 48,300 gets "of the county's" and "households"."""
    lo, hi = max(0, n.start - reach), min(len(text), n.end + reach)
    lo, hi = lo and lo + len(re.match(r"[\w'’-]*", text[lo:])[0]), hi - len(re.search(r"[\w'’-]*$", text[n.end:hi])[0]) * (hi < len(text))    # whole words
    for m in find_numbers(text):
        if re.search(r"[A-Za-z]-$", text[:m.start]):
            continue                                                            # "K-12 kitchens"
        if m.end <= n.start and not is_year(m):
            lo = max(lo, m.end)
        elif m.start >= n.end and not is_year(m):
            hi = min(hi, m.start)
    edge = r"[;(]|,\s+(?:and|but|while)\b|\band\s+(?:an?\s+|the\s+|about\s+)?(?=\$?\d|$)"
    left = re.split(edge, re.sub(r"\([\s$€£~<>+\u2212-]*$", "", text[lo:n.start]))[-1]         # "heart disease (7.7%)" is about heart disease
    return left, re.split(edge, text[n.end:hi])[0]


# What a figure is measured over: "$1,250 a month" and "$15,000 a year" don't speak of the same.
_PERIODS = [re.compile(rf"\b(?:an?|per|each|every)\s+{unit}\b|\b(?:{adverb})\b|/\s?{short}\b", re.I) for unit, adverb, short in (
    ("hour", "hourly", "h(?:ou)?r"), ("day", "daily", "day"), ("night", "nightly", "night"), ("week", "weekly", "w(?:ee)?k"),
    ("month", "monthly", "mo(?:nth)?"), ("quarter", "quarterly", "quarter"), ("(?:year|annum)", "yearly|annual(?:ly|i[sz]ed)?", "y(?:ea)?r"))]
_BOUNDED = re.compile(r"\s+or\s", re.I)                  # "300 or more"
_COUNTS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten".split())}
_RANKS = {w: f"{i}th" for i, w in enumerate("zeroth first second third fourth fifth sixth seventh eighth ninth tenth".split())}
_MORE = r"rose|ris(?:e|es|en|ing)|increas\w+|gr[eo]w(?:n|s|ing|th)?|gain(?:s|ed)?|climb\w*|jump\w*|up(?=\s*(?:by\s*)?$)"
_FEWER = r"fell|fall(?:s|en|ing)?|decreas\w+|declin\w+|drop(?:s|ped|ping)?|shr[aiu]nk\w*|lost|loss(?:es)?|down(?=\s*(?:by\s*)?$)"
_CHANGED = re.compile(rf"\b(?:{_MORE}|{_FEWER}|change[sd]?|add(?:s|ed|ing)?|extra|additional)\b", re.I)
_A_LEVEL = re.compile(r"\b(?:to|at|reach\w*|from)(?:\s+[a-z]+(?:\s+(?:than|to|of))?)?\s*$", re.I)          # "fell to 2.1%", "rose to about 40"
# Words that turn a statement around: the same figure for one of them says nothing about the other.
_OPPOSITES = [tuple(re.compile(rf"\b(?:{words_})\b", re.I) for words_ in pair) for pair in (
    (_MORE, _FEWER), (r"support\w*|favou?r\w*|back(?:s|ed)?|approv\w+|agree[sd]?", r"oppos\w+|against|reject\w*|disapprov\w+|disagree\w*"),
    (r"(?:home)?owners?|owner-occupied|owned", r"renters?|renter-occupied|rented|tenants?"), ("men|males?|boys?", "women|females?|girls?"),
    ("urban", "rural"), ("with", "without"), ("public", "private"), ("employed", "unemployed"), ("insured", "uninsured"),
    ("sheltered", "unsheltered"), ("occupied", "vacant|unoccupied"), (r"open(?:s|ed|ings?)?", r"clos(?:e|es|ed|ings?|ures?)"), ("before", "after"),
    ("minimum|lowest|smallest|low", "maximum|highest|largest|high"), ("median", "average|mean"), (r"import(?:s|ed)?", r"export(?:s|ed)?"),
    ("births?", "deaths?"), ("revenues?", "expenses?|expenditures?|spending"), ("part[- ]time", "full[- ]time"), ("net", "gross"))]
_NOT = re.compile(r"\bnot\b(?!\s+(?:more|less|fewer|only|just)\b)|\bnever\b|\bno longer\b|n['\u2019]t\b", re.I)
_PLANNED = re.compile(r"\b(?:plan(?:s|ned)?|target\w*|goals?|aims?|project(?:ed|ions?)|forecast\w*|expect\w*|propos\w+|will|would|could)\b", re.I)
_PARTS = re.compile(rf"\b(?:{MONTH}|Q[1-4]|(?:first|second|third|fourth) quarter|spring|summer|autumn|fall(?= of| (?:19|20))|winter|"
                    r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?)\b", re.I)
_AGES = re.compile(r"\b(?:ag(?:ed?|es)|under|over|below|above)\s+(\d{1,2})(?:\s?(?:[-\u2013]|to|and)\s?(\d{1,2}|over|older|under|up))?\b(?![,.]?\d|\s?%)", re.I)


def _years(text):
    """The years and spans of years a text speaks of: "2021-22", "FY22" and "'22"."""
    out = set()
    for m in re.finditer(r"(?:\b(?:FY\s?)?((?:19|20)\d\d)|\bFY\s?(\d\d)|(?<![\w\d])['\u2019](\d\d))(?:\s?[-\u2010-\u2015/]\s?((?:19|20)?\d\d)\b)?(?![,.]?\d)", text):
        first = int(m.group(1) or "20" + (m.group(2) or m.group(3)))
        last = int(m.group(4) if len(m.group(4)) == 4 else str(first)[:2] + m.group(4)) if m.group(4) else first
        out.add((first, last))
    return out


def _fits_a_year(x, years):
    """A year inside a span fits it; two spans must be the same."""
    return any(x == y or x[0] == x[1] and y[0] <= x[0] <= y[1] or y[0] == y[1] and x[0] <= y[0] <= x[1] for y in years)


def _other_years(a, b):
    """True when two texts name years and share none."""
    return bool(a and b) and not any(_fits_a_year(x, b) for x in a)


def _small(text):
    """The small numbers in words and names: "one-bedroom", "2-person", "the second quarter"."""
    low = text.lower()
    return ({_COUNTS[w] for w in re.findall(r"[a-z]+", low) if w in _COUNTS} | {_RANKS[w] for w in re.findall(r"[a-z]+", low) if w in _RANKS}
            | {int(d) for d in re.findall(r"(?<![\d.,])(\d)(?=-[a-z])", low)} | {f"{d}th" for d in re.findall(r"(?<![\d.,])(\d)(?=(?:st|nd|rd|th)\b)", low)})


def _apart(a, b):
    return bool(a and b and not a & b)


_THAN = re.compile(r"\W*(?:points?\s+)?(?:[a-z]+\s+)?(?:higher|lower|more|fewer|less|greater|larger|smaller|older|younger)\b(?!\s+than\s+\d)", re.I)


def _a_change(beside):
    """"grew by 12%", "growth: 12%", "12% higher than"; "fell to 2.1%" gives a level."""
    return bool(_THAN.match(beside[1]) and not _BOUNDED.match(beside[1])) or not _A_LEVEL.search(beside[0]) and bool(_CHANGED.search(beside[0]) or _CHANGED.search(beside[1]))


def _clash(claim, row, whole_claim, whole_row):
    """The source speaks of something else than the claim: of another year, month, period or age group, of two bedrooms and
    not one, of a plan, or of the opposite. claim and row: the words (before, after) the figure."""
    c, r = " | ".join(claim), " | ".join(row)
    return (_other_years(_years(whole_claim), _years(whole_row)) or _a_change(claim) != _a_change(row)
            or any(_apart({p.lower()[:3] for p in _PARTS.findall(x)}, {p.lower()[:3] for p in _PARTS.findall(y)})
                   or _apart(set(_AGES.findall(x)), set(_AGES.findall(y))) for x, y in ((c, r), (whole_claim, whole_row)))
            or _apart({i for i, p in enumerate(_PERIODS) if p.search(c)}, {i for i, p in enumerate(_PERIODS) if p.search(r)})
            or _apart(_small(c), _small(r)) or bool(_PLANNED.search(c)) != bool(_PLANNED.search(r))
            or any(a.search(c) and not b.search(c) and b.search(r) and not a.search(r) or b.search(c) and not a.search(c) and
                   a.search(r) and not b.search(r) for a, b in _OPPOSITES)
            or bool(_NOT.search(c)) != bool(_NOT.search(r)))


@dataclass
class Row:
    """One line of a source that is a name with its figures: a row of a table."""
    page: int
    line: int
    label: str
    figures: list
    text: str


_NAME_ROW = re.compile(r"(?:(?:[A-Z][\w.'’-]*|of|the|and|&|in)[\s,]+)+$")
_GAP = re.compile(r"(?:\s{2,}|\t|[:|])[\s$€£¥(~<>=-]*$")


def _row(page, line, text, figures):
    """The line as a row of a table, or None: a label set apart from its figures, or a name, and after it figures only."""
    figs = [m for m in figures if not is_year(m)]
    if not figs or " | " in text and "=" in text:
        return None
    at = figs[0].start + len(text[figs[0].start:]) - len(text[figs[0].start:].lstrip())
    label, rest = text[:at], ""
    for m in figures:
        if m.start >= at:
            rest, at = rest + text[at:m.start], m.end
    if re.search(r"[A-Za-z]{2,}", rest + text[at:]) or not re.search(r"[A-Za-z]{2,}", label) or not (
            _GAP.search(label) or _NAME_ROW.match(label.strip() + " ")):
        return None
    return Row(page, line, " ".join(label.strip(" \t:|$€£¥(~<>=-").split()), figs, text)


def _rows(source):
    """(page -> its rows, page -> its years), read once for each source."""
    if source.rows is None:
        rows = {}
        for p, k, ln in source.all_lines():
            r = _row(p, k, ln, source.numbers(ln))
            if r:
                rows.setdefault(p, []).append(r)
        source.rows = rows
    return source.rows


def _page(source, page):
    """(the words of a page, its years), read once."""
    if ("words", page) not in source.said:
        text = source.pages[page - 1]
        source.said["words", page] = _all_stems(text), _years(text)
    return source.said["words", page]



_BEFORE_A_FIGURE = set("just nearly about around almost over under above below more less fewer up at some roughly only approximately "
                        "much higher lower greater larger smaller slightly well far compared".split())


# ---------- the sentences of a source that stand on their own ----------
#
# The claim's own words decide nothing when what stands before them can change what they say: "no more than" at the foot of
# the page before, or "The plan assumes that:" above a list. So a source is read in order, one piece after another (a
# paragraph, a point of a list, a caption, a label). A piece that breaks off or introduces something holds for what comes
# after it, whatever stands between the two, and a sentence counts only when nothing holds for it.

# the sign of a point: "• ", "- ", "4. ", "(iv) ", "2.1 The"
_POINT = re.compile(r"\s*(?:[\u2022\u25cf\u25cb\u25e6\u25aa\u2023\u2219\u00b7\u25a0\u25a1\u27a2\u2713\uf0b7\uf0a7]|[^\w\s\"'\u2018\u2019\u201c\u201d(\[$\u20ac\u00a3\u00a5\u00a9\u00ae~<>=+&#@]\s|"
                    r"\(?(?:\d{1,3}(?:\.\d{1,2})*|[a-z]|[ivx]{1,5}|[IVX]{1,5}|[A-Z])[.)]\s|\d{1,3}(?:\.\d{1,2})+\s+(?=[A-Z])|o\s+(?=[A-Z]))")
# what stands beside the running text: a caption, a note, the source of a table, the description of a web page
_BESIDE_TEXT = re.compile(r"\s*(?:(?i:table|figure|fig\.|chart|box|map|exhibit|photo|graph)\s+[A-Z]?[\d.]+\w?\s*(?:[:.|\u2013-]|$|(?=[A-Z]))|(?:Notes?|Sources?|Photos?|Pictures?|Credits?)\b|[\u00a9\u00ae]|"
                          rf"[*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079]|[a-z]\s?(?=(?:The|This|These|An?|In|For|From|Not|All|Some|As|See|Data|Based|Includ\w+|Exclud\w+|Figures?)\b)|\d{{1,3}}\s+(?!{MONTH}\b)(?=[\"(\u201c]?[A-Z])|(?:citation_\w+|author|article:published_time|description|og:title|dc\.\w+):\s)")
_WIDE_GAP = re.compile(r"(?<=\S)(?: {3,}|[^\S\n]*\t\s*)(?=\S)")
_NEW_LINE = re.compile("\x1f[\"(\u201c]?[A-Z\\d]")                       # inside a piece, where \x1f ends a line
# a sentence's own end, with the number of a note: "early.", "early. 14", "early.12", "early.[12]"
_ENDS = re.compile(r"(?:(?<!\.)(?<!\.\s)[.!][\"')\]\u201d\u2019]*(?:\s\[?\d{1,4}\b[\d,\u2013-]{0,12}\]?|\[\d{1,3}[\d,\u2013-]*\])?|(?<![\d.])\.[\"')\]\u201d\u2019]*\d{1,3})$")
_ABBREVIATED = re.compile(r"(?:\b[^\W\d_]|\b(?:ca|etc|resp|viz|dpt|tel))\.$", re.I)          # "9 a.m.", "ca."
# words that no label starts or ends with: "The town of", "nearly"
_IN_A_SENTENCE = STOP | _COMMON | _BEFORE_A_FIGURE | set("""across against another apart aside barely barring besides beyond below contrary estimated except excluding few first further
    hardly including instead last like maybe minus near nobody none nor north nothing off old onto other plus regardless remaining said saint san santa say says several south st through towards
    unless unlike upon via west east whether without how why""".split())
_POINTS_ON = re.compile(r"\b(?:the following|as follows)\b", re.I)
_POINTS_ON_SHORTLY = re.compile(r"\b(?:the following|as follows|these|below)\b", re.I)
# a heading or a broken line under which a statement is no plain fact: "High scenario", "Myths about the homes", "The mayor doubts"
_NOT_PLAIN = re.compile(r"\b(?:aims?\b|alleg|alternativ|answer|argu|assum|belie|best case|case \d|claim|confirm|contrary|correct(?:ion|ed)|den(?:y|ie)|disagree|"
                        r"disput|doubt|draft|dream|error|estimat|example|exercise|expect|false|fear|ficti|forecast|goal|guess|hop(?:e[ds]?|ing)\b|hypothe|"
                        r"if\b|illustrat|imagin|incorrect|insist|jokes?\b|lies?\b|mistak|myth|objecti|opposite|option|plan(?:s|ned|ning)?\b|pledg|possib|"
                        r"potential|predict|pretend|project(?:ed|ion)|promis|propos|question|quiz|refut|reject|rumou?r|sample|satir|scenario|simulat|"
                        r"statement|suggest|suppos|suspect|target|think|thought|unconfirm|untrue|variant|vision|warn|wish|worst|wrong|20[3-9]\d\b|"
                        r"revis|supersed|retract|prelimin|provision|outdat|obsolete|out of date|hoax|misinform|withdr[ae]w|restat|amended|overstat|understat|inflated|exaggerat)", re.I)


@dataclass
class _Piece:
    page: int
    says: list                # its sentences, each with whether what stands right before it is finished (None: not known) and whether it starts a line
    kind: str                 # "text", "point", "beside", "label" or "picture"
    ends: str = ""            # "." when it is finished, ":" or "?", or "" when it breaks off
    introduces: bool = False  # it says something about what comes after it: "The plan assumes that:"
    doubts: bool = False      # what it introduces may not be so: "These statements are false:"
    long: bool = False        # three sentences or more, one after the other in a line
    torn: bool = False        # its last line runs into the text beside it
    glued: bool = False       # one of its last lines starts like a sentence of its own, below one that isn't finished


def _has_verb(s):
    return any(r.search(" " + s) for r in (_VERB, _STATES, _ANY_VERB, _SAYS))


def _casts_doubt(s):
    """True for a short sentence or heading that says of others that they may not be so: "The opposite is true.", "Three myths"."""
    return len(s.split()) <= 8 and bool(_NOT_PLAIN.search(s) or _NOT_SO.search(s))


def _ending(s):
    end = _ENDS.search(s[-80:])
    if end:
        before = s[-80:][:end.start() + 1]
        return "" if any(r.search(before) for r in (_SHORT_FORM, _INITIAL, _NUMBERED, _ABBREVIATED)) else "."
    return s[-1:] if s[-1:] in (":", "?") else ""


def _is_label(lines):
    """True for a heading, a running header, a page number or the words of a chart: no half of a sentence."""
    text, word = " ".join(lines), r"[^\W\d_][\w'\u2019-]*"
    found = re.findall(word, text)
    for ln in lines:
        last = re.findall(word, ln)[-1:]
        if last and (last[0].lower() in _IN_A_SENTENCE or last[0].endswith("ly")) or re.search(r"[,;:\u2013\u2014-]$|[a-z]\.$|\bto [a-z]+$", ln):
            return False
    return not found or not _has_verb(text) and sum(w.islower() and len(w) > 2 for w in found) < 0.3 * len(found) or (
        len(found) <= 12 and text.lstrip("\"'(\u201c 0123456789.")[:1].isupper() and found[0].lower() not in _IN_A_SENTENCE and not _has_verb(text))


def _piece(page, lines):
    r"""One piece of a text, or None when it has no words. \x1f stands for the end of a line and \x1e for a wide gap in it."""
    text = "\n".join(_WIDE_GAP.sub("\x1e", ln.strip()) for ln in lines)
    text = re.sub(r"(?<=\d)-\s*\n\s*(?=[^\W\d_])", "-", text)           # as in textmatch.in_one_line
    text = re.sub(r"-\s*\n\s*(?=[^\W\d_])", "", text)
    text = re.sub(r"[^\S\x1e\x1f]+", " ", re.sub(r"[^\S\x1e]*\n\s*", "\x1f", text.strip()))
    flat = re.sub("[\x1e\x1f]", " ", text)
    spans = [(b - len(flat[a:b].lstrip()), b) for a, b in _spans(flat) if re.search(r"\w", flat[a:b])]
    if not spans:
        return None
    says, introduced, at, marks = [], False, 0, dict.fromkeys("\"\u201c\u201d()", 0)
    # a heading can stand right above the text, in the same box of a PDF: "High scenario\nAshby has ..."
    breaks = [m.start() for m in re.finditer("\x1f", text)]
    rows, capital = [m.span() for m in re.finditer("[^\x1f]+", text)], re.compile(r"\W{0,9}[A-Z\d]")
    under = next((b for (a, b), (c, _) in zip(rows, rows[1:]) if capital.match(text, c) and (not a or _ending(flat[max(0, a - 99):a].rstrip()) == ".") and _casts_doubt(text[a:b])), None)
    for i, (a, b) in enumerate(spans):
        introduced = introduced or under is not None and a >= under
        marks = {x: n + flat.count(x, at, a) for x, n in marks.items()}
        k, at = bisect_left(breaks, a), a                               # where its line starts, and the line before
        line = breaks[k - 1] + 1 if k else 0
        above = text[breaks[k - 2] + 1 if k > 1 else 0:line]
        sentence, starts = flat[a:b].strip(), not text[line:a].strip()
        if introduced or re.search(r"(?:[:?\u2022\u2026]|\.\s?\.)$", flat[max(0, a - 9):a].rstrip()) or marks['"'] % 2 or marks["\u201c"] > marks["\u201d"] or marks["("] > marks[")"]:
            known = False                                               # after "He said that ...", inside a quotation or a bracket
        elif sentence[0] in "\"\u201c'\u2018" or text[a - 1:a] == "\x1e" or starts and ("\x1e" in above or i and _NEW_LINE.search(text[spans[i - 1][0]:a].strip("\x1e\x1f "))):
            known = None                                                # somebody's words; or the line above may belong to other text
        else:
            known = True
        says.append((sentence, known, starts))
        introduced = introduced or _casts_doubt(sentence) or bool(_POINTS_ON.search(sentence) or re.search(r":\s+[\"(\u201c]?[A-Z]", sentence))
    if sum(starts for *_, starts in says) >= max(3, (text.count("\x1f") + 1) / 2):
        says = [(x, False, starts) for x, _, starts in says]            # most lines start with a sentence: each may be the point of a list
    end = len(says) - 1
    while end and says[end][2] and not _has_verb(says[end][0]):         # a line of other text at its end finishes nothing
        end -= 1
    final, ends, one = says[end][0], _ending(says[end][0]), len(says) == 1
    beside, in_lines = bool(_BESIDE_TEXT.match(lines[0])), [x.strip() for x in re.split("[\x1e\x1f]", text[spans[-1][0]:]) if x.strip()]
    if not re.search(r"[^\W\d_]", flat):
        kind = "label"
    elif _POINT.match(lines[0]):
        kind = "point"
    elif ends != "." and (beside or one) and _is_label(in_lines):
        kind = "label"
    else:
        kind = "beside" if beside or ends == "." and not any(_has_verb(x) for x, *_ in says) else "text"
    introduces = under is not None or ends == ":" or one and _casts_doubt(final) or kind == "label" and bool(_NOT_PLAIN.search(final) or _NOT_SO.search(final)) or ends in (".", "?") and bool(
        (_POINTS_ON_SHORTLY if len(says) < 3 else _POINTS_ON).search(final))
    long = ends == "." and len(says) > 2 and any(not re.search("[\x1e\x1f]", text[b:c]) for (_, b), (c, _) in zip(spans, spans[1:]))
    starts = list(_NEW_LINE.finditer(re.sub("\x1f\\W*\\d{1,4}\\W*$", "", text)))[-3:]
    return _Piece(page, says, kind, ends, introduces, introduces and bool(_NOT_PLAIN.search(final) or _NOT_SO.search(final)), long,
                  "\x1e" in text[text.rfind("\x1f") + 1:], any(_ending(flat[max(0, m.start() - 99):m.start()].rstrip()) != "." for m in starts))


def _pieces(source, columns):
    """The pieces of a source in reading order: of its lines or, for a PDF, of its text boxes."""
    out = []
    for page in range(1, len(source.pages) + 1):
        text, _, picture = ((source.by_column(page) if columns else source.pages[page - 1]) or "").partition(OCR_MARK)
        # a row of a table stands alone; "Before 9 a.m." and "Scenario 3" are read like one, but have one figure and no gap
        rows = set() if columns else {r.line for r in _rows(source).get(page, []) if len(r.figures) > 1 or _WIDE_GAP.search(r.text)}
        found = [[]]
        for i, ln in enumerate(text.splitlines(), 1):
            if source.web_page or i in rows or not ln.strip() or found[-1] and (_POINT.match(ln) or _BESIDE_TEXT.match(ln) or found[-1][-1].rstrip().endswith(":")):
                found.append([])
            if i not in rows or ln.rstrip().endswith(":"):
                found[-1].append(ln)
        read = [p for p in (_piece(page, lines) for lines in found if lines) if p]
        if read:
            read[-1].torn |= read[-1].glued                              # at the foot of a page that line may be a footer
        out += read or [_Piece(page, [], "picture")]                     # a page without words: what it says isn't known
        out += [replace(p, kind="picture") for p in (_piece(page, [ln]) for ln in picture.splitlines()) if p]
    return out


def _standing(pieces, web_page):
    """(page, sentence, whether it stands on its own, whether it was read from a picture) for each sentence. Whether it stands on
    its own is True, False, or None when that isn't known."""
    running = [p for p in pieces if p.kind == "text"]
    for i, three in enumerate(zip(running, running[1:], running[2:])):  # three short paragraphs in a row may be a list; a web page keeps no signs of one
        if all(len(p.says) <= 1 + web_page and p.ends == "." and not p.says[0][0][:1].islower() for p in three):
            for p in three[not i:]:                                     # what opens a text belongs to no sentence before it
                p.kind = "point"
    far, before = 99, []                                                # how many paragraphs stand between a piece and the next point
    for piece in reversed(pieces):
        before.append(far)
        far = 0 if piece.kind == "point" else far + (piece.kind == "text")
    half, waits = 0, False                                              # the page where a sentence broke off, and whether the text after it is still to come
    listed = signs = after = doubted = False                            # a list goes on; its points have signs; a paragraph stood after the last one; the list may not be so
    short, long = False, 0                                              # a list without signs: one point was short; long paragraphs in a row since
    done, sure = True, True                                             # whether the text before is finished, and whether that is certain
    for piece, points_follow in zip(pieces, reversed(before)):
        kind, last = piece.kind, len(piece.says) - 1
        small = bool(piece.says) and re.match(r"[a-z][\w'\u2019-]*[\s,;:)]", piece.says[0][0]) is not None
        if kind == "picture":                                           # only its lines with a figure are kept, so the one before may be missing
            yield from ((piece.page, x, bool(known) and i > 0 and (i < last or piece.ends == "."), True) for i, (x, known, _) in enumerate(piece.says))
            sure = sure and bool(piece.says)
            continue
        if kind == "point":
            listed, signs, after = True, True, False
        elif listed and signs and kind == "text" and done and points_follow > 1 and not small:
            listed, after = not after, True                             # the first paragraph after the last point may still belong to it
        for i, (sentence, known, starts) in enumerate(piece.says):
            if listed or half and kind == "beside" or i == last and piece.ends != "." or not i and small:
                known = False
            elif known and not i and half:                              # it may be the other half, unless the text has gone on since
                word = re.match(r"\W*([A-Z][a-z]*)\b", sentence)
                known = not waits and piece.page > half and word is not None and word[1].lower() in _STARTERS
            elif known and (not i and not sure or starts and half and waits):
                known = None                                            # a header can stand above the other half: "Homes of 2023."
            yield piece.page, sentence, known, False
        if kind == "label" or kind == "beside" and (half or listed):    # it finishes nothing
            listed, signs, doubted = (True, signs and listed, piece.doubts or listed and doubted) if piece.introduces and kind == "label" else (listed, signs, doubted)
            continue
        sure, done = not piece.torn, piece.ends == "."
        if half and done:
            half, waits = 0 if small and piece.page > half else half, False
        elif not done and piece.ends != ":" and not listed:
            half, waits = half if half and piece.ends == "?" else piece.page, True
        if listed and not signs and kind == "text" and done:            # it has ended when two long paragraphs follow on a short point
            short, long = short or not piece.long, long + 1 if piece.long else 0
            listed = doubted or not short or long < 2
        if piece.introduces:
            doubted = piece.doubts or listed and doubted
            if not listed:
                listed, signs, short, long = True, False, False, 0


def _alone(source):
    """[(page, sentence, whether it was read from a picture)]: the sentences of a source that stand on their own. For a PDF its
    text boxes tell, and its lines only object."""
    readings, found = [_pieces(source, False), _pieces(source, True)], {}
    if not any(p.says for p in readings[1]):
        readings.pop()
    for pieces in readings:
        said = list(_standing(pieces, source.web_page))
        for i, (page, sentence, known, picture) in enumerate(said):
            if known and (any(_casts_doubt(x[1]) for x in said[max(0, i - 3):i]) or any(_takes_back(x[1], sentence) for x in said[i + 1:i + 3])):
                known = None                                            # "This is a myth." can stand before it or after it
            found.setdefault((page, sentence, picture), set()).add(known if known is False or pieces is readings[-1] or picture else None)
    return [at for at, known in found.items() if True in known and False not in known]


def _same_kind(n, m):
    return n.points == m.points and n.percent == m.percent and n.minus == m.minus and (not n.currency or not m.currency or m.currency == n.currency)


_PLAIN = set("rate total number figure count percent percentage share value data amount level estimate pct est".split())
_SHOWN = set("table chart show shown give given list listed report reported record recorded counted found".split())


# who and where in general: a table about a county seldom says "residents", so these count only when a claim says nothing else
_WHO = set("county city town state region area district country resident people person adult".split())


_A_MONTH = re.compile(MONTH, re.I)



def _names(claim, source):
    first = re.match(r"\W*([A-Z][\w'’-]*)(,?)", claim)         # a capital at the start of a sentence makes no name
    no_name = first and (first[2] or first[1].lower() in _BEFORE_A_FIGURE or source.has_word(first[1].lower())) and first[1]
    return [a for a in anchors(claim) if a != no_name]


# a name with a number in it: "B20", "K-12"
_CODE_NAME = re.compile(r"(?<![\w/.-])[A-Z]{1,5}-?\d{1,4}(?![\w/])")


def _asks(n, claim, source):
    """(the words beside a figure of the claim, the names among them, the other words that say what it counts)."""
    beside = _beside(claim, n)
    names = [a for a in _names(claim, source) if _has(a, " ".join(beside))]
    content = {w for w in _stems(" ".join(beside)) - {_stem(a) for a in names} - _PLAIN if not _CHANGED.fullmatch(w) and not _A_MONTH.fullmatch(w)}
    content -= _BEFORE_A_FIGURE | _SHOWN
    return beside, names, content - _WHO or content


# A statement that leans on another one, or on a time it doesn't name: what "it", "we", "the same year", "last month" or
# "the town" is differs from text to text, so the same words prove nothing, wherever in the sentence they stand.
_TIMES = r"(?:years?|months?|weeks?|days?|quarters?|decades?|centur(?:y|ies)|seasons?|times?|meantime|periods?|springs?|summers?|autumns?|winters?|nights?|mornings?|terms?|hal(?:f|ves)|dates?|moment)"
_DATED_BY = r"(?:19|20)\d\d"
_DOES = rf"(?:{_STATES.pattern}|{_ANY_VERB.pattern}|\s(?:do|lives?|cooks?|works?|stood|went|came|got|gave|ran)\b)"
_SMALL_WORD = "|".join(sorted(STOP | _COMMON))
# a thing that nothing names: "the council", "the old plan", "the two new kitchens"; not "the town of Ashby"
_BARE = rf"\bthe(?:\s+(?!(?:{_SMALL_WORD.replace('|new|', '|')})\b)(?-i:[a-z])[\w-]*){{1,3}}?"
_BEGINS = r"(?:^\W*|[,;:]\s+|\b(?:and|but|while|whereas)\s+)"
_UNNAMED = (r"the\s+(?:town|city|county|country|state|village|region|area|district|province|island|company|firm|council|agency|department|ministry|authority|board|committee|group|programme?|project|plan|scheme|"
            r"bill|act|law|school|hospital|university|bank|government|sector|industry|market|team|cent(?:re|er)|office|charity|museum|library|mayor|minister|president|authors?|court|judge)")
_LEANS = re.compile("|".join((
    r"\b(?:it|its|itself|they|them|their|theirs|themselves|he|him|his|himself|she|hers?|herself|each other|one another|we|our|ours|us|my|mine|me)\b|(?-i:\bI\b(?!\.|\)|[-/]|\s(?:of|and)\b))",
    r"\b(?:this|these|aforementioned)\b|\bthose\b(?!\s+(?:who|whose|which|that)\b)|\bsuch\b(?!\s+as\b)|\bthe\s+(?:(?:very\s+)?same|former|latter|others?|following|rest|remainder|remaining)\b|\bsame\b|\banother\b|\bothers\b",
    # "that year", "after that", "closed that kitchen"; not "says that Ashby", "homes that were sold", "says that kitchens"
    r"^\W*that\b|\b(?:of|in|by|at|on|to|from|for|with|than|after|before|since|until|during|over|under|like|and|or|but|as|about|into|per)\s+that\b|[,;:(\d]\s*that\b|\bthat\s*(?:$|[.,;:)])",
    rf"\bthat\s+(?!(?:{_SMALL_WORD}|people|men|women|children|cost|need|live|work|use)\b)(?-i:[a-z])[\w-]*(?<!ed)(?:[^s\W]|[sui]s)\b",
    r"\bboth\b(?!.*\band\b)|\b(?:here|there)(?:in|of|by|to|with|under|from)?\b(?!(?<=\bthere)\s+(?:is|are|was|were|has|have|had|will|would|could|can|may|might)\b)|"
    r"(?-i:\b(?!(?:and|but|that|if|because|when|while|although|as|since|where|so|than|says?|said|shows?|found|year)\b)[a-z]+)\s+there\b|\b(?:as|see|shown|noted|described|mentioned|listed|given|the)\s+(?:above|below)\b|\bas\s+(?:mentioned|noted|shown|described|discussed|stated|explained|listed|seen|said)\b(?!\s+(?:in|by)\b)|\b(?:do|does|did|doing|done)\s+so\b",
    # the sentence before: "Ashby also has", "by contrast", "In total", "Which served 412 meals"
    r"\b(?:also|likewise|similarly|however|therefore|thus|hence|instead|conversely|respectively|nonetheless|nevertheless|moreover|furthermore|consequently|next|(?:by|in) (?:contrast|comparison)|as a (?:result|consequence)|in addition)\b|"
    r"\btoo\b(?=\W*$|,)|(?:^|,\s)\W*(?:in (?:total|all|sum)|all told|altogether|overall|together|combined)\b|^\W*(?:who|whose|whom|which|where)\b|"
    r"\bthe\s+(?:first|second|third|fourth|fifth|last|larger|smaller|bigger|higher|lower|older|newer|better)\s+(?:of\b|(?!(?:half|part)\b)[a-z])",
    # a time
    r"\b(?:then|now|still|already|yet|at last|all (?:year|month|week|day|spring|summer|autumn|winter)|today|tonight|yesterday|tomorrow|currently|recent(?:ly)?|lately|nowadays|presently|ago|earlier|later|previously|formerly|afterwards?|thereafter|subsequently|eventually|initially|originally|simultaneously|at first|in the interim|hitherto|meanwhile|no longer|(?:so|thus) far|to (?:date|come)|(?:until|up to) now|at present)\b",
    rf"\b(?:last|next|past|previous|prior|preceding|coming|current|following|latest)\s+(?:[\w-]+\s+){{0,2}}?{_TIMES}\b|^\W*(?:last|next)\b|\b(?:before|since|after|until)\W*$",
    rf"\b(?:year|month|week|day|quarter|phase|stage|round|wave|season|term)\s+(?:one|two|three|four|five|six|\d{{1,2}})\b|\bwithin\s+{_TIMES}\b|\b(?:in|over|within|after|during|for)\s+(?:(?:just|only|about|nearly|almost|(?:less|more|fewer) than|under|over)\s+)?(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|\d+|several|many|(?:a )?few)\s+{_TIMES}\b|"
    rf"\b(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|\d+|several|many|few)\s+{_TIMES}\s+(?:on|before|after|since)\b|"
    rf"\bthe\s+(?:(?:first|second|third|fourth|final|whole|entire|full|early|late)\s+)*{_TIMES}\b(?!\s+(?:of|to|from|between|ended|ending|{_DATED_BY})\b)",
    rf"^(?!.*\b{_DATED_BY}).*(?:(?-i:\b(?:{MONTH}|(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day)\b)|\b(?:in|by|since|during|until|over|last|of)\s+(?:(?:early|late|mid|the)[\s-]+)*(?:spring|summer|autumn|winter|fall)\b|(?-i:\b(?:Q[1-4]|H[12]|Christmas|Easter|Ramadan|Thanksgiving|New Year)\b)|\bholidays\b)",
    # a part of what was counted before: "412 were sold", "Each has 412 seats", "412 more homes"
    rf"{_BEGINS}(?:each|either|neither|all|none|some|many|most|several|few|one|two|three|four|five){_DOES}",
    rf"{_BEGINS}(?:(?:about|around|nearly|almost|over|only|just|some|(?:more|fewer|less) than|at least|as (?:many|few) as|up to|a total of)\s+)?(?!{_DATED_BY}\b)[$\u20ac\u00a3]?\d[\d,.]*\s?(?:%|percent|per cent)?"
    rf"(?:{_DOES}|\s(?:in|at|from|near|on|for|by|who|that|which)\b)|\b(?:in|at|near|from)\s+(?!(?:figure|table|chart|box|map)\b)(?-i:[A-Z]\w+|{_DATED_BY})\s+\d[\d,.]*\s?(?:%|percent|per cent)?{_DOES}",
    r"\d\s+(?:(?:more|others)\b(?!.*\bthan\b)|further|additional|extra|(?:fewer|less)\b(?=\W*$|[,;]))\b|\b(?:further|additional|extra)\s+(?:\w+\s+)?[$\u20ac\u00a3]?\d",
    # "the council", "The measure stood at 31.7%", "at the event in 2023"
    rf"{_BARE}(?=\W*$|[.,;:)]|\s+[$\u20ac\u00a3]?\d|(?:\s+in\s+{_DATED_BY},?)?{_DOES}|\s+(?:in|since|by|until|from)\s+{_DATED_BY})|\bthe\s+(?:past|future|two|three|four|five|six|seven|eight|nine|ten)\b",
    rf"\b(?:{_UNNAMED})\b(?=\s(?:{_SMALL_WORD})\b)(?!\s+(?:of\b|(?:in|at|near|on|from|for)\s+(?-i:[A-Z])))",
    r"\b(?:respondents?|participants?|interviewees?|survey(?:ed)?|sampled?|study|studies|report|margin of error|response rate)\b")), re.I | re.S)
_TOKEN = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*|\d+(?:[.,]\d+)*|[^\w\s.,;:!'\"()\[\]\u2018\u201c\u201d*\u2020\u2021]")


_A_FEW = re.compile(r"\s+(?:few|little|lot|number)\b")


def _in_order(text):
    """The words, signs and figures of a statement, one after the other, without what print does to them and without articles,
    but with the "a" inside a sentence, which can be a name: "vitamin a". A figure: (its value, its unit, its currency, a
    minus, whether it stands alone in brackets, as a loss does)."""
    text, out, at = text.replace("\u2019", "'").strip(), [], 0
    for n in find_numbers(text) + [None]:
        for m in _TOKEN.finditer(text, at, n.start if n else len(text)):
            w = m.group()
            if at and m.start() == at and w[0].isalpha():
                out.append("+" + w)                          # glued to the figure: "3a", "7.5m"
            elif w in ("the", "The", "an", "An") or w in ("a", "A") and not m.start() and not _A_FEW.match(text, m.end()):
                continue
            else:
                out.append("-" if w in "\u2010\u2011\u2012\u2013\u2014\u2212-" else "A " if w == "A" else w.lower())
        if n:
            unit = "%" if n.percent else "" if not n.points else "basis points" if "basis" in n.raw.lower() else "points"
            alone = bool(re.search(r"[(\[]\s*$", text[:n.start]) and re.match(r"\s*[)\]]", text[n.end:]))
            out.append((round(n.value, 6), unit, n.currency, n.minus, alone))
            at = n.end
    return out


def _figures(said):
    """Where the figures of a statement stand that can be wrong: all but the years."""
    return [i for i, w in enumerate(said) if isinstance(w, tuple) and not (1800 <= w[0] <= 2100 and w[0] == int(w[0]) and not any(w[1:]))]


def _without_figures(said):
    open_ = set(_figures(said))
    return tuple(None if i in open_ else w for i, w in enumerate(said))


def _alike(said, source):
    """[(statement, page, sentence, from a picture)]: what the source says in the same words, whatever its figures are. Read once
    for each source; only a short key of each sentence is kept, since a source can hold thousands of rows of figures."""
    if "in order" not in source.said:
        kept = {}
        for p, s, picture in _alone(source):
            if len(s) <= 1000:                               # a line of a data file can be as long as the file
                kept.setdefault(hash(_without_figures(_in_order(s))), []).append((p, s, picture))
        source.said["in order"] = kept
    words_ = _without_figures(said)
    there = [(_in_order(s), p, s, picture) for p, s, picture in source.said["in order"].get(hash(words_), [])]
    return [x for x in there if _without_figures(x[0]) == words_]


def _word_for_word(claim, source):
    """(page, sentence) when the source has the claim's own sentence: the same words and figures, all of them, in the same
    order. One word more or less can change what a figure counts, so anything else is for a reader."""
    ours = _in_order(claim)
    if len(ours) < 4 or _LEANS.search(claim) or claim.rstrip().endswith("?") or ours[0] == "there" and not _names(claim, source):
        return None
    return next(((p, s) for said, p, s, _ in _alike(ours, source) if said == ours), None)


def _another_figure(key, claim, source):
    """(the claim's figure, page, sentence, its figure) when the source has the claim's own sentence with one other figure. The
    sentence names what it is about, and the source gives the claim's figure nowhere. A picture may have been misread."""
    ours = _in_order(claim)
    if len(ours) < 4 or _LEANS.search(claim) or not _names(claim, source) or any(n.bound or n.hedged or n.also or n.span for n in key):
        return None
    alike = _alike(ours, source)
    for i in _figures(ours):
        figure = ours[i]
        there = [(said[i], p, s) for said, p, s, _ in alike if said[:i] + said[i + 1:] == ours[:i] + ours[i + 1:]]
        n = next((n for n in key if round(n.value, 6) == figure[0]), None)
        half = 10 ** (len(str(int(n.value))) - len(str(int(n.value)).rstrip("0"))) / 2 if n and n.value >= 10 and n.value == int(n.value) else 0
        if n and there and abs(n.value - there[0][0][0]) <= half and half > 1:
            return None                                      # a round figure may be a rounded one: 400 for 412
        if n and there and len({f for f, _, _ in there}) == 1 and there[0][0][1:] == figure[1:] and n.value / 2 <= there[0][0][0] <= n.value * 2 \
                and not any(picture for *_, picture in alike) and not any(n.same_as(m.value) for _, _, ln in source.all_lines() for m in source.numbers(ln)):
            other, p, s = there[0]
            m = next((m for m in source.numbers(s) if round(m.value, 6) == other[0]), None)
            if m and not m.same_as(n.value):
                return n, p, s, m
    return None


# a sentence that takes the one before it back: "That is false.", "In fact, the true figure is 300."
_DENIED = re.compile(rf"^\W*(?:no|not so|wrong|false|untrue|nonsense|or so|so says?|in (?:truth|fact|reality)|actually|however|but|yet|later|since then|instead|nevertheless)\b|^(?=.*\b(?:this|that|it|these|those|which|so|here|there|(?:the|true|real|actual) (?:figure|number|count|total|sum))\b)"
                     rf"(?=.*(?:{_NOT_PLAIN.pattern}|\b(?:no|not|never|nobody|without|hardly|withdrawn?|withdrew|true|real|actual|cut|lowered|raised|reduced|increased|updated|changed|replaced|dropped)\b|n['\u2019]t\b))", re.I | re.S)
# Words of a correction, and a figure that stands for the one before: "A recount found 380.", "It was 380.", "Correction: 380."
_CORRECTS = re.compile(r"\b(?:correct\w*|updat\w+|typos?|misprint\w*|recount\w*|audit\w*|(?:counted|entered) twice|double[- ]count\w*|nonsense|errat\w+|errors?|mistake\w*|"
                       r"should (?:be|read|say|have)|revis\w+|restat\w+|retract\w+|withdr\w+|fake\w*|bogus|fals\w+|fabricat\w+|invent(?:ed|ion)|made up|mis(?:count|read|stat|report)\w*|apolog\w+|wrong\w*|"
                       r"incorrect\w*|inaccura\w+|(?:over|under)(?:count|stat|estimat)\w*|admit\w*|(?:scratch|strike|make) that|ignore|disregard|sic|lied|disput\w+|den(?:y|ie[sd])|doubt\w*|sorry)\b", re.I)
_MAYBE_BACK = re.compile(r"\b(?:double|never|provisional|preliminary|estimates?|actual(?:ly)?|really|tally|hundred|thousand|million|billion|dozen)\b", re.I)
_A_FIGURE = r"[$\u20ac\u00a3]?(?!(?:19|20)\d\d(?![\d,%]))\d[\d,]*(?:\.\d+)?(?:\s?%)?"
_FOR_THE_ONE_BEFORE = re.compile(rf"(?<![\w.,/#-]){_A_FIGURE}(?=\W*$|[.;:!?)\]](?!\d)|,?\s+(?:after|in|by|from|on|for|since|at|when|following|instead|now|and|but|not|as|rather|according|once|if|to|or)\b)|"
                                 rf"^\W*(?:it|that|this|they|these|those|the\s+(?:figure|number|total|count|sum|true|real|actual|right))\b.*?(?<![\w.,/#-]){_A_FIGURE}", re.I | re.S)


def _counted(text):
    """The words behind the figures of a text: what it counts."""
    return {w for m in re.finditer(rf"(?<![\w.,/#-]){_A_FIGURE}((?:\s+[^\W\d_][\w'-]*){{1,3}})", text) for w in m[1].lower().split() if len(w) > 3}


def _takes_back(after, sentence):
    """True when one of the sentences after a sentence may take back or replace its figure."""
    if len(after) > 2000 or any(what.search(after) for what in (_CORRECTS, _MAYBE_BACK, _FOR_THE_ONE_BEFORE, _DENIED)):
        return True
    return bool(_counted(after) & _counted(sentence))          # "State records show 380 meals."


def _corrected(n, source):
    """True when a source speaks of a mistake near one of the places where it gives this figure."""
    return len(n.raw) > 1 and any(_CORRECTS.search(text, max(0, m.start() - 150), m.end() + 150)
                                  for text in source.pages for m in re.finditer(rf"(?<![\w.,]){re.escape(n.raw)}(?![\w])", text))


_NOT_SO = re.compile(r"\b(?:no|not|never|none|nor|without|neither|cannot|except|excluding|but)\b|n['\u2019]t\b", re.I)


def _on_another_row(n, claim, source):
    """(the row of the claim's name, the row the figure stands in) when the claim's figure was taken from the wrong row."""
    _, names, content = _asks(n, claim, source)
    here = [a for a in names if any(_has(a, r.label) for rows in _rows(source).values() for r in rows)]
    digits = re.sub(r"\D", "", n.raw)
    if len(here) != 1 or len(digits) < 3 + (len(names) > 1) or n.bound or n.hedged or n.also:
        return None
    name, found = here[0], None
    part = re.split(r"[,;:](?!\d)", claim[:n.start])[-1] + re.split(r"[,;:](?!\d)", claim[n.start:])[0]      # "Ashby has 412, more than Carver"
    names = [a for a in _names(claim, source) if _has(a, part)]
    if name not in names or _NOT_SO.search(claim) or len(key_figures(claim)) > 1:
        return None
    content = {w for w in _stems(claim) - _PLAIN - _BEFORE_A_FIGURE if not _CHANGED.fullmatch(w)}      # every word, not only those beside it
    thousands = [n.value / 1000, n.value * 1000, n.value / 1e6, n.value * 1e6]
    for p, k, ln in source.all_lines():
        if _has(name, ln) and any(n.same_as(m.value) for m in source.numbers(ln)):
            return None                                     # the source gives the name this figure somewhere
    for p, rows in _rows(source).items():
        own = [r for r in rows if _has(name, r.label)]
        if len(own) != 1 or source.is_ocr(p, own[0].line):
            continue
        mine, (page, years) = own[0], _page(source, p)
        if not re.search(rf"(?<!\w){re.escape(mine.label.strip(' .:*'))}(?!\w)", claim, re.I) or any(
                replace(n, value=v).same_as(m.value) for v in thousands for m in mine.figures):
            continue                                        # "East Ashby" is not Ashby; "125" in a table in thousands is 125,000
        alike = [r for r in rows if len(r.figures) == len(mine.figures) and r is not mine]
        taken = [r for r in alike if any(_same_kind(n, m) and m.decimals == n.decimals and m.value == n.value for m in r.figures)]
        if not taken or len(alike) < 1 or not _NAME_ROW.match(taken[0].label + " ") or _TOTAL.match(taken[0].label) \
                or not _NAME_ROW.match(mine.label + " ") or any(_stems(r.label) and _stems(r.label) <= _all_stems(claim) for r in alike) \
                or not any(_same_kind(n, m) and m.decimals == n.decimals for m in mine.figures) \
                or not content <= page or not all(_has(a, source.pages[p - 1]) for a in names + _CODE_NAME.findall(claim)) \
                or not all(_fits_a_year(y, years) for y in _years(claim)) or _clash(_beside(claim, n), ("", ""), claim, "") or source.is_ocr(p, taken[0].line):
            continue
        found = found or (mine, taken[0], name)
    return found


_TOTAL = re.compile(r"\W*(?:(?:grand|sub)[\s-]?)?(?:total|all|both|overall|combined|average|mean|sum|together)\b", re.I)
# the number of a law, a rule or a standard: "s 914C(2)", "S.B. 733", "ISO 99812"
_NUMBER_OF = re.compile(r"(?:\b(?:ss?|[Ss]ecs?\.?|[Ss]ections?|[Aa]rts?\.?|[Aa]rticles?|[Nn]o\.|[Rr]ules?|[Rr]egulations?|[A-Z]{2,6})|(?:\b[A-Z]\.)+)[\s-]?$")


# "(kitchens-2024.csv)", "(see rents.pdf, page 3)"
_FILE_CITED = re.compile(r"[(\[](?:(?:see|source|from):?\s+)?[\w.-]+\.(?:csv|tsv|txt|md|pdf|xlsx?|docx?|html?|json)"
                         r"(?:,?\s*(?:pp?|page|row|line|table|sheet|section)s?\b\.?\s*[\w.-]+)?\s*[)\]]", re.I)


def _looked_up(claim, source):
    """(the claim without its citation, its figures) when a rule can look for it in the source, or (None, [])."""
    if source.error or not source.pages or _FRACTION.search(claim.text) or _SPACED.search(claim.text):
        return None, []
    key = key_figures(claim.text)
    if all(_NUMBER_OF.search(claim.text[:n.start]) for n in key):
        return None, []                                      # also when it states no figure at all
    blank = lambda m: " " * len(m.group())                   # each figure stays at its place
    return _FILE_CITED.sub(blank, _CITE.sub(blank, claim.text)), key


def stands_in(claim, source):
    """True when a source has the claim's words in their order, with these figures or with others, wherever and however it says so."""
    says, key = _looked_up(claim, source)
    words = re.findall(r"\d[\d.,]*|[^\W\d_]+", says) if key else []
    says = re.compile(r"[\W_]+".join(r"\d[\d.,]*" if w[0].isdigit() else re.escape(w) for w in words), re.I)
    return len(words) > 3 and any(says.search(text) for text in source.pages)


def lookup(claim, source):
    """Looks for the claim's own sentence in the source. Matches: it stands there, word for word. Doesn't match: it stands
    there with another figure, which check_claim() only takes as a hint: both can be true, as with "ward 14" and "ward 12".
    Otherwise None."""
    says, key = _looked_up(claim, source)
    if not key:
        return None

    def evidence(p, text):
        ocr = any(source.is_ocr(q, k) for q, k, ln in source.all_lines() if q == p and ln.strip() and ln.strip() in text)
        return [{"source": source.id, "where": (f"page {p}" if len(source.pages) > 1 else "the page") + (", image (OCR)" if ocr else ""),
                 "quote": text.strip()}]
    same = _word_for_word(says, source)
    if same and (source.struck or len({tuple(said) for said, *_ in _alike(_in_order(says), source)}) > 1 or any(_corrected(n, source) for n in key)):
        return None                                          # the source says otherwise too, or may have struck it out
    if same:
        return _result("matches", evidence(*same), "The source says the same, word for word.")
    other = _another_figure(key, says, source)
    if other:
        n, p, text, m = other
        return _result("doesnt_match", evidence(p, text), f"The source gives {m.raw} here, not {n.raw}.")
    return None


def noticed(claim, source):
    """What a reader should look at first, or "": the claim's figure stands in another name's row of a table. Whether that
    table is about the same thing as the claim is not for a rule to settle, so this is never a result."""
    says, key = _looked_up(claim, source)
    for n in key:
        rows = _on_another_row(n, says, source)
        if rows:
            return f"The source's row for {rows[2]} doesn't show {n.raw}; {n.raw} is on another row."
    return ""
