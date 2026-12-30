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
