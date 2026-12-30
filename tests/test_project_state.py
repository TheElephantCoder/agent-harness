"""Exercise the same project workflows through both shipped CLIs."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest


@pytest.fixture(params=["node", "python"])
def harness(request, tmp_path):
    root = Path(__file__).resolve().parents[1]
    command = (["node", str(root / "dist/harness/cli.js")] if request.param == "node"
               else [sys.executable, str(root / "src/harness/cli.py")])

    def run(*args, status=0):
        result = subprocess.run(
            [*command, *args], cwd=tmp_path, text=True, capture_output=True, timeout=20,
            env=dict(os.environ, NO_UPDATE_NOTIFIER="1"),
        )
        assert result.returncode == status, (args, result.stdout, result.stderr)
        return result.stdout

    return run


def test_force_preserves_synced_memory(harness, tmp_path):
    harness("init")
    harness("memory", "sync", "Use exact route matching")
    memory = tmp_path / "MEMORY.md"
    saved = memory.read_bytes()
    assert b"Use exact route matching" in saved
    harness("init", "--force")
    assert memory.read_bytes() == saved
    harness("doctor", "--strict")
    memory.unlink()
    harness("init", "--force")
    assert memory.is_file()


def test_memory_sync_respects_pending_manifest_write(harness, tmp_path):
    harness("init")
    memory = tmp_path / "MEMORY.md"
    archive = tmp_path / "MEMORY.archive.md"
    manifest = tmp_path / ".harness/config.json"
    lock = manifest.with_name("config.json.skill-add.lock")
    saved = memory.read_bytes(), manifest.read_bytes()
    pending = json.loads(manifest.read_bytes())
    pending["optimizations"]["prune-memory"] = False
    staged = json.dumps(pending).encode()
    lock.write_bytes(staged)
    note = "Check retry behavior"

    assert "reserve the manifest" in harness("memory", "sync", note, status=1)
    assert (memory.read_bytes(), manifest.read_bytes()) == saved
    assert not archive.exists()
    assert lock.read_bytes() == staged

    lock.replace(manifest)
    assert "pruning off" in harness("memory", "sync", note)
    assert memory.read_text().count(note) == 1
    assert not lock.exists()
    assert json.loads(manifest.read_bytes())["optimizations"]["prune-memory"] is False
    harness("doctor", "--strict")


def test_prune_respects_pending_manifest_write(harness, tmp_path):
    harness("init")
    memory = tmp_path / "MEMORY.md"
    archive = tmp_path / "MEMORY.archive.md"
    manifest = tmp_path / ".harness/config.json"
    lock = manifest.with_name("config.json.skill-add.lock")
    harness("optimizations", "disable", "prune-memory")
    harness("memory", "sync", "x" * 8100)
    harness("optimizations", "enable", "prune-memory")
    harness("doctor", "--strict")
    saved = memory.read_bytes(), manifest.read_bytes()
    pending = json.loads(manifest.read_bytes())
    pending["optimizations"]["fast-hooks"] = False
    staged = json.dumps(pending).encode()
    lock.write_bytes(staged)

    assert "reserve the manifest" in harness("memory", "prune", status=1)
    assert (memory.read_bytes(), manifest.read_bytes()) == saved
    assert not archive.exists()
    assert lock.read_bytes() == staged

    lock.replace(manifest)
    assert "lines archived" in harness("memory", "prune")
    assert archive.read_text().count("x" * 8100) == 1
    assert not lock.exists()
    assert json.loads(manifest.read_bytes())["optimizations"]["fast-hooks"] is False
    harness("doctor", "--strict")


@pytest.mark.parametrize("command", [("sync", "New entry"), ("prune",)])
def test_memory_releases_lock_on_prune_failure(harness, tmp_path, command):
    harness("init")
    (tmp_path / "MEMORY.md").write_text(("x" * 500 + "\n") * 20)
    (tmp_path / "MEMORY.archive.md").mkdir()
    assert "could not prune" in harness("memory", *command, status=1)
    assert not (tmp_path / ".harness/config.json.skill-add.lock").exists()


def test_standalone_memory_sync_keeps_project_uninitialized(harness, tmp_path):
    memory = tmp_path / "MEMORY.md"
    memory.write_text("Local notes\n")
    harness("memory", "sync", "Standalone entry")
    assert "Standalone entry" in memory.read_text()
    assert not (tmp_path / ".harness").exists()


def test_force_preserves_unowned_files(harness, tmp_path):
    instructions = tmp_path / "AGENTS.md"
    instructions.write_text("Run the local routing tests.\n")
    harness("init")
    assert "= AGENTS.md" in harness("init", "--force", "--dry-run")
    harness("init", "--force")
    assert instructions.read_text() == "Run the local routing tests.\n"
    manifest = json.loads((tmp_path / ".harness/config.json").read_text())
    assert "AGENTS.md" not in [f["path"] for f in manifest["files"]]


def make_skill(tmp_path):
    source = tmp_path / "fixture"
    source.mkdir()
    (source / "SKILL.md").write_text("---\nname: routes\ndescription: Check local routes.\n---\nRun tests.\n")
    return str(source)


def test_migrate_retains_skill_registration(harness, tmp_path):
    harness("init")
    harness("skill", "add", "--path", make_skill(tmp_path))
    manifest = tmp_path / ".harness/config.json"
    state = json.loads(manifest.read_text())
    pins = state["addedSkills"]
    state["disabledByPerf"] = ["post-edit--check.sh"]
    manifest.write_text(json.dumps(state))
    for option in ("--migrate", "--force"):
        harness("init", option)
        harness("skill", "verify", "routes")
        updated = json.loads(manifest.read_text())
        assert updated["addedSkills"] == pins
        assert updated["disabledByPerf"] == state["disabledByPerf"]


def test_failed_adapter_install_can_resume(harness, tmp_path):
    collision = tmp_path / ".claude"
    collision.write_text("existing checkout file")
    assert "could not write" in harness("init", "--harness", "claude", status=1)
    assert collision.read_text() == "existing checkout file"
    assert "incomplete" in harness("doctor", "--strict", status=1)
    collision.unlink()
    harness("init")
    assert (collision / "settings.json").is_file()
    assert (collision / "skills/performance/SKILL.md").is_file()
    assert json.loads((tmp_path / ".harness/config.json").read_text())["harness"] == ["claude"]
    harness("doctor", "--strict")


def test_map_keeps_doctor_in_sync(harness, tmp_path):
    harness("init")
    (tmp_path / "routes.py").write_text("def match(): pass\n")
    harness("map")
    index = tmp_path / ".harness/MAP.md"
    assert "routes.py" in index.read_text()
    harness("doctor", "--strict")
    index.write_text("manual edit")
    assert "MAP.md" in harness("doctor", "--strict", status=1)


def test_map_respects_pending_manifest_write(harness, tmp_path):
    harness("init")
    index = tmp_path / ".harness/MAP.md"
    manifest = tmp_path / ".harness/config.json"
    lock = manifest.with_name("config.json.skill-add.lock")
    original = index.read_bytes(), manifest.read_bytes()
    pending = json.loads(manifest.read_bytes())
    pending["optimizations"]["fast-hooks"] = False
    staged = json.dumps(pending).encode()
    lock.write_bytes(staged)
    (tmp_path / "routes.py").write_text("def match(): pass\n")

    assert "reserve the manifest" in harness("map", status=1)
    assert (index.read_bytes(), manifest.read_bytes()) == original
    assert lock.read_bytes() == staged

    lock.replace(manifest)
    harness("map")
    assert not lock.exists()
    assert "routes.py" in index.read_text()
    assert json.loads(manifest.read_bytes())["optimizations"]["fast-hooks"] is False
    harness("doctor", "--strict")


def test_map_releases_lock_after_failed_writes(harness, tmp_path):
    index = tmp_path / ".harness/MAP.md"
    manifest = tmp_path / ".harness/config.json"
    lock = manifest.with_name("config.json.skill-add.lock")
    index.mkdir(parents=True)
    assert "could not write" in harness("map", status=1)
    assert not lock.exists()

    index.rmdir()
    manifest.write_text("{")
    assert "could not update" in harness("map", status=1)
    assert not lock.exists()
    assert manifest.read_text() == "{"


def test_failed_skill_add_can_retry(harness, tmp_path):
    harness("init")
    source = make_skill(tmp_path)
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()
    target = tmp_path / ".harness/skills/routes/SKILL.md"
    for invalid in ("{", "null", '{"addedSkills":{}}'):
        manifest.write_text(invalid)
        harness("skill", "add", "--path", source, status=1)
        assert not target.exists()
        assert manifest.read_text() == invalid
    manifest.write_bytes(saved)
    harness("skill", "add", "--path", source)
    harness("skill", "verify", "routes")
    target.write_text("locally edited")
    harness("skill", "add", "--path", source, status=1)
    assert target.read_text() == "locally edited"


def test_remove_accepts_the_filename_shown_in_research_list(harness, tmp_path):
    harness("research", "Route table")
    harness("research", "Route table md")
    findings = tmp_path / "research/findings"
    assert "route-table.md" in harness("research")
    harness("research", "remove", "route-table.md")
    assert not (findings / "route-table.md").exists()
    harness("research", "remove", "route-table.md", status=1)
    assert (findings / "route-table-md.md").is_file()
    harness("research", "remove", "Route table md")
    assert not (findings / "route-table-md.md").exists()


def test_skill_update_repairs_a_stale_pin(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    harness("skill", "add", "--path", str(source))
    updated = (source / "SKILL.md").read_text() + "Check the fallback route.\n"
    (source / "SKILL.md").write_text(updated)
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    installed.write_text(updated)
    harness("skill", "verify", "routes", status=1)
    harness("skill", "update", "routes")
    harness("skill", "verify", "routes")
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()
    harness("skill", "update", "routes")
    assert manifest.read_bytes() == saved


def test_local_skill_update_finds_the_registered_name(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    target = source / "skills/z-routing/SKILL.md"
    target.parent.mkdir(parents=True)
    (source / "SKILL.md").rename(target)
    harness("skill", "add", "--path", str(source))
    other = source / "skills/a-formatting/SKILL.md"
    other.parent.mkdir()
    other.write_text("---\nname: formatting\ndescription: Format a file.\n---\n")
    target.write_text(target.read_text() + "Cover the fallback route.\n")
    harness("skill", "update", "routes")
    assert (tmp_path / ".harness/skills/routes/SKILL.md").read_bytes() == target.read_bytes()
    harness("skill", "verify", "routes")
    target.unlink()
    harness("skill", "update", "routes", status=1)
    harness("skill", "verify", "routes")


def test_backup_preserves_bytes_and_reserves_its_filename(harness, tmp_path):
    memory = tmp_path / "MEMORY.md"
    original = b"# Memory\r\n\r\nKeep line endings.\r\n"
    memory.write_bytes(original)
    memory.chmod(0o600)
    harness("memory", "backup")
    first, = tmp_path.glob("MEMORY.backup.*.md")
    next_slot = first.with_name(first.stem + "-2.md")
    missing = tmp_path / "moved-backup.md"
    next_slot.symlink_to(missing)
    memory.write_bytes(original + b"New note.\r\n")
    harness("memory", "backup")
    assert first.read_bytes() == original
    assert not missing.exists()
    assert next_slot.is_symlink()
    assert first.with_name(first.stem + "-3.md").read_bytes() == memory.read_bytes()
    if os.name == "posix":
        assert first.stat().st_mode & 0o077 == 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(lambda _: harness("memory", "backup"), range(4)))
    assert len(set(outputs)) == 4
    for number in range(4, 8):
        assert first.with_name(f"{first.stem}-{number}.md").read_bytes() == memory.read_bytes()


def test_invalid_custom_adapter_fails_before_writing_files(harness, tmp_path):
    harness("adapter", "add", "mytool")
    config = tmp_path / ".harness/adapters/mytool/adapter.json"
    valid = json.loads(config.read_text())
    valid["skillPath"] = ".mytool/skills"
    for field, value in (("skillPath", ["skills"]), ("memoryPath", 12), ("name", ["mytool"])):
        config.write_text(json.dumps({**valid, field: value}))
        listing = harness("adapter", "list")
        assert field in listing
        message = harness("init", "--harness", "mytool", status=1)
        assert "mytool" in message and field in message
        assert not (tmp_path / "AGENTS.md").exists()
        assert not (tmp_path / ".harness/config.json").exists()
    config.write_text(json.dumps(valid))
    harness("init", "--harness", "mytool")
    assert (tmp_path / ".mytool/skills/performance/SKILL.md").is_file()


def test_bench_compare_recovers_from_invalid_measurements(harness, tmp_path):
    baseline = tmp_path / ".harness/bench.json"
    baseline.parent.mkdir()
    for previous in ({"coldStartMs": "unknown"}, {"coldStartMs": 12, "hooks": []},
                     {"coldStartMs": 12, "skillTokens": False}):
        baseline.write_text(json.dumps(previous))
        report = harness("bench", "--quick", "--compare")
        assert "baseline corrupt" in report
        assert "compare cold-start" not in report
        assert isinstance(json.loads(baseline.read_text())["coldStartMs"], (int, float))
    baseline.write_text('{"coldStartMs":0}')
    assert "was 0" in harness("bench", "--quick", "--compare")


def test_bench_fails_when_baseline_cannot_be_saved(harness, tmp_path):
    destination = tmp_path / ".harness/bench.json"
    destination.mkdir(parents=True)
    assert "could not write" in harness("bench", "--quick", status=1)
    assert destination.is_dir()
    destination.rmdir()
    harness("bench", "--quick")
    assert "coldStartMs" in json.loads(destination.read_text())


def test_cost_skips_undecodable_input_without_losing_valid_rows(harness, tmp_path):
    (tmp_path / "invalid.bin").write_bytes(b"x" * 8192 + b"\xff")
    (tmp_path / "valid.md").write_text("A real replacement character: \ufffd")
    assert "1 binary" in harness("cost", "invalid.bin")
    report = harness("cost", "--all")
    assert "1 binary" in report and "valid.md" in report and "invalid.bin" not in report


def test_cost_skips_explicit_symlinks_just_like_directory_walks(harness, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "text.md").write_text("ordinary text")
    (tmp_path / "linked-file").symlink_to(source / "text.md")
    (tmp_path / "linked-dir").symlink_to(source, target_is_directory=True)
    for link in ("linked-file", "linked-dir"):
        assert "nothing text-readable" in harness("cost", link)
    assert "text.md" in harness("cost", "source")


def test_cost_distinguishes_missing_targets_from_empty_directories(harness, tmp_path):
    assert "missing" in harness("cost", "missing.txt", status=1)
    (tmp_path / "empty").mkdir()
    assert "nothing text-readable" in harness("cost", "empty")


@pytest.mark.parametrize("trailing_newline", [False, True])
def test_prune_keeps_archive_intact_when_all_notes_are_retained(harness, tmp_path, trailing_newline):
    memory = tmp_path / "MEMORY.md"
    notes = "\n".join(f"{i}. " + "a" * 900 for i in range(10))
    memory.write_text(notes + ("\n" if trailing_newline else ""))
    original = memory.read_bytes()
    archive = tmp_path / "MEMORY.archive.md"
    for previous in (None, b"# Historical notes\n"):
        if previous is not None:
            archive.write_bytes(previous)
        harness("memory", "prune")
        assert memory.read_bytes() == original
        if previous is None:
            assert not archive.exists()
        else:
            assert archive.read_bytes() == previous


def test_cost_rejects_extra_paths_before_reporting_a_total(harness, tmp_path):
    (tmp_path / "first file.md").write_text("first")
    (tmp_path / "second.md").write_text("second")
    report = harness("cost", "first file.md", "--all", "second.md", status=1)
    assert "at most one path" in report
    assert "total" not in report
    assert "(1 file)" in harness("cost", "first file.md", "--all")


def test_cost_counts_line_endings_as_stored(harness, tmp_path):
    (tmp_path / "windows.txt").write_bytes(b"ab\r\n" * 4)
    (tmp_path / "unix.txt").write_bytes(b"ab\n" * 4)
    assert "~4 total" in harness("cost", "windows.txt")
    report = harness("cost", "--all")
    assert "~4  windows.txt" in report and "~3  unix.txt" in report
    assert "~7 total" in report


@pytest.mark.parametrize("terminator", ["", "\n"])
def test_archive_rotation_keeps_the_latest_500_lines(harness, tmp_path, terminator):
    (tmp_path / "MEMORY.md").write_text("small memory")
    archive = tmp_path / "MEMORY.archive.md"
    retained = "\n".join(f"note {i}" for i in range(500)) + terminator
    archive.write_text(retained)
    assert "archive rotated" not in harness("memory", "prune")
    assert archive.read_text() == retained

    archive.write_text("older note\n\n" + retained)
    assert "502 -> 500 lines" in harness("memory", "prune")
    assert archive.read_text() == retained
    assert "archive rotated" not in harness("memory", "prune")
    assert archive.read_text() == retained


def test_prune_refreshes_memory_hash_only_when_it_moves_lines(harness, tmp_path):
    harness("init")
    manifest = tmp_path / ".harness/config.json"
    original = manifest.read_bytes()
    memory = tmp_path / "MEMORY.md"
    memory.write_text("Manual edit\n")
    assert "MEMORY.md" in harness("doctor", "--strict", status=1)
    harness("memory", "prune")
    assert manifest.read_bytes() == original
    assert "MEMORY.md" in harness("doctor", "--strict", status=1)

    memory.write_text(("x" * 500 + "\n") * 20)
    assert "lines archived" in harness("memory", "prune")
    harness("doctor", "--strict")


def test_unicode_memory_at_budget_stays_intact(harness, tmp_path):
    memory = tmp_path / "MEMORY.md"
    line = "a" * 199 + "\U00010400" * 200 + "\n"
    original = (line * 20).encode("utf-8")
    memory.write_bytes(original)
    assert "~2.0k total" in harness("cost", "MEMORY.md")
    harness("memory", "prune")
    assert memory.read_bytes() == original
    assert not (tmp_path / "MEMORY.archive.md").exists()


def test_prune_rounds_the_whole_retained_prefix(harness, tmp_path):
    memory = tmp_path / "MEMORY.md"
    notes = [f"{i:04d}" for i in range(1600)]
    notes[-1] += "\U00010400"
    retained = "\n".join(notes)
    assert len(retained) == 8000
    memory.write_text(retained + "\noverflow")
    harness("memory", "prune")
    assert memory.read_text() == retained
    archive = (tmp_path / "MEMORY.archive.md").read_text()
    assert archive.split("\n\n", 1)[1] == "overflow\n"


@pytest.mark.parametrize("command", [("prune",), ("sync", "New note")])
def test_memory_rejects_invalid_utf8_before_writing(harness, tmp_path, command):
    memory = tmp_path / "MEMORY.md"
    archive = tmp_path / "MEMORY.archive.md"
    original = (b"x" * 500 + b"\n") * 20 + b"bad byte: \xff"
    memory.write_bytes(original)
    archive.write_bytes(b"Previous notes\n")
    assert "MEMORY.md" in harness("memory", *command, status=1)
    assert memory.read_bytes() == original
    assert archive.read_bytes() == b"Previous notes\n"

    memory.write_text("Valid replacement character: \ufffd\n")
    harness("memory", *command)
    assert "\ufffd" in memory.read_text()


def test_prune_skips_rotation_of_undecodable_archive(harness, tmp_path):
    (tmp_path / "MEMORY.md").write_text("Current notes\n")
    archive = tmp_path / "MEMORY.archive.md"
    original = b"note\n" * 501 + b"\xff"
    archive.write_bytes(original)
    assert "archive rotated" not in harness("memory", "prune")
    assert archive.read_bytes() == original


def test_skill_preserves_windows_line_endings(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    skill = source / "SKILL.md"
    original = skill.read_text().replace("\n", "\r\n").encode()
    skill.write_bytes(original)
    harness("skill", "add", "--path", str(source))
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    assert installed.read_bytes() == original
    harness("skill", "verify", "routes")

    updated = original + b"Check redirects.\r\n"
    skill.write_bytes(updated)
    harness("skill", "update", "routes")
    assert installed.read_bytes() == updated
    harness("skill", "verify", "routes")
    installed.write_bytes(updated.replace(b"\r\n", b"\n"))
    assert "modified" in harness("skill", "verify", "routes", status=1)


def test_skill_verification_hashes_exact_bytes(harness, tmp_path):
    harness("init")
    source = Path(make_skill(tmp_path))
    skill = source / "SKILL.md"
    original = skill.read_bytes() + b"Replacement character: \xef\xbf\xbd\n"
    skill.write_bytes(original)
    harness("skill", "add", "--path", str(source))
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    harness("skill", "verify", "routes")

    installed.write_bytes(original.replace(b"\xef\xbf\xbd", b"\xff"))
    assert "routes (modified)" in harness("skill", "verify", "routes", status=1)
    assert "routes (modified)" in harness("doctor", "--strict", status=1)
    installed.write_bytes(original)
    harness("doctor", "--strict")
    installed.unlink()
    assert "routes (missing)" in harness("skill", "verify", "routes", status=1)


def test_skill_update_repairs_undecodable_installation(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    skill = source / "SKILL.md"
    original = skill.read_bytes() + b"Replacement character: \xef\xbf\xbd\n"
    skill.write_bytes(original)
    harness("skill", "add", "--path", str(source))
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    installed.write_bytes(original.replace(b"\xef\xbf\xbd", b"\xff"))

    harness("skill", "update", "routes")
    assert installed.read_bytes() == original
    harness("skill", "verify", "routes")
    assert "already up to date" in harness("skill", "update", "routes")
    installed.unlink()
    harness("skill", "update", "routes")
    assert installed.read_bytes() == original
    harness("skill", "verify", "routes")


def test_local_skill_rejects_invalid_source_bytes(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    skill = source / "SKILL.md"
    original = skill.read_bytes()
    skill.write_bytes(original + b"\xff")
    assert "cannot read" in harness("skill", "add", "--path", str(source), status=1)
    manifest = tmp_path / ".harness/config.json"
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    assert not manifest.exists()
    assert not installed.exists()

    skill.write_bytes(original)
    harness("skill", "add", "--path", str(source))
    pin = manifest.read_bytes()
    skill.write_bytes(original + b"\xff")
    assert "could not re-fetch" in harness("skill", "update", "routes", status=1)
    assert manifest.read_bytes() == pin
    assert installed.read_bytes() == original
    skill.write_bytes(original + b"New instructions.\n")
    harness("skill", "update", "routes")
    assert installed.read_bytes() == skill.read_bytes()
    harness("skill", "verify", "routes")


def test_skill_add_requires_one_explicit_source(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    (source / "SKILL.md").rename(tmp_path / "SKILL.md")
    for args in [(), ("",), ("   ",), ("--path",), ("--path", ""),
                 ("--path", "   "), (".", "extra"), ("--path", ".", "extra")]:
        assert "skill add" in harness("skill", "add", *args, status=1)
        assert not (tmp_path / ".harness").exists()

    harness("skill", "add", ".")
    harness("skill", "verify", "routes")


def test_skill_add_accepts_a_path_with_spaces(harness, tmp_path):
    source = Path(make_skill(tmp_path)).rename(tmp_path / "route checks")
    harness("skill", "add", "--path", str(source))
    harness("skill", "verify", "routes")


def test_skill_remove_rejects_options_and_extra_names(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    skill = source / "SKILL.md"
    skill.write_text(skill.read_text().replace("name: routes", "name: dry-run"))
    harness("skill", "add", "--path", str(source))
    installed = tmp_path / ".harness/skills/dry-run/SKILL.md"
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()

    for args in [
        ("dry-run", "--dry-run"),
        ("dry-run", "other"),
        ("--dry-run",),
        ("-dry-run",),
        ("--dry-run", "dry-run"),
        (),
    ]:
        assert "skill remove" in harness("skill", "remove", *args, status=1)
        assert installed.read_bytes() == skill.read_bytes()
        assert manifest.read_bytes() == saved

    harness("skill", "remove", "dry-run")
    assert not installed.exists()
    assert json.loads(manifest.read_text())["addedSkills"] == []


def test_skill_remove_preserves_neighboring_files(harness, tmp_path):
    folder = tmp_path / ".harness/skills/routes"
    folder.mkdir(parents=True)
    notes = folder / "notes.txt"
    notes.write_text("Local notes")
    harness("skill", "add", "--path", make_skill(tmp_path))
    harness("skill", "remove", "routes")
    assert notes.read_text() == "Local notes"
    assert not (folder / "SKILL.md").exists()
    manifest = tmp_path / ".harness/config.json"
    assert json.loads(manifest.read_text())["addedSkills"] == []


def test_skill_remove_requires_registration(harness, tmp_path):
    local = tmp_path / ".harness/skills/notes/SKILL.md"
    local.parent.mkdir(parents=True)
    local.write_text("Manually maintained")
    harness("skill", "remove", "notes", status=1)
    assert local.read_text() == "Manually maintained"
    manifest = tmp_path / ".harness/config.json"
    assert not manifest.exists()

    harness("skill", "add", "--path", make_skill(tmp_path))
    saved = manifest.read_bytes()
    harness("skill", "remove", "notes", status=1)
    assert manifest.read_bytes() == saved
    assert local.read_text() == "Manually maintained"
    harness("skill", "verify", "routes")


def test_skill_remove_waits_for_a_valid_manifest(harness, tmp_path):
    harness("skill", "add", "--path", make_skill(tmp_path))
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    original = installed.read_bytes()
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()
    for invalid in [b"{", b'{"addedSkills":[null,{"name":"routes"}]}']:
        manifest.write_bytes(invalid)
        harness("skill", "remove", "routes", status=1)
        assert installed.read_bytes() == original
        assert manifest.read_bytes() == invalid

    manifest.write_bytes(saved)
    lock = tmp_path / ".harness/config.json.skill-add.lock"
    lock.write_text("pending add")
    harness("skill", "remove", "routes", status=1)
    assert lock.read_text() == "pending add"
    assert installed.read_bytes() == original
    assert manifest.read_bytes() == saved
    lock.unlink()
    harness("skill", "remove", "routes")
    assert not installed.parent.exists()


def test_skill_remove_refuses_linked_directory_and_can_clear_missing_file(harness, tmp_path):
    source = Path(make_skill(tmp_path))
    harness("skill", "add", "--path", str(source))
    folder = tmp_path / ".harness/skills/routes"
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()
    folder.rename(tmp_path / "moved")
    folder.symlink_to(source, target_is_directory=True)
    harness("skill", "remove", "routes", status=1)
    assert (source / "SKILL.md").is_file()
    assert manifest.read_bytes() == saved
    folder.unlink()
    harness("skill", "remove", "routes")
    assert json.loads(manifest.read_text())["addedSkills"] == []


def test_doctor_rejects_malformed_skill_registrations(harness, tmp_path):
    manifest = tmp_path / ".harness/config.json"
    manifest.parent.mkdir()
    for pins in ({}, None, [None], [{"name": 42}]):
        manifest.write_text(json.dumps({"files": [], "addedSkills": pins}))
        report = json.loads(harness("doctor", "--strict", "--json", status=1))
        assert not report["ok"]
        assert any("config.json corrupt" in error for error in report["failures"])
        assert "config.json corrupt" in harness("skill", "verify", status=1)

    manifest.write_text('{"files": []}')
    assert json.loads(harness("doctor", "--strict", "--json"))["ok"]
    assert "no added skills" in harness("skill", "verify")


def test_skill_update_checks_all_registrations_before_writing(harness, tmp_path):
    source = Path(make_skill(tmp_path)) / "SKILL.md"
    harness("skill", "add", "--path", str(source.parent))
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    original = installed.read_bytes()
    source.write_bytes(original + b"Check redirects.\n")
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()
    state = json.loads(saved)
    state["addedSkills"].append({"name": 42})
    malformed = json.dumps(state).encode()
    manifest.write_bytes(malformed)

    assert "config.json corrupt" in harness("skill", "update", "routes", status=1)
    assert installed.read_bytes() == original
    assert manifest.read_bytes() == malformed

    manifest.write_bytes(saved)
    harness("skill", "update", "routes")
    assert installed.read_bytes() == source.read_bytes()
    harness("skill", "verify", "routes")


def test_skill_update_respects_pending_manifest_write(harness, tmp_path):
    source = Path(make_skill(tmp_path)) / "SKILL.md"
    harness("skill", "add", "--path", str(source.parent))
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    original = installed.read_bytes()
    source.write_bytes(original + b"Check redirects.\n")
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()
    lock = tmp_path / ".harness/config.json.skill-add.lock"
    pending = json.loads(saved)
    pending["disabledByPerf"] = ["post-edit--check.sh"]
    staged = json.dumps(pending).encode()
    lock.write_bytes(staged)

    assert "reserve the manifest" in harness("skill", "update", "routes", status=1)
    assert lock.read_bytes() == staged
    assert manifest.read_bytes() == saved
    assert installed.read_bytes() == original

    lock.replace(manifest)
    harness("skill", "update", "routes")
    assert installed.read_bytes() == source.read_bytes()
    assert json.loads(manifest.read_bytes())["disabledByPerf"] == pending["disabledByPerf"]
    assert not lock.exists()
    harness("skill", "verify", "routes")


def test_skill_update_releases_lock_after_write_failure(harness, tmp_path):
    source = Path(make_skill(tmp_path)) / "SKILL.md"
    harness("skill", "add", "--path", str(source.parent))
    installed = tmp_path / ".harness/skills/routes/SKILL.md"
    manifest = tmp_path / ".harness/config.json"
    saved = manifest.read_bytes()
    installed.unlink()
    installed.mkdir()
    harness("skill", "update", "routes", status=1)
    assert manifest.read_bytes() == saved
    assert not (tmp_path / ".harness/config.json.skill-add.lock").exists()
    installed.rmdir()
    harness("skill", "update", "routes")
    harness("skill", "verify", "routes")


def test_doctor_requires_files_for_hashed_and_legacy_entries(harness, tmp_path):
    harness("init")
    manifest = tmp_path / ".harness/config.json"
    state = json.loads(manifest.read_bytes())
    state["files"].append("legacy.md")
    manifest.write_text(json.dumps(state))
    saved = manifest.read_bytes()
    index = tmp_path / ".harness/MAP.md"
    original = index.read_bytes()
    index.unlink()
    index.mkdir()
    legacy = tmp_path / "legacy.md"
    legacy.mkdir()

    report = json.loads(harness("doctor", "--strict", "--json", status=1))
    assert not report["ok"]
    for path in (index, legacy):
        assert any(path.name in failure for failure in report["failures"])
        assert path.is_dir()
    assert manifest.read_bytes() == saved

    index.rmdir()
    index.write_bytes(original)
    legacy.rmdir()
    legacy.write_text("No recorded checksum.\n")
    harness("doctor", "--strict")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="requires named pipes")
def test_doctor_skips_special_files_when_estimating_context(harness, tmp_path):
    harness("init")
    memory = tmp_path / "MEMORY.md"
    memory.unlink()
    os.mkfifo(memory)
    assert "MEMORY.md" in harness("doctor", "--strict", status=1)


def test_doctor_rejects_a_string_in_place_of_the_file_list(harness, tmp_path):
    manifest = tmp_path / ".harness/config.json"
    manifest.parent.mkdir()
    manifest.write_text('{"files": "ab"}')
    for name in ("a", "b"):
        (tmp_path / name).touch()
    assert "config.json corrupt" in harness("doctor", "--strict", status=1)


def test_doctor_distinguishes_missing_and_unreadable_config(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    assert json.loads(harness("doctor", "--strict", "--json"))["ok"]

    def check_failure():
        report = json.loads(harness("doctor", "--strict", "--json", status=1))
        assert not report["ok"]
        assert any(".harness/config.json" in message for message in report["failures"])

    config.mkdir()
    check_failure()
    config.rmdir()
    invalid = b'{"note":"\xff"}'
    config.write_bytes(invalid)
    check_failure()
    assert config.read_bytes() == invalid


@pytest.mark.skipif(os.name == "nt", reason="symlinks may require privileges")
def test_doctor_checks_config_link_target(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    config.symlink_to("project.json")
    assert ".harness/config.json" in harness("doctor", "--strict", status=1)
    config.with_name("project.json").write_text('{"files":[]}')
    harness("doctor", "--strict")
    assert config.is_symlink()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="requires named pipes")
def test_doctor_does_not_open_config_pipe(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    os.mkfifo(config)
    assert ".harness/config.json" in harness("doctor", "--strict", status=1)


@pytest.mark.parametrize("invalid", [
    b'[]', b'null', b'{"note":"\xff"}', b'{"optimizations":["map-index"]}',
    b'{"optimizations":null}', b'{"optimizations":{"prune-memory":"off"}}',
])
def test_optimization_toggle_preserves_invalid_config(harness, tmp_path, invalid):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    config.write_bytes(invalid)
    output = harness("optimizations", "disable", "map-index", status=1)
    assert ".harness/config.json" in output
    assert config.read_bytes() == invalid
    assert not config.with_name("config.json.skill-add.lock").exists()


def test_optimization_toggle_respects_pending_manifest_write(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    lock = config.with_name("config.json.skill-add.lock")
    original = b'{"optimizations":{"map-index":true}}'
    config.write_bytes(original)
    pending = json.loads(original)
    pending["addedSkills"] = [{"name": "routes"}]
    staged = json.dumps(pending).encode()
    lock.write_bytes(staged)

    output = harness("optimizations", "disable", "map-index", status=1)
    assert "reserve the manifest" in output
    assert lock.read_bytes() == staged
    assert config.read_bytes() == original

    lock.replace(config)
    harness("optimizations", "disable", "map-index")
    updated = json.loads(config.read_bytes())
    assert updated["optimizations"]["map-index"] is False
    assert updated["addedSkills"] == pending["addedSkills"]
    assert not lock.exists()


def test_optimization_toggle_creates_and_updates_config(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    harness("optimizations", "disable", "map-index")
    state = json.loads(config.read_bytes())
    assert state["optimizations"]["map-index"] is False
    state["files"] = ["AGENTS.md"]
    state["optimizations"]["fast-hooks"] = False
    state["optimizations"]["custom-option"] = True
    config.write_text(json.dumps(state))
    harness("optimizations", "enable", "map-index")
    state["optimizations"]["map-index"] = True
    assert json.loads(config.read_bytes()) == state


@pytest.mark.skipif(os.name == "nt", reason="symlinks may require privileges")
def test_optimization_toggle_preserves_dangling_config_link(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    config.symlink_to("missing.json")
    assert ".harness/config.json" in harness("optimizations", "enable", "all", status=1)
    assert config.is_symlink()
    assert not config.with_name("missing.json").exists()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="requires named pipes")
def test_optimization_toggle_rejects_config_pipe(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    os.mkfifo(config)
    assert ".harness/config.json" in harness("optimizations", "enable", "all", status=1)
    assert config.is_fifo()


def test_optimizations_rejects_extra_arguments_before_writing(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    harness("optimizations", "disable", "all", "--dry-run", status=1)
    assert not config.exists()

    harness("optimizations", "disable", "map-index")
    saved = config.read_bytes()
    for args in [
        ("enable", "map-index", "fast-hooks"),
        ("disable", "all", "--dry-run"),
        ("enable", "all", "extra"),
        ("disable",),
        ("list", "extra"),
    ]:
        assert "optimizations" in harness("optimizations", *args, status=1)
        assert config.read_bytes() == saved


def test_optimizations_lists_and_toggles_all(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    assert harness("optimizations") == harness("optimizations", "list")
    assert not config.exists()
    for action, enabled in [("disable", False), ("enable", True)]:
        harness("optimizations", action, "all")
        settings = json.loads(config.read_bytes())["optimizations"]
        assert settings and all(value is enabled for value in settings.values())


@pytest.mark.parametrize("invalid", [
    b'{"optimizations":', b'{"note":"\xff"}', b'{"optimizations":{"map-index":"off"}}',
])
def test_optimization_listing_rejects_invalid_config(harness, tmp_path, invalid):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    config.write_bytes(invalid)
    for args in [(), ("list",)]:
        output = harness("optimizations", *args, status=1)
        assert ".harness/config.json" in output
        assert "map-index" not in output
        assert config.read_bytes() == invalid


def test_optimization_listing_merges_defaults_without_writing(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    original = b'{"optimizations":{"map-index":false,"custom-option":true}}'
    config.write_bytes(original)
    output = harness("optimizations", "list")
    assert "map-index [ram] off" in output
    assert "prune-memory [ram] on" in output
    assert "custom-option" not in output
    assert config.read_bytes() == original


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="requires named pipes")
def test_optimization_listing_rejects_config_pipe(harness, tmp_path):
    config = tmp_path / ".harness/config.json"
    config.parent.mkdir()
    os.mkfifo(config)
    assert ".harness/config.json" in harness("optimizations", "list", status=1)
    assert config.is_fifo()


def test_session_hook_reads_synced_project_notes(harness, tmp_path):
    root = Path(__file__).resolve().parents[1]
    harness("init", "--harness", "claude")
    memory = tmp_path / "MEMORY.md"
    assert memory.read_bytes() == (root / "templates/MEMORY.project.md").read_bytes()
    harness("memory", "sync", "Reproduce with the route fixture")
    harness("doctor", "--strict")
    legacy = tmp_path / "memory/MEMORY.md"
    legacy.parent.mkdir()
    legacy.write_text("old project notes\n")
    hot = tmp_path / "memory/tiers/hot.md"
    hot.parent.mkdir()
    hot.write_text("current topic\n" * 101)

    def hydrate():
        script = tmp_path / ".harness/hooks/session-start--hydrate.sh"
        return subprocess.check_output(["bash", script], cwd=hot.parent, text=True, timeout=5)

    output = hydrate()
    assert "Reproduce with the route fixture" in output
    assert "old project notes" not in output
    assert output.count("current topic") == 100
    memory.write_text("line\n" * 10000)
    assert hydrate().splitlines().count("line") == 200
    memory.unlink()
    assert "old project notes" in hydrate()


def test_documented_adapter_outputs(harness, tmp_path):
    root = Path(__file__).resolve().parents[1]
    adapters = [json.loads(p.read_text()) for p in sorted((root / "adapters").glob("*/adapter.json"))]
    reference = (root / "docs/adapters.md").read_text()
    harness("init", "--harness", ",".join(a["name"] for a in adapters))
    for adapter in adapters:
        row = next(line for line in reference.splitlines() if line.startswith(f"| `{adapter['name']}` |"))
        for key in ("skillPath", "hookPath"):
            assert f"`{adapter[key]}`" in row
            assert (tmp_path / adapter[key]).exists()

    guide = (root / "docs/cli.md").read_text()
    examples = dict(re.findall(r"### `([^`]+\.json)`\n\n```json\n(.*?)\n```", guide, re.S))
    assert set(examples) == {".claude/settings.json", ".cursor/hooks.json", ".codex/hooks.json",
                             ".kiro/hooks/session-hydrate.json", ".kiro/hooks/pre-tool-guard.json",
                             ".kiro/hooks/post-tool-check.json"}
    for path, example in examples.items():
        assert json.loads((tmp_path / path).read_text()) == json.loads(example), path
    hooks = json.loads(examples[".claude/settings.json"])["hooks"]
    assert {event: groups[0]["hooks"][0]["timeout"] for event, groups in hooks.items()} == {
        "SessionStart": 15, "PreToolUse": 5, "PostToolUse": 5,
    }
    cline = (tmp_path / ".clinerules/00-harness-instincts.md").read_text()
    scripts = re.findall(r"`([^`]+\.sh)`", cline)
    assert scripts and all((tmp_path / script).is_file() for script in scripts)


def test_documented_command_inventory():
    root = Path(__file__).resolve().parents[1]
    help_text = subprocess.check_output(["node", root / "dist/harness/cli.js", "--help"], text=True)
    commands = set(re.findall(r"^  ([a-z]+) ", help_text.partition("options:")[0], re.M))
    assert "init" in commands
    for name in ("README.md", "docs/cli.md"):
        synopsis = (root / name).read_text().split("```text\n", 1)[1].split("```", 1)[0]
        assert set(re.findall(r"^harness ([a-z]+)\b", synopsis, re.M)) == commands
        for usage in synopsis.splitlines():
            assert f"  {usage.removeprefix('harness ')} " in help_text
    manual = (root / "debian/harness.1").read_text().split(".SH COMMANDS")[1].split(".SH SEE ALSO")[0]
    assert set(re.findall(r"^\.B ([a-z]+)\b", manual, re.M)) == commands


def test_cost_json_has_every_file_and_stable_order(harness, tmp_path):
    folder = tmp_path / "sample files"
    folder.mkdir()
    for name in ["a", "B", "é"] + [str(i) for i in range(11)]:
        (folder / name).write_text("abcd")
    (folder / "image").write_bytes(b"\0")
    result = json.loads(harness("cost", "--json", folder.name))
    assert result["total"] == 14 and result["skippedBinary"] == 1
    assert result["files"] == [{"rel": f"{folder.name}/{p.name}", "tokens": 1}
                               for p in sorted(folder.iterdir()) if p.name != "image"]
    assert json.loads(harness("cost", "missing", "--json", status=1))["error"]


def test_cost_budget_checks_whole_report(harness, tmp_path):
    for i in range(14):
        (tmp_path / str(i)).write_text("text")
    assert "0 tokens remaining" in harness("cost", "--budget", "14")
    result = json.loads(harness("cost", "--json", "--budget", "13", status=1))
    assert result["withinBudget"] is False and result["total"] == 14
    assert "14 tokens over" in harness("cost", "--budget", "0", status=1)
    for args in [(), ("-1",), ("5.2",), ("2", "--budget", "5")]:
        assert "error" in json.loads(harness("cost", "--json", "--budget", *args, status=1))


def test_cost_group_totals(harness, tmp_path):
    (tmp_path / "lib").mkdir()
    for name in ("lib/a.py", "lib/b.PY", "LICENSE"):
        (tmp_path / name).write_text("hello")
    for mode, names in (("dir", ["lib", "."]), ("ext", [".py", "(none)"])):
        data = json.loads(harness("cost", "--group", mode, "--json", "--budget", "6"))
        assert data["groups"] == [{"name": names[0], "tokens": 4, "count": 2},
                                  {"name": names[1], "tokens": 2, "count": 1}]
        assert data["withinBudget"]
    assert "lib (2)" in harness("cost", "--group", "dir")
    harness("cost", "--group", "unknown", status=1)


@pytest.mark.parametrize("trailing", ["", "\n"])
def test_prune_preview_matches_rotation_without_writes(harness, tmp_path, trailing):
    harness("init")
    memory = tmp_path / "MEMORY.md"
    archive = tmp_path / "MEMORY.archive.md"
    memory.write_text(("a" * 799 + "\n") * 10 + "overflow")
    archive.write_text("\n".join(["note"] * 500) + trailing)

    def state():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    before = state()
    preview = harness("memory", "prune", "--dry-run")
    dropped = 4 if trailing else 3
    assert f"1 line to archive, {dropped} archive lines to drop" in preview
    harness("memory", "prune", "--dryrun", status=1)
    assert state() == before
    assert f"{500 + dropped} -> 500 lines" in harness("memory", "prune")
    assert "overflow" in archive.read_text()
    harness("optimizations", "disable", "archive-rotate")
    archive.write_text("a\n" * 510)
    assert "0 archive lines to drop" in harness("memory", "prune", "--dry-run")


def test_memory_stats_report(harness, tmp_path):
    harness("init")
    (tmp_path / "MEMORY.md").write_bytes("# A\r\n## B\n#tag\n".encode())
    (tmp_path / "MEMORY.archive.md").write_bytes(b"")
    harness("optimizations", "disable", "archive-rotate")
    data = json.loads(harness("memory", "stats", "--json"))
    assert data == {"active": {"tokens": 4, "lines": 3, "sections": 2},
                    "archive": {"tokens": 0, "lines": 0, "sections": 0},
                    "prune": True, "rotate": False}
    assert "3 lines, 2 sections" in harness("memory", "stats")
    (tmp_path / "MEMORY.md").write_bytes(b"\xff")
    assert "error" in json.loads(harness("memory", "stats", "--json", status=1))


def test_backup_archive_is_explicit_and_never_follows_links(harness, tmp_path):
    archive = tmp_path / "MEMORY.archive.md"
    archive.write_bytes(b"old notes\r\n")
    harness("memory", "backup", "--archive")
    harness("memory", "backup", "--archive")
    backups = list(tmp_path.glob("MEMORY.archive.backup.*.md"))
    assert len(backups) == 2 and all(p.read_bytes() == archive.read_bytes() for p in backups)
    archive.unlink()
    archive.symlink_to(backups[0])
    harness("memory", "backup", "--archive", status=1)
    harness("memory", "backup", "--archiv", status=1)
    assert len(list(tmp_path.glob("MEMORY.archive.backup.*.md"))) == 2


def test_memory_windows_line_endings_match_cost_and_manifest(harness, tmp_path):
    import hashlib

    harness("init")
    note = tmp_path / "MEMORY.md"
    note.write_bytes(b"ab\r\n" * 2001)
    assert json.loads(harness("memory", "stats", "--json"))["active"]["tokens"] == 2001
    assert json.loads(harness("cost", "MEMORY.md", "--json"))["total"] == 2001
    assert "~2001 -> ~2000 tokens, 1 line to archive" in harness("memory", "prune", "--dry-run")
    harness("memory", "prune")
    assert note.read_bytes() == b"ab\r\n" * 1999 + b"ab"
    assert (tmp_path / "MEMORY.archive.md").read_bytes().endswith(b"\n\nab\r\n")
    state = json.loads((tmp_path / ".harness/config.json").read_bytes())
    entry = next(f for f in state["files"] if f["path"] == "MEMORY.md")
    assert entry["sha"] == hashlib.sha256(note.read_bytes()).hexdigest()
    harness("doctor", "--strict")


def test_documented_review_workflow(harness, tmp_path):
    import shlex

    root = Path(__file__).resolve().parents[1]
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    harness("init")
    (tmp_path / "README.md").write_text("indexed project notes\n")
    subprocess.run(["git", "add", "README.md"], cwd=tmp_path, check=True)
    (tmp_path / "README.md").write_text("working file\n")
    guide = (root / "README.md").read_text().split("## Prepare a review")[1]
    block = guide.split("```bash\n", 1)[1].split("```", 1)[0]
    results = []
    for line in block.splitlines():
        executable, *args = shlex.split(line)
        assert executable == "harness"
        results.append(harness(*args))
    context, cost, stats, preview, scan = results
    assert "indexed project notes" in context and "working file" not in context
    assert json.loads(cost)["withinBudget"]
    assert json.loads(stats)["active"]["tokens"] > 0
    assert "preview" in preview and "clean" in scan
    for args in (["--bad"], ["one", "two"]):
        assert "error" in json.loads(harness("cost", "--json", *args, status=1))


def test_guide_links_resolve_inside_the_repository():
    root = Path(__file__).resolve().parents[1]
    guides = [root / name for name in ("README.md", "CONTRIBUTING.md", "SECURITY.md", "CHANGELOG.md")]
    guides.extend((root / "docs").glob("*.md"))
    guides.extend(root.glob("*/README.md"))
    for guide in guides:
        markdown = re.sub(r"^```.*?^```", "", guide.read_text(), flags=re.M | re.S)
        for reference in re.findall(r"\]\(([^ )]+)\)", markdown):
            if "://" in reference or reference.startswith("mailto:"):
                continue
            path, _, anchor = reference.partition("#")
            destination = (guide.parent / path).resolve() if path else guide
            assert root in destination.parents and destination.exists(), (guide.name, reference)
            if anchor and destination.suffix == ".md":
                headings = re.findall(r"^#+ (.+)$", destination.read_text(), re.M)
                slugs = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                assert anchor in slugs, (guide.name, reference)
