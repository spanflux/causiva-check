"""Totals of large data files. A claim such as "6,284 homes were added in Ashby County" can rest on a file with one
row for each of 100,000 city blocks: the figure is on no line of it, only in the sum of some rows. This adds the rows up
by each column that groups them, so the sums can be read like the lines of any other source."""
import csv
import re
from collections import Counter
from math import isfinite

MIN_ROWS = 200          # a shorter table can be read, and added up, as it is
MAX_GROUPS = 300        # a column with more different values than this names the rows, it doesn't group them
MAX_AMOUNTS = 30        # a file with more columns of figures than this is a table of statistics, not of amounts
MAX_LINES = 700

_CODE = re.compile(r"\b(?:code|ids?|fips|geo ?ids?|zip|postcode|tract|block|number|no|num|key|phone|lat|latitude|lon|long|longitude)\b", re.I)
# a column with such a name holds codes or labels even when they are written as figures: "County 45", "Month 3"
_LABEL = re.compile(r"^(?:\w+ )?(?:state|county|region|district|division|area|place|city|town|township|ward|precinct|school|"
                    r"department|agency|group|category|type|class|level|grade|month|quarter|week|day|date)$", re.I)
_YEAR = re.compile(r"\b(?:year|yr|fy)\b", re.I)
_NOT_ADDED = re.compile(r"%|\b(?:rates?|percent\w*|pct|shares?|ratio|median|mean|average|avg|index|score|rank\w*|per|price|"
                        r"rent|min|max|minimum|maximum|age|estimate error|margin of error|moe)\b", re.I)
_MIXED = re.compile(r"\b(?:measure|variable|indicator|metric|statistic|series|line item|units?)\b", re.I)
# "Total", "All", "All wards" and "All Ages" stand for the whole; "All Saints" is a name and "All other wards" a part
_TOTAL_ROW = re.compile(
    r"\s*(?i:(?:grand\s+|sub-?\s*)?totals?\b|all\s*$)|\s*(?:All|ALL|all)\s+(?![Oo]ther|OTHER)(?:[a-z][a-z ]*$|(?i:ages|races|people|persons|"
    r"households|families|homes|units|areas|regions|counties|cities|towns|states|districts|wards|places|countries|schools|students|groups|types|"
    r"categories|classes|levels|sizes|rows|items|sectors|industries|occupations|sexes|genders|programs|programmes|services|sources|departments|"
    r"agencies|months|quarters|years)\s*$)")
_MISSING = re.compile(r"^(?:|[-–—.*]+|n/?a|nan|[+-]?inf(?:inity)?|null|none|\(?[a-z]\)?)$", re.I)


def _plain(name):
    """A column name as words: "median_rent" and "MedianRent" -> "median rent"."""
    return re.sub(r"[\W_]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)) + (" %" if "%" in name else "")


def _number(cell):
    """The cell's figure, or None. A comma that doesn't group thousands may be a decimal sign: "0,5" is no figure here."""
    cell = re.sub(r"[$\s]", "", cell)
    if re.fullmatch(r"\D*[1-9]\d{0,2}(?:,\d{3})+(?:\.\d*)?", cell):
        cell = cell.replace(",", "")
    try:
        n = float(cell)
    except ValueError:
        return None
    return n if isfinite(n) else None


def separator(lines, named):
    """The sign between the cells of a table, or None when the text is no table. named: the file is called a data file (.csv),
    so it is one, and the sign is the one that cuts most of its first lines into equally many cells. Any other text is a
    table only when that holds for every line, with three cells or more, and no comma or semicolon could be a part of a
    sentence or a figure."""
    head = [ln for ln in lines if ln.strip()][:20]
    best, most = "," if named else None, 0
    for sep in "|\t;,":
        rows = csv_rows(head, sep)
        width, fit = (Counter(len(r) for r in rows if len(r) > 1).most_common(1) or [(1, 0)])[0]
        sure = len(rows) > 2 and width > 2 and fit == len(rows) and not (sep in ";," and any(
            b[:1].isspace() or sep == "," and a[-1:].isdigit() and b[:1].isdigit() for r in rows for a, b in zip(r, r[1:])))
        if fit > most and (named or sure):
            best, most = sep, fit
    return best


def csv_rows(lines, sep=","):
    """The cells of each row. A quotation mark that opens a cell and never closes it is a part of the text: read as the
    format has it, everything up to the next one, or to the end of the file, would be one cell. The next one closes it only
    when the lines between them aren't rows of their own."""
    cell = re.compile(rf'(?:^|{re.escape(sep)})(?:"((?:[^"]|"")*)" *(?={re.escape(sep)}|$)|([^{re.escape(sep)}]*))')
    rows, at = [], 0
    while at < len(lines):
        start, reader = at, csv.reader((lines[i] + "\n" for i in range(at, len(lines))), delimiter=sep, strict=True)
        try:
            for row in reader:
                end, width = start + reader.line_num, len(rows[0] if rows else row)
                if end - at > 1 and len(cell.findall(lines[at])) == width and any(
                        len(cell.findall(ln)) == width for ln in lines[at + 1:end]):
                    raise csv.Error
                rows.append(row)
                at = end
        except csv.Error:
            rows.append([a.replace('""', '"') or b for a, b in cell.findall(lines[at])])
            at += 1
    return rows


def _table(text, named):
    """(column names, rows, separator) of a text file set out as a table, or None. Lines without a separator are notes."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    sep = separator(lines, named) if len(lines) > MIN_ROWS else None
    if not sep:
        return None
    names, *rows = ([c.strip() for c in r] for r in csv_rows(lines, sep))
    whole = [r for r in rows if len(r) == len(names)]
    if len(names) < 2 or not all(names) or any(_number(c) is not None for c in names) or len(set(names)) < len(names):
        return None
    notes = sum(len(r) == 1 for r in rows)
    return (names, whole, sep) if len(whole) + notes == len(rows) and notes <= 0.02 * len(rows) else None


def _amounts(values, sep):
    """The column's cells as numbers (None where a cell has no figure), or None when it doesn't hold amounts. Between
    semicolons "1,250" and "1.250" may be written with a decimal comma or point, so such a column isn't added up."""
    if sep == ";" and any(re.search(r",|\.\d{3}$", v) for v in values):
        return None
    out, seen = [], 0
    for v in values:
        n = _number(v)
        if n is None and not _MISSING.match(v) or re.match(r"0\d", v):     # words, or a code such as 045
            return None
        seen += n is not None
        out.append(n)
    return out if seen >= 0.5 * len(out) and any(out) else None


def _show(x):
    return f"{x:,.0f}" if abs(x - round(x)) < 1e-6 else f"{x:,.2f}"


def add_up(text, named=True):
    """The sums of a data file's rows, one line per group of rows, or None when there is nothing to add up."""
    table = _table(text, named)
    if not table:
        return None
    names, rows, sep = table
    rows = [r for r in rows if not any(_TOTAL_ROW.match(c) for c in r)]
    years, groups, amounts = [], [], []
    for i, name in enumerate(names):
        cells = [r[i] for r in rows]
        words, different = _plain(name), len(set(cells))
        whole_years = all(re.fullmatch(r"(?:19|20)\d\d", c) for c in cells)
        if whole_years or _YEAR.search(words):
            if different > 1:
                years.append(i)
            continue
        if different == 1:
            continue
        figures = None if _CODE.search(words) or _LABEL.search(words) else _amounts(cells, sep)
        if figures is None:
            if _MIXED.search(words) and not _CODE.search(words):
                return None             # one row counts people, the next counts dollars: a sum would mean nothing
            if 2 <= different <= MAX_GROUPS and len(rows) >= 3 * different:
                groups.append(i)
        elif not _NOT_ADDED.search(words):
            amounts.append((name, figures))
    if not amounts or len(amounts) > MAX_AMOUNTS or len(years) > 1:
        return None
    # a code and its name ("045" and "Ashby") are one way of grouping, shown together
    ways = []
    for i in groups:
        for way in ways:
            if len({(r[i], r[way[0]]) for r in rows}) == len({r[i] for r in rows}) == len({r[way[0]] for r in rows}):
                way.append(i)
                break
        else:
            ways.append([i])
    out = []
    for way in [[]] + ways:
        cols, sums = years + way, {}
        for n, r in enumerate(rows):
            s = sums.setdefault(tuple(r[i] for i in cols), [0, [0.0] * len(amounts), [0] * len(amounts)])
            s[0] += 1
            for k, (_, figures) in enumerate(amounts):
                if figures[n] is None:
                    s[2][k] += 1
                else:
                    s[1][k] += figures[n]
        if len(out) + len(sums) > MAX_LINES:
            continue
        for key, (count, total, missing) in sorted(sums.items()):
            label = ", ".join(f"{names[i]} {v}" for i, v in zip(cols, key)) or "All rows"
            out.append(" | ".join([label, f"{count:,} rows"] + [
                f"{name} {_show(t)}" + (f" ({m:,} rows have no figure)" if m else "")
                for (name, _), t, m in zip(amounts, total, missing)]))
    return "\n".join(out)
