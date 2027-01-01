# Changelog

## 0.1.3, January 1, 2027

- When the AI account stops answering (its spending limit is reached, it has no credit, or the sign-in is refused), the
  check no longer crashes. It says why, keeps every result it already has, finishes the exact rules, lists the other
  claims as not checked with the reason, and ends with exit code 3. The record says so in `coverage.ai_stopped`.
- A passing AI error (a rate limit, a server error) now leaves one claim not checked instead of ending the check.
- A short sentence or bullet on a line of its own ("Revenue grew 40% in 2025.") is read as a claim. Before, a line with
  fewer than five words was taken for a chart label, so its figure was neither checked nor listed as not checked.
- A bullet that a PDF splits over two text boxes is read as one claim, not cut off in the middle or joined to the next.
- `--ai anthropic` now asks the model to think each claim through. Left alone, it answered most claims without thinking
  and got 27 of our 42 known cases right. With this change alone it got 34, 33 and 33 in three runs; with the pictures
  too (next point), 36 in each of two runs. There were no false alarms in any of them.
  A claim takes longer, about 10 seconds, and costs about one cent more (our estimate).
- `--ai anthropic` can read tables, charts and graphics that are pictures in the report you check. When a claim can't be
  settled without one, the model asks for that page, reads it, and answers again. What it read is kept in the record
  (`coverage.pictures_read`), its quotes are checked against that text, and the evidence says "picture read by AI".
- A correct quote is no longer refused when the line above it ends in a hyphen, such as a table row under a label
  split over two lines.
- `--ai anthropic` reports what the check cost, worked out from list prices. For a model whose price isn't known, it
  shows the tokens used instead.
- `--ai anthropic` is now the recommended AI option, and works with `ant auth login` as well as an API key. It needs
  version 2 of the `anthropic` package.
- `causiva-check mcp` starts the MCP server, so clients can run it from the MCP registry.

## 0.1.2, December 22, 2026

- A percent change is called Matches only when the figures as stated give it. Near misses, which may come from
  figures the writer rounded, are left not checked.
- The direction of a change is compared too, and a percentage that describes something else is left alone.

## 0.1.1, December 19, 2026

- Opens https sources on Python installs that ship without certificates (python.org Python on macOS), using the
  certifi bundle. In 0.1.0 every web source failed there.
- When no source at all can be opened, claims are listed as not checked (the source couldn't be opened), not as
  "No source found", and the command warns.
- An average is checked only when the text states one ("an average of", "averaged"), so footnotes that mention
  "the average household" are no longer read as a list of figures.

## 0.1.0, December 19, 2026

The first public release, following the [Causiva language v0.1](https://github.com/spanflux/causiva-spec).

- Checks every number, quote and citation in a PDF, web page or text file against its sources and gives each one of
  four results: Matches, Doesn't match, No source found or Your input, with its evidence. What it can't back with
  evidence is listed as not checked, with the reason.
- Two layers: exact rules with no AI and no key, then an optional AI model (Anthropic API or Claude Code's command
  line) for what the rules can't decide. Every AI evidence quote is checked word for word against the saved source.
- Reads reports as text blocks, so columns, side boxes and chart labels rarely mix into sentences.
- Finds the sources a document links to, so the document is usually the only thing you need to give.
- Writes a check record (JSON) as defined in the spec, and keeps copies of web sources so evidence can be checked
  again later.
- An MCP server for AI agents: `check_claim`, `check_document`, `verify_quote` and `find_passages`.
- Known limits are listed in the README.
