"""causiva-check DOCUMENT [--source FILE_OR_URL ...] [--no-find-sources] [--ai anthropic|claude-cli] [-o record.json]
causiva-check mcp        start the MCP server (the same as causiva-check-mcp)

Exit codes: 0, the check is complete; 1, the document couldn't be read; 2, an option can't be used, such as a place for
the record that can't be written; 3, the AI account stopped answering part way and some claims were left."""
import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

from . import judge
from .check import _pages_str, run
from .sources import Unreadable

LABEL = {"matches": "Matches", "doesnt_match": "Doesn't match", "no_source_found": "No source found",
         "your_input": "Your input"}


def _pages(s):
    """"3,5-7" as a set of page numbers; "7-5" is read as "5-7"."""
    out = set()
    for part in str(s).split(","):
        a, _, b = part.strip().partition("-")
        first, last = sorted((int(a), int(b or a)))
        out.update(range(first, last + 1))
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


def _make_place(out):
    """Makes the folder of the record and tries to write there; a file that was there keeps what it holds."""
    out.parent.mkdir(parents=True, exist_ok=True)
    new = not out.exists()
    out.open("a").close()
    if new:
        out.unlink()


def _save(out, data):
    """Writes the record beside its place first, so a file that was there is only replaced by a whole record."""
    out = out.resolve()
    if out.exists() and not out.is_file():          # such as /dev/stdout
        out.write_bytes(data)
        return
    part = out.with_name(out.name + ".part")
    try:
        part.write_bytes(data)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)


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
    if a.out:                           # said now, not when the check is done and its record has no place to go
        try:
            _make_place(Path(a.out))
        except OSError as e:
            ap.error(f"{a.out} can't be written: {e.strerror}")
    try:
        rec, cost = run(a.document, a.source, cache=a.cache, ai=a.ai, model=a.model, pages=a.pages,
                        find_sources=not a.no_find_sources)
    except Unreadable as e:
        print(e, file=sys.stderr)
        return 1
    data = (json.dumps(rec, indent=2, ensure_ascii=False) + "\n").encode("utf-8", errors="replace")    # half a letter as "?"
    try:
        if a.out:
            _save(Path(a.out), data)
    except OSError as e:
        print(f"{a.out} can't be written: {e.strerror}. The record is printed instead.", file=sys.stderr)
        a.out = None
    if not a.out:
        print(data.decode("utf-8"), end="")
    n = Counter(c["result"] for c in rec["claims"])
    summary = ", ".join(f"{LABEL[k]} {n[k]}" for k in LABEL if n[k]) or "no results"
    web = [s for s in rec["sources"] if s.get("kind") == "web"]
    bad = [s for s in web if "could not be read" in s.get("note", "")]
    if web and len(bad) == len(web):
        print(f"Warning: none of the {len(web)} web sources could be opened. Check your internet connection or "
              f"certificates; first error: {bad[0]['note'].split('could not be read: ')[-1][:160]}", file=sys.stderr)
    scanned = rec["coverage"].get("sentences_not_read")
    if scanned:
        one = len(scanned) == 1
        print(f"Warning: page{'' if one else 's'} {_pages_str(scanned, 0)} {'has' if one else 'have'} hardly any text outside "
              f"{'its' if one else 'their'} pictures (a scan, for example), and sentences in a picture are not read as claims.",
              file=sys.stderr)
    print(f"{len(rec['claims'])} checked ({summary}); {len(rec['not_checked'])} not checked"
          + _cost(cost, a.model or judge.DEFAULT_MODEL), file=sys.stderr)
    why = rec["coverage"].get("ai_stopped")
    if why:
        print(_stopped(rec, why), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
