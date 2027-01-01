"""Find a passage in a source's text, allowing for line breaks, hyphenation and ligatures, so an evidence quote can
be checked word for word against the saved source. Adapted from the Causiva audit toolkit."""
import difflib
import re
import unicodedata


def norm(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("­", "").replace("‑", "-")
    s = re.sub(r"-\s*\n\s*(?=[^\W\d_])", "", s)      # a word split over two lines; never a label or year before a number
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def tokens(s):
    return re.findall(r"\w+|[%€$£¥]", norm(s))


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
