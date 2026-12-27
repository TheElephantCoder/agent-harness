"""Keep the published Wordbox summary in sync with the committed raw runs."""
from pathlib import Path
import subprocess
import sys


def test_wordbox_summary_matches_published_results():
    root = Path(__file__).resolve().parents[1]
    summary = subprocess.check_output(
        [sys.executable, str(root / "scripts/benchmark-summary.py")], text=True,
    )
    published = (root / "docs/benchmarks.md").read_text(encoding="utf-8")
    assert summary.splitlines()[0] in published

    def data_rows(text):
        # Markdown formatters align columns and resize the header separator.
        lines = [line for line in text.splitlines() if line.startswith("|")]
        return [[cell.strip() for cell in line.split("|")] for line in lines[2:8]]

    assert data_rows(summary) == data_rows(published)
