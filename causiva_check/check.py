"""Run a check: load the document and sources, find the claims, give each one a result, and write the check
record in the Causiva language v0.1."""
import hashlib
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .exact import arithmetic, lookup, noticed, stands_in
from .extract import MONTH, Claim, extract
from .judge import UNREAD, count_for_a_run, in_context
from .links import MAX_LINKS, URL, address, cites, find_links
from .sources import NO_TEXT, OCR_MARK, Source, Unreadable, load
from .tables import odd_figures
from .textmatch import find, norm


LAST = {}  # the last document read by run(); a program that runs checks side by side passes kept= to run() instead


def own_place(doc, claim):
    """A function that tells lookup() which lines of the document are the claim itself, so a figure is never
    matched against its own sentence."""
    page = doc.pages[claim.page - 1] if 0 < claim.page <= len(doc.pages) else ""
    needle = set(norm(claim.text).split())
    lines = page.splitlines()
    skip = set()
    for i, ln in enumerate(lines, 1):
        toks = set(norm(ln).split())
        if toks and len(toks & needle) >= max(2, int(0.5 * len(toks))):
            skip.add(i)
    return lambda p, ln_no: p == claim.page and ln_no in skip


def cites_unreadable(claim, sources):
    """The unreadable source a claim cites, when every source it names couldn't be opened; else None."""
    if not claim.cited:
        return None
    bad = [s for s in sources if s.error and cites(claim.cited, s)]
    if bad and not any(cites(claim.cited, s) for s in sources if not s.error):
        return bad[0]
    return None


def with_odd_rows(claims, doc, pages=None):
    """The claims, and after those of its page each table row whose figures don't fit the ones around it."""
    out = list(claims)
    for i, o in enumerate(odd_figures(doc), 1):
        if not pages or o.page in pages:
            at = next((k for k, c in enumerate(out) if c.page > o.page), len(out))
            out.insert(at, Claim(f"T{i:03d}", "number", o.text, o.page, odd=o))
    return out


FEW_WORDS = 20      # what a stamp, a heading and the page number on a scanned page come to, with figures counted as words


def only_pictures(doc, claims, pages):
    """Those of these pages that have a picture, hardly any text outside it and no claim, such as scans. What a picture says,
    read by OCR or by the AI, is searched for figures but never read as claims. Raises Unreadable when the rest of the pages
    has nothing to read either."""
    few = {p for p in pages if len(re.findall(r"\w+", doc.pages[p - 1].split(OCR_MARK)[0])) < FEW_WORDS}
    only = sorted(few & set(doc.picture_pages) - {c.page for c in claims})
    if only and not claims and len(few) == len(pages):
        which = "The report couldn't" if len(pages) == len(doc.pages) else "None of the pages asked for could"
        raise Unreadable(f"{which} be read: {NO_TEXT}")
    return only


# what a citation says after the name of a source: "p. 3", "table 2", "accessed 3 May 2024"
_WHERE = re.compile(rf"(?:\b(?:accessed|retrieved|viewed|visited|on|in|at|see|pages?|pp?|paras?|paragraphs?|rows?|lines?|tables?|figures?|sheets?|sections?|columns?|chapters?|{MONTH})\b|[\W\d_])*", re.I)


def _cites_only(cited, sources):
    """True when a citation names these sources and nothing that may be another work. An author and one year can stand before
    the name of a source: "(Ashby Council, 2023, kitchens.txt, p. 3)"."""
    for s in sources:
        cited = URL.sub(lambda m: "\0" if cites(m.group(), s) else m.group(), cited)
        for name in filter(None, (Path(s.file or "").name, s.title)):
            cited = cited.replace(name, "\0")
    parts = [p.split("\0") for p in re.split(r";|[)\]]\W*[(\[]|\s(?:and|&|plus|also|with)\s", cited) if re.search(r"[\w\0]", p)]
    return all(len(p) == 2 and _WHERE.fullmatch(p[1]) and not re.search(r"\.\w{2,4}\b|/|\[|(?:19|20)\d\d\D.*\d{4}", p[0]) for p in parts)


def _has_a_note(claim, doc):
    """True when a number or a sign stands right behind a claim in the document. It can be the mark of a note that names its source."""
    behind = re.compile(r"\W*".join(re.findall(r"\w", claim.text)) + r"(?:\W{0,4}\d{1,3}(?!\d)|\W{0,2}[*\u00b9\u00b2\u00b3\u2070-\u2079\u2020\u2021\u00a7]|\W{0,2}\[[a-z]\]|\W{0,3}(?:see )?(?:foot|end)?notes?\W{0,2}\d)")           # a word can be broken at a hyphen
    return any(behind.search(text or "") for text in (doc.pages[claim.page - 1], doc.by_column(claim.page)))


def _as_note(saw, sources):
    """What a rule saw, for the reader of a claim that is left open, with the place and the words it stands in."""
    if not saw:
        return ""
    e = saw["evidence"][0]
    name = next((s.title or s.url or Path(s.file or "").name for s in sources if s.id == e["source"]), "")
    quote = e["quote"] if len(e["quote"]) <= 300 else e["quote"][:300].rsplit(" ", 1)[0] + " \u2026"
    return saw["finding"] + (f" ({name}, {e['where']}: \u201c{quote}\u201d) " if name and e["source"] != "D" else " ")


def check_claim(claim, doc, sources, ai=None, model=None, stopped=None):
    """One claim -> (result dict or None, cost, note). sources excludes the document; it is added as "D".
    stopped: a list; the reason is added to it when the AI account won't answer any further claim either."""
    cost, note, ruled, hint = 0.0, "", None, None
    outside = [s for s in sources if s.kind != "document"]
    if claim.kind == "number" and not claim.odd:
        ruled = arithmetic(claim)
    if claim.kind == "number" and not claim.odd and not ruled:
        # digits inside a web address (id=30, /2023/08/) are not the claim's figures
        bare = replace(claim, text=URL.sub(" ", claim.text)) if URL.search(claim.text) else claim
        # Any source can confirm a claim, unless it cites none and another one gives another figure. That is a hint when all the sources
        # it cites agree on it, or the only one there is when it cites none: another edition says the same with last year's figure.
        found = [(s, lookup(bare, s)) for s in outside]
        # When it cites sources that were read, only those confirm it.
        read = [s for s in outside if claim.cited and not s.error and cites(claim.cited, s)] or outside
        same = [r for s, r in found if s in read and r and r["result"] == "matches"]
        asked = [(s, r) for s, r in found if (cites(claim.cited, s) if claim.cited else len(outside) == 1 and not s.found)]
        other = [r for _, r in (asked if claim.cited else found) if r and r["result"] != "matches"]
        if same and not other and not any(stands_in(bare, s) for s, r in found if not r):      # one that has it may take it back
            ruled = same[0]
        if other and not same and asked and len({r["finding"] if r else "" for _, r in asked}) == 1 and (
                _cites_only(claim.cited, [s for s, _ in asked]) if claim.cited else not _has_a_note(claim, doc)):
            hint = other[0]                        # never a result by rule; a source that is missing or says nothing may have the figure
    if ruled and not ai:
        return ruled, cost, note
    if ai:
        from .judge import DEFAULT_MODEL, AIStopped, JudgeError, judge
        try:
            r, cost, note = judge(claim, doc, [doc] + outside, backend=ai, model=model or DEFAULT_MODEL)
        except AIStopped as e:
            if stopped is not None:
                stopped.append(str(e))
            return ruled, e.cost, "" if ruled else f"{_as_note(hint, sources)}{e}"
        except JudgeError as e:
            return ruled, e.cost, "" if ruled else f"{_as_note(hint, sources)}AI step failed: {e}"
        # A source can take back on another page what it says in the same words, so a match by rule stands only when the AI, asked
        # about the same claim, sees one too. Figures of the claim that don't fit each other stand unless it says they do.
        saw = ruled or hint
        if r and saw and (r["result"] != "matches" if saw is ruled and ruled["result"] == "matches" else {r["result"], saw["result"]} == {"matches", "doesnt_match"}):
            said = re.sub(r"(?<=[^.!?\u2026])$", ".", (r.get("finding") or "").strip())
            return None, cost, f"undecided: {_as_note(saw, sources)}The AI step reads it differently{': ' + said if said else '.'} Check this one yourself."
        if ruled and ruled["result"] == "matches" and not r:
            return None, cost, note
        return (ruled, cost, "") if ruled else (r, cost, note)
    off = "no rule could decide; the AI step is off"
    seen = claim.odd.finding if claim.odd else _as_note(hint, sources).strip() if hint else next(filter(None, (noticed(bare, s) for s in outside if not s.found or cites(claim.cited, s))), "") if claim.kind == "number" else ""
    return None, cost, f"{seen} N{off[1:]}" if seen else off


def _pages_str(pages, n):
    if not pages:
        return f"1-{n}" if n else ""
    out, ps = [], sorted(pages)
    start = prev = ps[0]
    for p in ps[1:] + [None]:
        if p is not None and p == prev + 1:
            prev = p
            continue
        out.append(f"{start}-{prev}" if start != prev else str(start))
        if p is not None:
            start = prev = p
    return ",".join(out)


FOUND_TIMEOUT = 30   # seconds per link found in the document, so a dead site can't hold up the check


def found_sources(doc, document, given, cache, start):
    """The web links the document cites that aren't already among the given sources, opened in parallel and
    marked as found. Their ids follow the given ones (S<start>...)."""
    from concurrent.futures import ThreadPoolExecutor
    have, others = {address(s.url or "") for s in given}, {}
    links = [u for u in find_links(doc, document, others=others) if address(u) not in have]
    if not links:
        return []

    def opened(urls):
        with ThreadPoolExecutor(max_workers=8) as ex:
            return dict(zip(urls, ex.map(lambda u: load(u, "S0", cache / "web", kind="web", timeout=FOUND_TIMEOUT), urls)))
    first = opened(links)
    # Where the site says that it has no such page, the link may have been cut at the end of its line, or joined with too much.
    gone = [u for u in links if address(u) in others and re.search(r"\bError (?:404|410)\b", first[u].error)]
    second = opened([v for v in dict.fromkeys(v for u in gone for v in others[address(u)]) if address(v) not in have and v not in first][:MAX_LINKS])
    out = []
    for u in links:
        there = [second[v] for v in others.get(address(u), ()) if u in gone and v in second and not second[v].error]
        out += [s for s in there if s not in out]
        if len(there) < len(others.get(address(u), ())) or not there:
            out.append(first[u])
    for n, s in enumerate(out, start):
        s.id, s.found = f"S{n}", True
    return out


def run(document, source_specs, cache=".causiva-cache", ai=None, model=None, pages=None, title=None, workers=1,
        progress=None, find_sources=True, kept=None):
    """find_sources: also open the web links the document cites (on by default).
    kept: a dict that gets "doc", the document as it was read, and "usage", the AI use of this check alone."""
    used = count_for_a_run()
    cache = Path(cache)
    doc = load(str(document), "D", cache / "web", kind="document")
    doc.kind = "document"
    if doc.error:                       # never an empty check that looks like a clean one
        raise Unreadable(f"The report couldn't be read: {doc.error}")
    if pages:
        n, pages = len(doc.pages), {p for p in pages if 0 < p <= len(doc.pages)}
        if not pages:
            raise Unreadable(f"None of the pages asked for is in the report: it has {n} page{'s' if n != 1 else ''}.")
    claims = with_odd_rows(extract(doc, pages), doc, pages)
    scanned = only_pictures(doc, claims, pages or range(1, len(doc.pages) + 1))
    sources = [load(spec, f"S{i}", cache / "web") for i, spec in enumerate(source_specs, 1)]
    if find_sources:
        sources += found_sources(doc, document, sources, cache, len(sources) + 1)
    if pages:
        doc.picture_pages = [p for p in doc.picture_pages if p in pages]
    checked, not_checked, total = [], [], 0.0
    # A claim that cites only sources that couldn't be opened is not checked (spec section 5); no AI is spent on it.
    unread = {c.id: s for c in claims for s in [cites_unreadable(c, sources)] if s}
    for c in [c for c in claims if c.id in unread]:
        s = unread[c.id]
        not_checked.append({"id": c.id, "kind": c.kind, "text": c.text, "page": c.page, "reason": "source_unavailable",
                            "note": f"cites {s.url or Path(s.file).name}, which couldn't be read: {s.error}"})
    claims = [c for c in claims if c.id not in unread]
    # Every given source unreadable: undecided claims are "source_unavailable". Links found in the document don't
    # count here: one dead link shouldn't mark every claim; a claim citing it is handled above and below.
    given = [s for s in sources if not s.found]
    unavailable = all(s.error for s in given) if given else False
    stopped = []    # why the AI account stopped answering, if it did: the claims after that get the exact rules only

    def check_one(c):
        off = bool(ai and stopped)
        r, cost, note = check_claim(c, doc, sources, ai=None if off else ai, model=model, stopped=stopped)
        return r, cost, (stopped[0] if r is None and (off or note in stopped) else note)
    if progress:
        progress(0, len(claims))
    if workers > 1 and len(claims) > 1:
        from concurrent.futures import ThreadPoolExecutor
        done = [0]

        def one(c):
            out = check_one(c)
            done[0] += 1
            if progress:
                progress(done[0], len(claims), out[0])
            return out
        # With the API, run claims one at a time until the first call has written the cached prompt (the whole
        # document), so the parallel calls after it read the cache instead of each writing it.
        first = []
        while ai == "anthropic" and not stopped and len(first) < len(claims) and not used["calls"]:
            first.append(one(claims[len(first)]))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            results = first + list(ex.map(in_context(one), claims[len(first):]))
    else:
        results = []
        for i, c in enumerate(claims, 1):
            results.append(check_one(c))
            if progress:
                progress(i, len(claims), results[-1][0])
    for c, (r, cost, note) in zip(claims, results):
        total += cost
        base = {"id": c.id, "kind": c.kind, "text": c.text, "page": c.page}
        if c.odd and (r["result"] != "doesnt_match" if r else note.startswith(("undecided", *UNREAD))):
            continue        # the AI found nothing wrong with this table row, and a table row states no claim
        if r:
            checked.append({**base, "cited": c.cited, **r})
        else:
            unread = unavailable and not c.odd or note.startswith(UNREAD)
            not_checked.append({**base, "reason": "source_unavailable" if unread else "undecided", "note": note})
    images = doc.images if doc.images != "not read" or all(t is None for t in doc.readings.values()) else "read by AI"
    missed = sorted(p for p, t in doc.readings.items() if t is None)
    rec = {
        "causiva": "0.1",
        "document": {"title": title or doc.title or Path(str(document)).name, "file": str(document),
                     "sha256": doc.sha256, "pages": len(doc.pages)},
        "sources": [{"id": "D", "kind": "document", "note": "the document itself"}] + [s.record() for s in sources],
        "claims": checked,
        "not_checked": not_checked,
        "coverage": {"pages": _pages_str(pages, len(doc.pages)), "kinds": ["number", "quote", "citation"], "found_by": "rule",
                     **({"images": images} if images else {}),
                     # what the AI read in the report's pictures: the saved copy its quotes are checked against
                     **({"pictures_read": {str(p): t for p, t in sorted(doc.readings.items()) if t}}
                        if any(doc.readings.values()) else {}),
                     **({"pictures_not_read": missed} if missed else {}),     # pages the AI couldn't read
                     **({"sentences_not_read": scanned} if scanned else {}),  # pages whose sentences are in a picture
                     **({"ai_stopped": stopped[0]} if stopped else {})},
        "checker": {"name": "causiva-check", "version": __version__, **({"models": [model or "claude-sonnet-5-5"]} if ai else {})},
        "created": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    LAST["doc"] = doc
    if kept is not None:
        kept.update(doc=doc, usage=used)
    return rec, total
