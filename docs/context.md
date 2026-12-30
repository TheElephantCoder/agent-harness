# Task context

Run `harness context redirect loop --limit 5` from a Git checkout. The Node and Python frontends share a local Python 3.9+ search engine. No indexing service, model or network connection is required.

Search is case-insensitive. Files matching more distinct words rank first, followed by path matches and occurrence counts capped at ten per word. Ties use path order. Use up to 16 words and set `--limit` between 1 and 100 (default 8).

The default search reads the working copies of tracked files under the current directory. Untracked files, symlinks, hidden paths, build directories, common private filenames, binary data, invalid UTF-8 and files over 512 KiB are excluded. Review results before sharing. Filename filtering cannot identify every secret.
