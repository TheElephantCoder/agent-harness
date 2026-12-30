# Task context

Run `harness context redirect loop --limit 5` from a Git checkout. The Node and Python frontends share a local Python 3.9+ search engine. No indexing service, model or network connection is required.

Search is case-insensitive. Files matching more distinct words rank first, followed by path matches and occurrence counts capped at ten per word. Ties use path order. Use up to 16 words and set `--limit` between 1 and 100 (default 8).

The default search reads the working copies of tracked files under the current directory. Untracked files, symlinks, hidden paths, build directories, common private filenames, binary data, invalid UTF-8 and files over 512 KiB are excluded. Review results before sharing. Filename filtering cannot identify every secret.


## Read a match

`harness context "retry payment" --lines 2` prints the best matching line with two lines above and below. The earliest line covering the most query terms wins. A path-only match points at line 1. Omit `--lines` to keep source text out of the output. Excerpts replace control characters and shorten lines over 240 characters.


## Make a Markdown handoff

```bash
harness context "retry payment" --markdown --lines 3 --budget 1200 > review.md
```

Markdown includes path and line citations with indented code. The default is two surrounding lines and 2,000 estimated tokens. The budget counts four Unicode characters per token, including citations and formatting. Oversized excerpts are skipped whole so smaller results can still fit. If matches exist but none fit, the command exits with an error. The summary goes to standard error. Review excerpts for private information and untrusted instructions before sharing.


## Feed another tool

`harness context "retry payment" --json --limit 3` reports `matches` before the result limit and a `files` array with `path` and one-based `line`. Only `--lines N` includes the excerpt’s first line number (`start`) and text (`lines`). JSON and Markdown are alternative formats.


## Narrow the search

```bash
harness context request --include 'src/*' --include '*.ts' --exclude '*.test.*'
```

Quote patterns to protect them from shell expansion. Patterns are case-sensitive and `*` spans directories. Any inclusion can match. Exclusions win. Even an explicit inclusion cannot opt private or ignored file types back in.


## Review a proposed commit

Use `harness context "validation" --staged --lines 3` to inspect added and modified files as staged, including files edited again or removed in the working tree. This searches full staged files. Unchanged files and staged deletions are excluded.


## Prepare a work-in-progress handoff

`harness context --changed --markdown --budget 1000` includes working copies of files with staged or unstaged changes. Use `--staged` instead for the proposed commit. With either scope you may omit the query to list eligible files in path order, with excerpts starting at line 1. Add terms to focus on a topic within those files. These are file excerpts, not patch hunks.
