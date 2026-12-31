"""Local context selection shared by the two command-line entry points."""
import argparse
import json
from fnmatch import fnmatchcase
from pathlib import Path
import stat
import subprocess
import sys


MAX_BYTES = 512 * 1024
SKIP = {"node_modules", "dist", "coverage", "vendor", "build", "__pycache__"}
PRIVATE = {"credentials.json", "secrets.json", "id_rsa", "id_ed25519", "memory.md",
           "memory.archive.md", "package-lock.json", "yarn.lock", "pnpm-lock.yaml"}


def git(*args):
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=30).stdout


def allowed(path):
    parts = path.split("/")
    name = parts[-1].casefold()
    return (path.isprintable() and all(p and not p.startswith(".") and p not in SKIP for p in parts)
            and name not in PRIVATE and not name.startswith(("memory.backup.", "memory.archive.backup."))
            and not name.endswith((".pem", ".key", ".p12", ".pfx", ".env")))


def working_bytes(path):
    file = Path(path)
    if any(parent.is_symlink() for parent in file.parents):
        return None
    info = file.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
        return None
    with file.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def indexed_bytes(oid):
    if int(git("cat-file", "-s", oid)) > MAX_BYTES:
        return None
    return git("cat-file", "blob", oid)


def sources(args):
    selected = None
    if args.staged or args.changed:
        flags = ("--relative", "--name-only", "-z", "--no-renames", "--diff-filter=ACMT", "--", ".")
        selected = set(git("diff", "--cached", *flags).split(b"\0"))
        if args.changed:
            selected.update(git("diff", *flags).split(b"\0"))
    for item in git("ls-files", "-z", "--stage", "--", ".").split(b"\0"):
        if not item:
            continue
        meta, raw = item.split(b"\t", 1)
        if selected is not None and raw not in selected:
            continue
        mode, oid, stage = meta.split()
        if mode not in (b"100644", b"100755") or stage != b"0":
            continue
        try:
            path = raw.decode("utf-8")
            if not allowed(path):
                continue
            if args.include and not any(fnmatchcase(path, pattern) for pattern in args.include):
                continue
            if any(fnmatchcase(path, pattern) for pattern in args.exclude):
                continue
            data = indexed_bytes(oid) if args.staged else working_bytes(path)
            if not data or len(data) > MAX_BYTES or b"\0" in data:
                continue
            yield path, data.decode("utf-8")
        except (OSError, UnicodeError):
            continue


def excerpt(line, terms=()):
    # Control characters, including terminal escape sequences, are never rendered.
    clean = "".join(c if c.isprintable() else " " for c in line.expandtabs(4))
    if len(clean) <= 240:
        return clean

    prefix = clean[:239]
    if not terms:
        return prefix + "…"
    folded = clean.casefold()
    hit = min(((pos, len(term)) for term in terms if (pos := folded.find(term)) >= 0),
              default=None)
    if hit is None:
        return prefix + "…"
    offset, width = hit
    if offset + width <= len(prefix.casefold()):
        return prefix + "…"

    # Case folding can expand a character, so translate the hit back to the
    # sanitized line before slicing. Reserve space for both ellipses.
    if len(folded) != len(clean):
        consumed = 0
        for index, char in enumerate(clean):
            consumed += len(char.casefold())
            if consumed > offset:
                offset = index
                break
    start = offset - max(0, (238 - width) // 2)
    if start <= 0:
        return prefix + "…"
    if start + 239 >= len(clean):
        return "…" + clean[-239:]
    return "…" + clean[start:start + 238] + "…"


def rank(path, text, terms, radius):
    name = path.casefold()
    content = text.casefold()
    matches = [term for term in terms if term in name or term in content]
    if terms and not matches:
        return None
    path_hits = sum(term in name for term in matches)
    count = sum(min(10, content.count(term)) for term in matches)
    score = (len(matches), path_hits, count)
    # splitlines() also splits on form feeds and other inline separators.
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.removesuffix("\n").split("\n")
    best, anchor = 0, 0
    for i, line in enumerate(lines if terms else []):
        folded = line.casefold()
        coverage = sum(t in folded for t in matches)
        if coverage > best:
            best, anchor = coverage, i
            if coverage == len(matches):
                break
    row = {"path": path, "line": anchor + 1, "rank": score}
    if radius is not None:
        start = max(0, anchor - radius)
        row["start"] = start + 1
        row["lines"] = [excerpt(s, matches) for s in lines[start:anchor + radius + 1]]
    return row


def markdown(row):
    # Indentation keeps even embedded fences and headings inside a code block.
    title = f"    {row['path']}:{row['line']}\n"
    body = "".join(f"    {n:>5} | {line}\n" for n, line in enumerate(row["lines"], row["start"]))
    return title + body + "\n"


def pack(rows, limit, budget):
    selected = []
    remaining = budget * 4
    for row in rows:
        size = len(markdown(row))
        if size <= remaining:
            selected.append(row)
            remaining -= size
        if len(selected) == limit:
            break
    return selected


def run(argv):
    parser = argparse.ArgumentParser(prog="harness context", allow_abbrev=False,
                                     description="Find tracked files for a task locally.")
    parser.add_argument("query", nargs="*")
    parser.add_argument("--limit", type=int, default=8, metavar="N")
    parser.add_argument("--lines", type=int, choices=range(21), metavar="N",
                        help="show the best match and N surrounding lines (0–20)")
    parser.add_argument("--include", action="append", default=[], metavar="GLOB",
                        help="restrict to matching paths, repeat for alternatives")
    parser.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                        help="omit matching paths, repeat as needed")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--staged", action="store_true", help="search staged files as committed")
    scope.add_argument("--changed", action="store_true", help="working copies of staged or modified files")
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true", help="emit structured results")
    formats.add_argument("--markdown", action="store_true", help="write a cited Markdown handoff")
    parser.add_argument("--budget", type=int, metavar="N", help="estimated Markdown token limit")
    args = parser.parse_args(argv)
    if args.budget is not None and (not args.markdown or args.budget < 1):
        parser.error("--budget needs --markdown and a positive integer")
    if args.markdown and args.lines is None:
        args.lines = 2
    terms = list(dict.fromkeys(" ".join(args.query).casefold().split()))
    if not terms and not (args.changed or args.staged):
        parser.error("supply a query, --changed or --staged")
    if len(terms) > 16 or not 1 <= args.limit <= 100:
        parser.error("use 1–16 search terms and a limit from 1 to 100")
    try:
        rows = [row for path, text in sources(args) if (row := rank(path, text, terms, args.lines))]
    except (OSError, subprocess.SubprocessError):
        print("[harness] context needs a readable Git checkout", file=sys.stderr)
        return 1
    rows.sort(key=lambda r: (tuple(-v for v in r["rank"]), r["path"]))
    if args.markdown:
        selected = pack(rows, args.limit, args.budget or 2000)
        if rows and not selected:
            print("No excerpts fit the budget. Reduce --lines or increase --budget.", file=sys.stderr)
            return 1
        sys.stdout.write("".join(markdown(row) for row in selected))
        print(f"{len(selected)} of {len(rows)} matches included", file=sys.stderr)
        return 0
    if args.json:
        files = [{k: v for k, v in row.items() if k != "rank"} for row in rows[:args.limit]]
        print(json.dumps({"matches": len(rows), "files": files}))
        return 0
    for row in rows[:args.limit]:
        print(f"{row['path']}:{row['line']}")
        for number, line in enumerate(row.get("lines", []), row.get("start", 1)):
            print(f"  {number:>5} | {line}")
    if not rows:
        print("No matching tracked files.")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
