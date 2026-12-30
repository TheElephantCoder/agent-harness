import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("name", ["a file.txt", "line\nbreak.txt", "-flag"])
def test_staged_audit_reads_index(tmp_path, name):
    script = Path(__file__).resolve().parents[1] / "security/audit.sh"

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    def scan():
        return subprocess.run(["bash", script, "--staged"], cwd=tmp_path,
                              capture_output=True, text=True, timeout=10)

    git("init", "-q")
    file = tmp_path / name
    marker = "sk-" + "x" * 24
    file.write_text(marker)
    git("add", "--", name)
    file.unlink()
    result = scan()
    assert result.returncode == 1
    assert marker not in result.stderr + result.stdout
    file.write_text("safe\n")
    git("add", "--", name)
    file.write_text(marker)
    assert scan().returncode == 0
