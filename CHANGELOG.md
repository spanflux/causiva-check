# Changelog

## 0.1.4, January 2, 2027

Finds more:

- Tables in the report are checked against themselves and against each other: a total that isn't the sum of its parts, a
  share or a change that doesn't fit its row, a column that another table splits up differently. A rule counts only when
  most rows of the table follow it. The row that doesn't is put to the AI step with the arithmetic (ids `T001`, `T002`,
  ...), because a note or the row's name can explain it. Without AI it is listed as not checked.
- With `--ai anthropic`, every table, chart and graphic that is a picture in the report is read once, before the first
  question, so each claim can be compared with them. Before, a picture was read only when the model asked for its page,
  and it didn't always ask. Reading costs about one cent a page (our estimate).
- A right number that is said to stand for something else, such as another group or another kind of product, is
  "Doesn't match". Before, it could pass as loose wording or as the writer's own input.
- The rows of a large data file are added up by each column that groups them, so a figure for a whole county can be
  compared with the sum of its rows.
- "The same report stressed ..." is checked against the work cited just before it.

Reads the report better:

- A sentence that runs over the end of a page is read as one claim. Short bullets and paragraphs without a full stop,
  numbered lists, sentences that start with a figure, and the chapters after a reference list are read too. Before, they
  could be cut, joined to the next sentence or left out.
- "One in four", "two-thirds of", "doubled" and percentage points count as figures. Works cited after "et al.",
  organisations cited with a year, and page numbers in citations are found. A quotation of two sentences is checked as one.
- Titles with a year, contents lines, entries of reference lists, notes that only name a publication and the version of a
  licence ("CC BY 4.0", but not the figure in "4.5 million photos") are no longer listed as claims. Marks of notes, digits in web addresses and numbers of sections no longer count as figures.
- A report that can't be read is an error (exit code 1), never an empty check. That includes a report that is only a scan,
  with OCR or without it. When only some pages are scans, the command and the record name them, because sentences in a
  picture aren't read as claims. Word, Excel and picture files are named as such, and Windows and UTF-16 text files are
  read right.

Fewer false alarms:

- When a rule looks a claim up in a source, it looks for the claim's own sentence only, and the claim matches when it stands
  there word for word. Before, it compared any figure it found near the same words. The rest goes to the AI or is left not
  checked, so the rules alone decide far fewer claims than before.
- A source that has the claim's sentence with another figure, or the claim's figure in another name's row of a table, is no
  longer a result by rule: "Ward 14" and "Ward 12" can both be true. Without AI, the claim is listed as not checked with a
  note that says what stands there. With AI, the model decides; when it reads the claim as right all the same, the claim is
  listed as not checked.
- That note is given only for the source that the claim cites, or the only one you gave when the claim cites none: last
  year's edition of a report says the same with last year's figure. When a claim cites more than one work, all of them must
  give the same other figure.
- A sentence that words near it put in doubt ("Wrong!", "False:", a heading such as "Common mistakes") confirms nothing by
  rule.
- With AI, the model is asked about the few claims a rule has decided too. A match by rule stands only when the model sees a
  match as well. Otherwise the claim is listed as not checked, with a note that gives both sides.
- A quote the model takes from the line after a broken word ("non-" / "members") is found, and shown with the word whole.
- When a claim cites sources that could be read, only those can confirm it. One source that takes the sentence back, or gives
  another figure in it, outweighs another that doesn't.
- "More than", "at least", "300 or more", "up to" and "between" are read as bounds, and "7.5m" and "$3-billion" as millions
  and billions.
- In tables, a part that starts in the last year, a row of averages, a change written without a sign, people counted once
  in a total, and two tables of different years are no longer taken for errors.
- The percent rule calls a change wrong only when the sentence gives the percentage, its two figures and nothing else that
  could explain the difference. "Up 8% from a year earlier", "8% on average", "at constant prices", "1 in 50", dates, ages,
  school years ("2023-24") and fractions ("£7½ million") are left to the AI or left not checked.
- A percent change that fits the two figures beside it is no longer a match by rule, because it says nothing about a source
  yet. Averages are left to the AI too: a rule can't tell a weighted one, or one of something else.
- A figure that its source corrects later ("This was revised to 300.", "A recount found 300."), or that stands under
  "Superseded", "Preliminary figures" or the like, confirms nothing by rule. Neither does a source that says the same with
  two different figures. Text that a web page shows struck out is not read.
- The foot of an article or a quotation on a web page is read, because it can hold a correction.
- A percent change over a series of figures is called wrong only when no pair of them gives it.
- A total may differ from its parts by what rounding allows.
- A cited title with only a few words more or fewer is the same title. One with another word in place of a cited word
  isn't.
- A date in brackets, "(March 2023)", is no longer taken for a citation.

Reads sources better:

- Every word and every figure of an evidence quote must be the source's own, in the source's order. Before, one word in
  ten could differ, so "rose" passed for "fell". Only what print does to a text is allowed for: line breaks, hyphens, marks
  of notes, and cells left out of a table row. A quote may skip words with "...", but only inside one sentence, one table
  row or one point of a list; a semicolon counts as the end of a sentence here. Before, it could join a sentence with one
  further on.
- A correct quote is no longer refused because its page is set in two columns.
- One empty cell ("NaN") no longer makes a large data file unreadable.
- A web page whose text is loaded by a script, or that shows a sign-in, a cookie question or a refusal instead of its text,
  is named as a source that couldn't be read. Before, it looked like a source that doesn't support the claim.
- Marks of notes raised beside a figure are no longer read as its last digits.
- CSV files with semicolons, tabs or `|`, with decimal commas, or with a stray quotation mark are read right.
- A link that is cut at the end of a line can be read in two ways, with the next line or without it. The likelier address is
  opened first, and the other one only when nothing is there. The claim then cites the page that was opened, and no other.
  A link counts as cited only when the whole address is the same.
- Words in neighbouring boxes of a web page no longer run together ("2024Visits").
- A link that goes through a Google redirect opens its target, and one address with http and https is one source.

Costs less and is easier to read:

- Short sources are sent to the model once and kept for the next claims, and each linked file is searched once.
- A note ends with a whole sentence, and a claim whose source couldn't be read says so as its reason.
- `--pages 7-5` means pages 5 to 7.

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
