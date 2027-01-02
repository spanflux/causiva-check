# Causiva Check

<!-- mcp-name: io.github.spanflux/causiva-check -->

Checks every number, quote and citation in a document against its sources, and labels each one in the [Causiva language](https://github.com/spanflux/causiva-spec) v0.1: **Matches**, **Doesn't match**, **No source found** or **Your input**, with the evidence&nbsp;behind&nbsp;it.

**Version 0.1.4**, January 2, 2027. To run the same check without installing anything, use [app.causiva.io](https://app.causiva.io) (the first check&nbsp;is&nbsp;free).

## How it decides

Two layers, and every result says which one&nbsp;reached&nbsp;it:

1. **Exact (no AI, no key).** Direct comparisons anyone can repeat. In a source, a rule looks for the claim's own sentence only. If it stands there word for word, the claim matches. If it stands there with another figure, that is a note for you and not a result, because both can be true: "Ward 14" in one sentence and "Ward 12" in the other. In the report itself, a rule finds a percent change that doesn't follow from the two figures stated with it; that claim doesn't match. One that does follow isn't a result, because it says nothing about a source yet. When a rule can't be sure, it doesn't decide, so most claims need the AI step or&nbsp;a&nbsp;reader. Without AI, a match says only that the sentence stands in the source. A rule sees a correction near it, but it can miss one that is put in other words further&nbsp;on.
2. **Judged (optional AI).** For what rules can't decide, an AI model reads the claim and the most relevant passages of the sources and gives one of the four results. Its evidence quote is then checked word for word against the saved source. The quote may skip words with "...", but only inside one sentence or one table row. A result whose quote can't be found is dropped and the claim is listed as not checked. The model is also asked about the few claims a rule has decided. A match by rule stands only when the model sees a match too; otherwise the claim is listed as not checked, with a note that gives both&nbsp;sides.

Claims neither layer can back with evidence are listed as **not checked**, with the reason. Nothing&nbsp;is&nbsp;guessed.

## Use

With the exact rules only (no AI,&nbsp;no&nbsp;key):

```
pip install causiva-check
causiva-check report.pdf -o record.json
causiva-check report.pdf -s https://example.org/source.pdf -s data.json -o record.json
```

With AI as well (recommended, because the rules alone decide&nbsp;few&nbsp;claims):

```
pip install "causiva-check[ai]"
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
causiva-check report.pdf --ai anthropic -o record.json
causiva-check report.pdf --ai anthropic --pages 3-7 -o pages-3-7.json
```

`--ai anthropic` is the option we recommend. It calls the Claude API under your own account and keeps the document's text and its short sources cached between claims, so each claim after the first costs less. At the end it says what the check cost, worked out from list prices; your bill is the exact figure. `--ai claude-cli` uses Claude Code's command&nbsp;line&nbsp;instead.

If the AI account stops answering part way (its spending limit is reached, it has no credit, or the sign-in is refused), the check says so and keeps every result it already has. The claims it didn't get to are listed as not checked with the reason, the record says so under `coverage.ai_stopped`, and the command ends with exit code 3. Run it again later with `--pages` for the&nbsp;pages&nbsp;it&nbsp;names.

Needs Python 3.10 or later. When poppler is installed, its `pdftotext` is used to read PDFs. Printed figures in images are read with OCR only when both tesseract and poppler&nbsp;are&nbsp;installed.

The output is a check record (JSON) as defined in the spec. Copies of web sources are kept in `.causiva-cache/`, so every evidence quote can be checked&nbsp;again&nbsp;later.

The document is usually the only thing you need to give. The checker collects the web links it cites, from the text and from a PDF's clickable links (at most 30, skipping email and share links), opens them as sources and marks each one in the record with the note "found in the document", or "found in the document; could not be read: ..." when the site can't be opened or its page has no text in it to read. Sources you give with `-s` come first; add them for sources that aren't online. `--no-find-sources` turns&nbsp;this&nbsp;off.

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
| `verify_quote` | Says whether a quote appears word for word in the source, on which page, and gives the source's own words. "..." may stand for words skipped inside one sentence or one table row. |
| `find_passages` | The source passages most likely to settle a claim, so the agent's own model can judge it when the rules can't. |

It also offers the four results as a&nbsp;resource,&nbsp;`causiva://spec/results`.

The rules run inside the server with no AI and no key. To let the server use an AI model as well, install `"causiva-check[ai,mcp]"` and set `CAUSIVA_AI=anthropic` (signed in as above), or set `CAUSIVA_AI=claude-cli`. Copies of web sources are kept in `~/.cache/causiva-check` (`CAUSIVA_CACHE` to&nbsp;change&nbsp;it).

## Limits in v0.1

- **Accuracy.** Our fixed set holds 42 known cases from real reports: 31 confirmed errors and 11 correct claims. A case counts as right only when the checker finds the claim in the report by itself and gives it the right result. In two runs on January 2, 2027, 0.1.4 got 38 of the 42 right each time, with no OCR installed and no false alarms. By the same count 0.1.3 gets 31 in each of its two runs: the 36 we published for it included 5 claims that it judged correctly but wouldn't have found in the report. Both runs missed the same two errors, because the web page they cite refuses automated visits, and one correct claim that is only a table row, which the checker doesn't list as a claim. Both runs also took one correct claim for the writer's own input. With the rules alone (no AI) it decides none of the 42. We used this set while building the checker, so expect somewhat lower results on reports it&nbsp;has&nbsp;never&nbsp;seen.
- **Images.** With `--ai anthropic`, the tables, charts and graphics that are pictures in your report are read by the AI model once, before its first question, so every claim can be compared with them. Those pages are sent to the model; reading them costs about one cent a page (our estimate). The evidence says "picture read by AI", so look at the page yourself before you act on it. Pictures in the other sources, and every picture when you use the rules alone or `--ai claude-cli`, are read only with OCR, when both tesseract and poppler are installed; figures it misreads are left not checked or can be wrong, so check those&nbsp;by&nbsp;hand.
- **Scanned pages.** Sentences in a picture are never read as claims, with OCR or without it. A report that is only a scan is an error (exit code 1). When only some pages are scans, the other pages are checked; the command and the record (`coverage.sentences_not_read`) name the pages that have a picture and hardly any text&nbsp;outside&nbsp;it.
- **Tables and labels.** A table that is text in the report is compared with itself and with the report's other tables: its totals, shares and changes, when most of its rows follow them. A row that doesn't fit, or that differs from another table, is a question and not a result, because a note or the row's name can explain it. The AI step looks at it and lists it only when it's wrong. Without AI it is listed as not checked, with the arithmetic. The other rows aren't listed, and neither is a table that shows no&nbsp;such&nbsp;pattern. Chart labels and short labels ("High schools: 512 students") aren't read as claims, and they aren't listed as not&nbsp;checked&nbsp;either.
- **What counts as a claim.** A sentence with a figure ("12%", "$2.4 million", "one in four", "doubled"), a quotation of three words or more, or a citation. A sentence isn't listed when its only number is a year, a single digit without a unit, or another number written as a word. A footnote that states something is read like the rest of the text; one that only names a publication isn't a claim, but its link is opened as a source. The checker doesn't yet follow a footnote's mark from a sentence to&nbsp;its&nbsp;note.
- **Sources.** Sites that refuse automated requests can't be opened. A page whose text is loaded by a script, or that shows a sign-in, a cookie question or a refusal instead of its text, is named in the record as a source that couldn't be read. Save those pages and give them&nbsp;with&nbsp;`-s`.
- **Spreadsheets.** Excel files aren't read yet; CSV files are. In a data file with 200 rows or more, the rows are also added up by each column that groups them, so the AI model can compare a figure for a whole county with the sum of&nbsp;its&nbsp;rows.

## Tests

```
python3 -m unittest discover -s tests
```

The MCP tests run when the `[mcp]` extra is installed, and the AI tests when `[ai]` is. They call no AI model and&nbsp;cost&nbsp;nothing.

Before every release, the checker runs against a fixed set of known cases, and it doesn't ship if accuracy drops or false alarms rise. The cases come from real reports, so the set itself&nbsp;isn't&nbsp;public.

## Questions and bugs

Open a GitHub issue, or write&nbsp;to&nbsp;hello@causiva.io.

## License

Apache 2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)). The Causiva language spec itself is under CC BY 4.0. Causiva is a product of&nbsp;Spanflux&nbsp;LLC.
