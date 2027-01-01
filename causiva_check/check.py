"""Run a check: load the document and sources, find the claims, give each one a result, and write the check
record in the Causiva language v0.1."""
import hashlib
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .exact import arithmetic, lookup
from .extract import Claim, extract
from .links import URL, find_links
from .sources import Source, load
from .textmatch import find, norm


LAST = {}  # the last document read by run(), for callers that show the report itself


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


def _named(source, cited):
    bare = source.url and source.url.split("://", 1)[-1].removeprefix("www.").rstrip("/")
    names = [x for x in (source.url, bare, source.file and Path(source.file).name, source.title) if x]
    return any(n in cited for n in names)


def cites_unreadable(claim, sources):
    """The unreadable source a claim cites, when every source it names couldn't be opened; else None."""
    if not claim.cited:
        return None
    bad = [s for s in sources if s.error and _named(s, claim.cited)]
    if bad and not any(_named(s, claim.cited) for s in sources if not s.error):
        return bad[0]
    return None


def check_claim(claim, doc, sources, ai=None, model=None, stopped=None):
    """One claim -> (result dict or None, cost, note). sources excludes the document; it is added as "D".
    stopped: a list; the reason is added to it when the AI account won't answer any further claim either."""
    cost, note = 0.0, ""
    if claim.kind == "number":
        r = arithmetic(claim)
        if r:
            return r, cost, note
    outside = [s for s in sources if s.kind != "document"]
    if claim.kind == "number":
        # digits inside a web address (id=30, /2023/08/) are not the claim's figures
        bare = replace(claim, text=URL.sub(" ", claim.text)) if URL.search(claim.text) else claim
        for s in outside:
            r = lookup(bare, s)
            # A link found in the document may be about something else: it can confirm a figure, but it only
            # contradicts one when the claim cites it.
            if r and (not s.found or r.get("result") == "matches" or _named(s, claim.cited or "")):
                return r, cost, note
    if ai:
        from .judge import DEFAULT_MODEL, AIStopped, JudgeError, judge
        try:
            r, cost, note = judge(claim, doc, [doc] + outside, backend=ai, model=model or DEFAULT_MODEL)
        except AIStopped as e:
            if stopped is not None:
                stopped.append(str(e))
            return None, e.cost, str(e)
        except JudgeError as e:
            return None, e.cost, f"AI step failed: {e}"
        return r, cost, note
    return None, cost, "no rule could decide; the AI step is off"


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
    have = {(s.url or "").rstrip("/").lower() for s in given}
    links = [u for u in find_links(doc, document) if u.rstrip("/").lower() not in have]
    if not links:
        return []
    with ThreadPoolExecutor(max_workers=8) as ex:
        out = list(ex.map(lambda iu: load(iu[1], f"S{start + iu[0]}", cache / "web", kind="web",
                                          timeout=FOUND_TIMEOUT), enumerate(links)))
    for s in out:
        s.found = True
    return out


def run(document, source_specs, cache=".causiva-cache", ai=None, model=None, pages=None, title=None, workers=1,
        progress=None, find_sources=True):
    """find_sources: also open the web links the document cites (on by default)."""
    cache = Path(cache)
    doc = load(str(document), "D", cache / "web", kind="document")
    doc.kind = "document"
    sources = [load(spec, f"S{i}", cache / "web") for i, spec in enumerate(source_specs, 1)]
    if find_sources:
        sources += found_sources(doc, document, sources, cache, len(sources) + 1)
    claims = extract(doc, pages)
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
        # Run claims one at a time until the first AI call has written the cached prompt (the whole document),
        # so the parallel calls after it read the cache instead of each writing it.
        from . import judge as _judge
        first, calls0 = [], _judge.USAGE["calls"]
        while ai and not stopped and len(first) < len(claims) and _judge.USAGE["calls"] == calls0:
            first.append(one(claims[len(first)]))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            results = first + list(ex.map(one, claims[len(first):]))
    else:
        results = []
        for i, c in enumerate(claims, 1):
            results.append(check_one(c))
            if progress:
                progress(i, len(claims), results[-1][0])
    for c, (r, cost, note) in zip(claims, results):
        total += cost
        base = {"id": c.id, "kind": c.kind, "text": c.text, "page": c.page}
        if r:
            checked.append({**base, "cited": c.cited, **r})
        else:
            not_checked.append({**base, "reason": "source_unavailable" if unavailable else "undecided", "note": note})
    # A claim whose cited source couldn't be opened is not checked (spec section 5), never "no source found".
    if any(s.error for s in sources):
        # When no source at all could be read, nothing was looked for, so no claim is "no source found".
        none_read = all(s.error for s in sources)
        keep = []
        for cl in checked:
            if cl.get("result") == "no_source_found" and cl.get("no_source_case") == "not_found" and (
                    cl.get("cited") or none_read):
                not_checked.append({"id": cl["id"], "kind": cl["kind"], "text": cl["text"], "page": cl["page"],
                                    "reason": "source_unavailable", "note": cl.get("finding") or ""})
            else:
                keep.append(cl)
        checked = keep
    rec = {
        "causiva": "0.1",
        "document": {"title": title or doc.title or Path(str(document)).name, "file": str(document),
                     "sha256": doc.sha256, "pages": len(doc.pages)},
        "sources": [{"id": "D", "kind": "document", "note": "the document itself"}] + [s.record() for s in sources],
        "claims": checked,
        "not_checked": not_checked,
        "coverage": {"pages": _pages_str(pages, len(doc.pages)), "kinds": ["number", "quote", "citation"], "found_by": "rule",
                     **({"images": doc.images} if doc.images else {}),
                     # what the AI read in the report's pictures: the saved copy its quotes are checked against
                     **({"pictures_read": {str(p): t for p, t in sorted(doc.readings.items()) if t}}
                        if any(doc.readings.values()) else {}),
                     **({"ai_stopped": stopped[0]} if stopped else {})},
        "checker": {"name": "causiva-check", "version": __version__, **({"models": [model or "claude-sonnet-5-5"]} if ai else {})},
        "created": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    LAST["doc"] = doc
    return rec, total
