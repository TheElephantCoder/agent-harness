"""Local context selection shared by the two command-line entry points."""
import argparse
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
            and name not in PRIVATE and not name.startswith("memory.backup.")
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


def sources():
    for item in git("ls-files", "-z", "--stage", "--", ".").split(b"\0"):
        if not item:
            continue
        meta, raw = item.split(b"\t", 1)
        mode, oid, stage = meta.split()
        if mode not in (b"100644", b"100755") or stage != b"0":
            continue
        try:
            path = raw.decode("utf-8")
            if not allowed(path):
                continue
            data = working_bytes(path)
            if not data or len(data) > MAX_BYTES or b"\0" in data:
                continue
            yield path, data.decode("utf-8")
        except (OSError, UnicodeError):
            continue


def rank(path, text, terms):
    name = path.casefold()
    content = text.casefold()
    matches = [term for term in terms if term in name or term in content]
    if not matches:
        return None
    path_hits = sum(term in name for term in matches)
    count = sum(min(10, content.count(term)) for term in matches)
    score = (len(matches), path_hits, count)
    line = next((i for i, value in enumerate(text.splitlines(), 1)
                 if any(t in value.casefold() for t in matches)), 1)
    return {"path": path, "line": line, "rank": score}


def run(argv):
    parser = argparse.ArgumentParser(prog="harness context", allow_abbrev=False,
                                     description="Find tracked files for a task locally.")
    parser.add_argument("query", nargs="+")
    parser.add_argument("--limit", type=int, default=8, metavar="N")
    args = parser.parse_args(argv)
    terms = list(dict.fromkeys(" ".join(args.query).casefold().split()))
    if not 1 <= len(terms) <= 16 or not 1 <= args.limit <= 100:
        parser.error("use 1–16 search terms and a limit from 1 to 100")
    try:
        rows = [row for path, text in sources() if (row := rank(path, text, terms))]
    except (OSError, subprocess.SubprocessError):
        print("[harness] context needs a readable Git checkout", file=sys.stderr)
        return 1
    rows.sort(key=lambda r: (tuple(-v for v in r["rank"]), r["path"]))
    for row in rows[:args.limit]:
        print(f"{row['path']}:{row['line']}")
    if not rows:
        print("No matching tracked files.")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
