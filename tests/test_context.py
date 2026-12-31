"""End-to-end context selection against real local Git projects."""
from pathlib import Path
import json
import subprocess
import sys

import pytest


@pytest.fixture(params=["node", "python"])
def context(request, tmp_path):
    root = Path(__file__).resolve().parents[1]
    entry = (["node", root / "dist/harness/cli.js"] if request.param == "node"
             else [sys.executable, root / "src/harness/cli.py"])
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    def run(*args, fail=False):
        result = subprocess.run([*entry, "context", *args], cwd=tmp_path, text=True,
                                capture_output=True, timeout=10)
        assert (result.returncode != 0) == fail, result
        return result.stdout

    return run


def track(root, **files):
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    subprocess.run(["git", "add", "-f", "--", *files], cwd=root, check=True)


def test_context_rank(context, tmp_path):
    track(tmp_path, **{"router.py": "# docs\nredirect loop", "a": "redirect " * 50,
                       "redirect rule.md": "loop"})
    (tmp_path / "local").write_text("redirect loop")
    assert context("redirect LOOP", "--limit", "2").splitlines() == ["redirect rule.md:1", "router.py:2"]
    context("x", "--limit", "0", fail=True)
    assert "No matching" in context("xyz")


def test_context_private(context, tmp_path):
    track(tmp_path, **{name: "needle" for name in [".env", "a/id_rsa", "private.key",
          "MEMORY.md", "dist/b.js", "node_modules/a", "dir/watch", "link"]})
    (tmp_path / "link").unlink()
    (tmp_path / "link").symlink_to(".env")
    (tmp_path / "dir").rename(tmp_path / "real")
    (tmp_path / "dir").symlink_to("real")
    assert "No matching" in context("needle")


def test_context_window(context, tmp_path):
    track(tmp_path, **{"a.py": "retry\nprevious\nretry payment\nend\x1b[31m\nafter"})
    result = context("retry payment", "--lines", "1")
    assert result.startswith("a.py:3\n")
    assert "2 | previous" in result and "4 | end" in result
    assert "\x1b" not in result and "after" not in result
    assert "previous" not in context("retry payment", "--lines", "0")
    context("retry", "--lines", "21", fail=True)


def test_context_markdown(context, tmp_path):
    track(tmp_path, **{"route.py": "route " * 40, "b": "route\n```\n# header"})
    result = context("route", "--markdown", "--budget", "24")
    assert len(result) <= 96 and "route.py" not in result and "b:1" in result
    assert all(line.startswith("    ") for line in result.splitlines() if line)
    assert not context("route", "--markdown", "--budget", "1", fail=True)
    context("route", "--budget", "2", fail=True)


def test_context_json(context, tmp_path):
    track(tmp_path, **{"z": "one", "a": "zero\none"})
    data = json.loads(context("one", "--limit", "1", "--json"))
    assert data == {"matches": 2, "files": [{"path": "a", "line": 2}]}
    data = json.loads(context("one", "--lines", "1", "--json"))
    assert data["files"][0]["lines"] == ["zero", "one"]
    assert data["files"][0]["start"] == 1
    assert json.loads(context("absent", "--json")) == {"matches": 0, "files": []}
    context("one", "--json", "--markdown", fail=True)


def test_context_filter(context, tmp_path):
    track(tmp_path, **{name: "request" for name in ["src/a.py", "src/a.test.py", "lib/a.ts",
                                                   "src/.private", "src/nested/b.js", "z.txt"]})
    args = ["request", "--include", "src/*", "--include", "*.ts", "--exclude", "*.test.*"]
    assert context(*args).splitlines() == ["lib/a.ts:1", "src/a.py:1", "src/nested/b.js:1"]
    assert context(*args, "--exclude", "src/*").strip() == "lib/a.ts:1"


def test_context_staged(context, tmp_path):
    track(tmp_path, **{"one file": "indexed", "gone": "indexed", "large": "indexed" * 85000})
    (tmp_path / "one file").write_text("working only")
    (tmp_path / "gone").unlink()
    result = context("indexed", "--staged", "--lines", "0")
    assert "gone:1" in result and "one file:1" in result and "large:" not in result
    assert "No matching" in context("working", "--staged")
    assert "one file:1" in context("working")


def test_context_changed(context, tmp_path):
    track(tmp_path, **{"stable": "old", "edit": "old"})
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
                    "commit", "-qm", "baseline"], cwd=tmp_path, check=True)
    (tmp_path / "edit").write_text("new")
    track(tmp_path, **{"added": "index"})
    (tmp_path / "added").write_text("later")
    assert context("--changed").splitlines() == ["added:1", "edit:1"]
    assert context("--staged").strip() == "added:1"
    assert "later" in context("--changed", "--markdown")
    assert "index" in context("--staged", "--markdown")
    assert context("new", "--changed").strip() == "edit:1"
    context("--changed", "--staged", fail=True)
    context(fail=True)


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
def test_context_cites_source_lines_across_control_characters(context, tmp_path, ending):
    body = ending.join(["section\fheading", "retry\vpayment", "end\u2028note", ""])
    track(tmp_path, **{"billing.txt": body})
    args = ["payment", "--lines", "2"]
    result = json.loads(context(*args, "--json"))
    assert result["files"] == [{
        "path": "billing.txt", "line": 2, "start": 1,
        "lines": ["section heading", "retry payment", "end note"],
    }]
    staged = context(*args, "--staged", "--markdown")
    assert "billing.txt:2\n" in staged
    assert "2 | retry payment\n" in staged


@pytest.mark.parametrize("tail", ["", "z" * 300], ids=["end", "middle"])
def test_context_keeps_late_matches_in_long_lines(context, tmp_path, tail):
    # Case folding expands each ß into two characters. Source offsets must stay intact.
    body = "header\n" + "ß" * 300 + "\t\x1b[31mLostPayment" + tail
    track(tmp_path, **{"billing.txt": body})
    args = ["lostpayment", "--lines", "1"]
    row, = json.loads(context(*args, "--json"))["files"]
    assert row["line"] == 2 and row["start"] == 1
    header, excerpt = row["lines"]
    assert header == "header"
    assert len(excerpt) <= 240 and excerpt.startswith("…")
    assert "LostPayment" in excerpt and "\x1b" not in excerpt
    assert excerpt.endswith("…" if tail else "LostPayment")
    assert excerpt in context(*args, "--staged", "--markdown")
    assert excerpt in context(*args)
    assert "ß" * 239 + "…" in context("--staged", "--lines", "1")


def test_context_preserves_match_crossing_excerpt_boundary(context, tmp_path):
    track(tmp_path, **{"events.txt": "x" * 235 + "FirstMatch" + "z" * 300 + "later"})
    result = context("later firstmatch", "--lines", "0")
    assert "FirstMatch" in result
    assert "later" not in result
