"""causiva-check DOCUMENT [--source FILE_OR_URL ...] [--no-find-sources] [--ai claude-cli|anthropic] [-o record.json]"""
import argparse
import json
import sys
from collections import Counter

from .check import run

LABEL = {"matches": "Matches", "doesnt_match": "Doesn't match", "no_source_found": "No source found",
         "your_input": "Your input"}


def _pages(s):
    out = set()
    for part in s.split(","):
        a, _, b = part.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="causiva-check", description="Check every number, quote and citation in a "
                                 "document against its sources, in the Causiva language v0.1.")
    ap.add_argument("document", help="the document to check (PDF, HTML or text)")
    ap.add_argument("-s", "--source", action="append", default=[], help="a source file or URL (repeat for more)")
    ap.add_argument("--ai", choices=["claude-cli", "anthropic"], help="also judge claims the exact rules can't decide")
    ap.add_argument("--model", help="the AI model (default claude-sonnet-5-5)")
    ap.add_argument("--pages", type=_pages, help="only these document pages, e.g. 3-7,12")
    ap.add_argument("--no-find-sources", action="store_true",
                    help="don't open the web links the document cites (only the sources given are used)")
    ap.add_argument("--cache", default=".causiva-cache", help="where copies of web sources are kept")
    ap.add_argument("-o", "--out", help="write the check record here (JSON); default: print it")
    a = ap.parse_args(argv)
    rec, cost = run(a.document, a.source, cache=a.cache, ai=a.ai, model=a.model, pages=a.pages,
                    find_sources=not a.no_find_sources)
    text = json.dumps(rec, indent=2, ensure_ascii=False)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(text + "\n")
    else:
        print(text)
    n = Counter(c["result"] for c in rec["claims"])
    summary = ", ".join(f"{LABEL[k]} {n[k]}" for k in LABEL if n[k]) or "no results"
    web = [s for s in rec["sources"] if s.get("kind") == "web"]
    bad = [s for s in web if "could not be read" in s.get("note", "")]
    if web and len(bad) == len(web):
        print(f"Warning: none of the {len(web)} web sources could be opened. Check your internet connection or "
              f"certificates; first error: {bad[0]['note'].split('could not be read: ')[-1][:160]}", file=sys.stderr)
    print(f"{len(rec['claims'])} checked ({summary}); {len(rec['not_checked'])} not checked"
          + (f"; AI cost ${cost:.2f}" if cost else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
