# Causiva Check

Checks every number, quote and citation in a document against its sources, and labels each one in the [Causiva language](https://github.com/spanflux/causiva-spec) v0.1: **Matches**, **Doesn't match**, **No source found** or **Your input**, with the evidence&nbsp;behind&nbsp;it.

**Version 0.1.2**, December 22, 2026. To run the same check without installing anything, use [app.causiva.io](https://app.causiva.io) (the first check&nbsp;is&nbsp;free).

## How it decides

Two layers, and every result says which one&nbsp;reached&nbsp;it:

1. **Exact (no AI, no key).** Direct comparisons anyone can repeat: a figure found beside the same name in the cited source; a figure taken from the wrong row of a table; a percent change or average that doesn't follow from the figures stated next&nbsp;to&nbsp;it.
2. **Judged (optional AI).** For what rules can't decide, an AI model reads the claim and the most relevant passages of the sources and gives one of the four results. Its evidence quote is then checked word for word against the saved source; a result whose quote can't be found is dropped and the claim is listed as&nbsp;not&nbsp;checked.

Claims neither layer can back with evidence are listed as **not checked**, with the reason. Nothing&nbsp;is&nbsp;guessed.

## Use

```
pip install causiva-check
causiva-check report.pdf -s https://example.org/source.pdf -s data.json -o record.json
causiva-check report.pdf --pages 3-7 --ai anthropic
causiva-check report.pdf --ai claude-cli
```

`--ai anthropic` needs `pip install "causiva-check[ai]"` and `ANTHROPIC_API_KEY` set; `--ai claude-cli` uses Claude Code's command&nbsp;line&nbsp;instead.

Needs Python 3.10 or later. When they are installed, poppler (`pdftotext`) is used to read PDFs and tesseract to read printed figures&nbsp;in&nbsp;images.

The output is a check record (JSON) as defined in the spec. Copies of web sources are kept in `.causiva-cache/`, so every evidence quote can be checked&nbsp;again&nbsp;later.

The document is usually the only thing you need to give. The checker collects the web links it cites, from the text and from a PDF's clickable links (at most 30, skipping email and share links), opens them as sources and marks each one in the record with the note "found in the document", or "found in the document; could not be read: ..." when the site can't be opened. Sources you give with `-s` come first; add them for sources that aren't online. `--no-find-sources` turns&nbsp;this&nbsp;off.

Documents and sources stay on your computer. The checker requests only the URLs you give and the links the document cites. With AI on, the document's text (all of it when it fits, so the model can see the whole context) and the source passages for each claim go to the model you choose, under your&nbsp;own&nbsp;account.

## For AI agents: the MCP server

Install, then add it to&nbsp;Claude&nbsp;Code:

```
pip install "causiva-check[mcp]"
claude mcp add causiva -- causiva-check-mcp
```

For Claude Desktop or any other MCP client, add it to the client's&nbsp;MCP&nbsp;settings:

```json
{ "mcpServers": { "causiva": { "command": "causiva-check-mcp" } } }
```

Tools:

| Tool | What it does |
|---|---|
| `check_claim` | Checks one sentence with a figure, quote or citation against its sources and returns one result with its evidence. For an agent checking its own answer before it sends it. |
| `check_document` | Checks a whole document against its sources and returns a full check record. |
| `verify_quote` | Says whether a quote appears word for word in the source. |
| `find_passages` | The source passages most likely to settle a claim, so the agent's own model can judge it when the rules can't. |

It also offers the four results as a&nbsp;resource,&nbsp;`causiva://spec/results`.

The rules run inside the server with no AI and no key. To let the server use an AI model as well, set `CAUSIVA_AI=anthropic` (with `ANTHROPIC_API_KEY`) or `CAUSIVA_AI=claude-cli`. Copies of web sources are kept in `~/.cache/causiva-check` (`CAUSIVA_CACHE` to&nbsp;change&nbsp;it).

## Limits in v0.1

- **Accuracy.** On our fixed set of 42 known cases from real reports, v0.1 with the AI layer gives the right result on 35 (83%), leaves 6 not checked and gets 1 wrong: a claim with a known error that it called Matches. It raised no false alarms on the 11 claims that are correct. With the rules alone (no AI) it decides 5 of the 42, all of&nbsp;them&nbsp;right.
- **Images.** Charts, infographics and figures inside pictures are not read. Printed figures in images are read with OCR when tesseract is installed; figures it misreads are left not checked or can be wrong, so check those&nbsp;by&nbsp;hand.
- **Footnotes.** Footnote lines at the bottom of a page are sometimes taken as claims and then left&nbsp;not&nbsp;checked.
- **Sources.** Sites that refuse automated requests can't be opened. Save those pages and give them&nbsp;with&nbsp;`-s`.
- **Spreadsheets.** Excel files aren't read yet; CSV&nbsp;files&nbsp;are.

## Tests

```
python3 -m unittest discover -s tests
```

The MCP tests run when the `[mcp]` extra&nbsp;is&nbsp;installed.

Before every release, the checker runs against a fixed set of known cases, and it doesn't ship if accuracy drops or false alarms rise. The cases come from real reports, so the set itself&nbsp;isn't&nbsp;public.

## Questions and bugs

Open a GitHub issue, or write&nbsp;to&nbsp;hello@causiva.io.

## License

Apache 2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)). The Causiva language spec itself is under CC BY 4.0. Causiva is a product of&nbsp;Spanflux&nbsp;LLC.
