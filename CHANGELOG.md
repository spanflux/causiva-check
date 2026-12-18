# Changelog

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
