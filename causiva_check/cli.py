"""causiva-check DOCUMENT [--source FILE_OR_URL ...] [--no-find-sources] [--ai anthropic|claude-cli] [-o record.json]
causiva-check mcp        start the MCP server (the same as causiva-check-mcp)

Exit codes: 0, the check is complete; 3, the AI account stopped answering part way and some claims were left."""
import argparse
import json
import sys
from collections import Counter

from . import judge
from .check import _pages_str, run

LABEL = {"matches": "Matches", "doesnt_match": "Doesn't match", "no_source_found": "No source found",
         "your_input": "Your input"}


def _pages(s):
    out = set()
    for part in s.split(","):
        a, _, b = part.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


def _cost(cost, model):
    """What the AI step cost, for the last line of a check; empty when no AI was used."""
    if cost:
        return "; AI cost " + (f"about ${cost:.2f} at list prices" if cost >= 0.01 else "under $0.01")
    u = judge.USAGE
    if u["calls"] and judge.cost_usd(model, 0, 0, 0, 0) is None:
        tokens_in = u["input_tokens"] + u["cache_write_tokens"] + u["cache_read_tokens"]
        return f"; AI used {tokens_in:,} tokens in, {u['output_tokens']:,} out (no price known for {model})"
    return ""


def _stopped(rec, why):
    """What to tell the reader when the AI account stopped answering part way."""
    left = [c for c in rec["not_checked"] if c.get("note") == why]
    pages = _pages_str({c["page"] for c in left}, 0)
    n = len(left)
    return (f"\nThe AI step stopped. {why}\n"
            f"{n} claim{'s were' if n != 1 else ' was'} left not checked; everything found before that is kept. "
            f"When the account works again, check what is left with --pages {pages} and a new -o file.")


def _serve():
    try:
        from .mcp_server import main as serve
    except ImportError:
        print("The MCP server needs the mcp package. Run: pip install 'causiva-check[mcp]'", file=sys.stderr)
        return 1
    return serve()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["mcp"]:
        return _serve()
    ap = argparse.ArgumentParser(prog="causiva-check", description="Check every number, quote and citation in a "
                                 "document against its sources, in the Causiva language v0.1.")
    ap.add_argument("document", help="the document to check (PDF, HTML or text)")
    ap.add_argument("-s", "--source", action="append", default=[], help="a source file or URL (repeat for more)")
    ap.add_argument("--ai", choices=["anthropic", "claude-cli"], help="also judge claims the exact rules can't decide "
                    "(recommended: anthropic)")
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
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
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
          + _cost(cost, a.model or judge.DEFAULT_MODEL), file=sys.stderr)
    why = rec["coverage"].get("ai_stopped")
    if why:
        print(_stopped(rec, why), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
