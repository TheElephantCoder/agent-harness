"""Exercise the actual offline tarball in a clean working directory."""
import json
from pathlib import Path
import subprocess


def test_package_contents_and_fresh_install(tmp_path):
    root = Path(__file__).resolve().parents[1]
    subprocess.run(["npm", "pack", "--offline", "--ignore-scripts", "--silent",
                    "--cache", tmp_path / "cache", "--pack-destination", tmp_path],
                   cwd=root, check=True, timeout=45)
    archive, = tmp_path.glob("*.tgz")
    names = subprocess.check_output(["tar", "-tzf", archive], text=True).splitlines()
    assert not any(name.startswith(("package/research/findings/", "package/research/plans/",
                                    "package/memory/sessions/", "package/.codex/", "package/.agents/"))
                   or name.endswith(("/USER.md", "/SOUL.md", ".pyc", "/MEMORY.md")) for name in names)
    assert "package/src/harness/terminal_menu.py" in names
    subprocess.run(["tar", "-xzf", archive], cwd=tmp_path, check=True)
    cli = tmp_path / "package/dist/harness/cli.js"
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["node", cli, "init", "--harness", "generic"], cwd=project, check=True)
    assert (project / "MEMORY.md").is_file()
    subprocess.run(["node", cli, "doctor", "--strict"], cwd=project, check=True)
    (project / "example.py").write_text("def redirect(): pass")
    subprocess.run(["git", "add", "example.py"], cwd=project, check=True)
    output = subprocess.check_output(["node", cli, "context", "redirect", "--json"], cwd=project)
    assert json.loads(output)["files"] == [{"path": "example.py", "line": 1}]
