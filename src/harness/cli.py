# harness python shim, mirrors cli.ts
import argparse
import hashlib
import io
import json
import os
import platform
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from types import SimpleNamespace
from urllib.request import Request, urlopen

VERSION = "0.4.0"

RESET = "\x1b[0m"
BOLD = "\x1b[1m"

_plain_menu = False

def use_color():
    return not _plain_menu and bool(sys.stdout.isatty()) and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"

_panel = None
_update_ready = threading.Event()
_startup_pending = True
_backed_out = False

def bold(text):
    return f"{BOLD}{text}{RESET}" if use_color() else text

ART = [
    "                                              *",
    "          ·                             *",
    "                        ·          ◆",
    "     *                       ·",
    "                          ·",
    "               ·                    ·         *",
    "     ·                        ·",
    "                          *           ·     ·",
    "               *                     ·",
    "  ·                     ·                      ◆",
    "                                           ·",
]

def term_width():
    try:
        w = shutil.get_terminal_size().columns
        return w if w > 20 else 80
    except OSError:
        return 80

def center_line(line, width):
    plain = re.sub(r"\x1b\[[0-9;]*m", "", line)
    pad = max(0, (width - len(plain)) // 2)
    return " " * pad + line

def welcome(width=None):
    width = width or term_width()
    rule = "·" * width
    divider = "╌" * width
    # the starfield is 48 wide; on narrower screens it would wrap-tear,
    # so it steps aside and the title carries the welcome alone.
    art = "" if width < 50 else "\n".join(center_line(l, width) for l in ART)
    title = f"agent-harness v{VERSION}"
    if width >= 31:
        title = "Welcome to " + title
    title = center_line(bold(title), width)
    sub = center_line("Let's get started.", width)
    credit = center_line("by TheElephantCoder", width)
    return "\n".join([rule, "", art, "", title, "", sub, credit, ""]) + "\n" + divider

def pick_by_name(title, options, details=()):
    print(bold(title))
    for i, o in enumerate(options):
        print(f"  {o} — {details[i]}" if i < len(details) and details[i] else f"  {o}")
    try:
        answer = input("Command name ❯ ")
    except EOFError:
        print()
        return -1
    query = answer.strip().casefold()
    if not query:
        return -1
    matches = []
    for i, label in enumerate(options):
        if label.casefold() == query:
            return i
        if query in label.casefold():
            matches.append(i)
    return matches[0] if len(matches) == 1 else -1

def pick_arrows(title, options):
    import select as selectmod
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    index = 0
    rendered = 0
    hint = "↑↓ to move · enter to select · esc back"
    try:
        tty.setraw(fd)
        while True:
            lines = [bold(title)]
            for i, o in enumerate(options):
                if i == index:
                    lines.append(bold(f"❯ {o}"))
                else:
                    lines.append(f"  {o}")
            lines.append(hint)
            if rendered:
                sys.stdout.write(f"\x1b[{rendered}A")
            for l in lines:
                sys.stdout.write("\x1b[G\x1b[K" + l + "\n")
            sys.stdout.flush()
            rendered = len(lines)
            try:
                raw = os.read(fd, 1)
            except OSError:
                raw = b""
            ch = raw.decode("utf-8", "replace") if raw else ""
            if not ch:
                sys.stdout.write("\n")
                return -1
            if ch == "\x03":
                sys.stdout.write("\n")
                return -1
            if ch in ("\r", "\n"):
                sys.stdout.write("\n")
                return index
            if ch == "\x1b":
                # lone Escape must not hang waiting for bytes that never
                # come; arrow bytes arrive together, well inside the window.
                # os.read may split them, so gather up to 2 with a budget.
                nxt = b""
                while len(nxt) < 2:
                    if not selectmod.select([fd], [], [], 0.05)[0]:
                        break
                    try:
                        chunk = os.read(fd, 2 - len(nxt))
                    except OSError:
                        break
                    if not chunk:
                        break
                    nxt += chunk
                nxt = nxt.decode("utf-8", "replace")
                if nxt == "[A":
                    index = (index - 1) % len(options)
                elif nxt == "[B":
                    index = (index + 1) % len(options)
                elif not nxt:
                    return -1
                else:
                    # Home/Delete/right-arrow etc: ignore the sequence, do
                    # not interpret it as "quit the whole app".
                    pass
            elif ch in ("k",):
                index = (index - 1) % len(options)
            elif ch in ("j",):
                index = (index + 1) % len(options)
            elif ch in ("q",):
                sys.stdout.write("\n")
                return -1
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

def pick(title, options, details=(), initial=0):
    global _backed_out, _startup_pending
    if _panel:
        choice = _panel.pick(title, options, details, initial, VERSION, startup=_startup_pending, update_ready=_update_ready.is_set)
        _startup_pending = False
        _backed_out = choice < 0 or options[choice] == "Back"
        return choice
    # arrow redraw math assumes no line wraps (longest line is 44 cells),
    # so narrow screens get the numbered fallback instead of torn redraws.
    if not _plain_menu and sys.stdin.isatty() and sys.stdout.isatty() and os.name != "nt" and term_width() >= 45:
        try:
            return pick_arrows(title, options)
        except Exception:
            pass
    return pick_by_name(title, options, details)

def ask_question(prompt):
    try:
        return input(prompt + " ").strip()
    except (EOFError, OSError):
        print()
        return ""

def pick_adapter(title):
    root = self_root()
    if not root:
        print("[harness] adapter - cannot locate install")
        return None
    names = [a["name"] for a in list_adapters(root) if a["json"]]
    picked = pick(title, names + ["Back"])
    if picked is None or picked < 0 or picked >= len(names):
        return None
    return names[picked]

def cmd_context(argv):
    if __package__:
        from .context_pack import run
    else:
        from context_pack import run
    try:
        return run(argv)
    except SystemExit as error:
        return error.code


def show_menu():
    global _update_ready
    options = [
        "Set up this project",
        "Check setup",
        "Project status",
        "Run benchmark",
        "Optimize this project",
        "Settings",
        "Map this repo",
        "Skills",
        "Memory",
        "Instincts",
        "Research",
        "Security",
        "Adapters",
        "Upgrade",
        "Local models",
        "Web GUI",
        "Task context",
        "Token costs",
        "Quit",
    ]
    picked = pick("What do you want to do?", options)
    if picked is None or picked < 0 or picked == len(options) - 1:
        return True
    if picked == 0:
        setup_menu()
    elif picked == 1:
        check_menu()
    elif picked == 2:
        cmd_status()
    elif picked == 3:
        bench_menu()
    elif picked == 4:
        if confirm_prune(optimize=True):
            cmd_optimize()
    elif picked == 5:
        show_settings()
        return False
    elif picked == 6:
        cmd_map()
    elif picked == 7:
        skills_menu()
    elif picked == 8:
        memory_menu()
    elif picked == 9:
        instinct_menu()
    elif picked == 10:
        research_menu()
    elif picked == 11:
        security_menu()
    elif picked == 12:
        adapter_menu()
    elif picked == 13:
        if cmd_upgrade():
            _update_ready = threading.Event()
    elif picked == 14:
        local_models_menu()
    elif picked == 15:
        cmd_gui()
    elif picked == 16:
        kind = pick("Task context", ["Find source", "Review staged files", "Working changes", "Back"])
        if kind == 0:
            query = ask_question("Search tracked code for?")
            if query:
                cmd_context(["--lines", "2", "--", query])
        elif kind in (1, 2):
            cmd_context(["--staged" if kind == 1 else "--changed", "--markdown"])
    elif picked == 17:
        kind = pick("Token costs", ["Files", "Directories", "Extensions", "Back"])
        if kind == 0:
            cmd_cost()
        elif kind in (1, 2):
            cmd_cost(["--group", "dir" if kind == 1 else "ext"])
    if _panel and not _backed_out:
        ask_question("Press Enter to return to the menu.")
    return False


def report_unload(freed):
    if freed["count"] == 0 and freed["stuck"] == 0:
        print("[harness] ok - local models: no resident ollama runners")
        return
    alive = ollama_api("/api/tags") is not None
    if freed["count"] > 0:
        tail = " (server healthy, reloads on next use)" if alive else " (ollama api unreachable after unload - restart ollama if needed)"
        print(f"[harness] ok - local models: unloaded {freed['count']} resident runner(s), ~{fmt_mem(freed['freedKb'])} freed{tail}")
    if freed["stuck"] > 0:
        print(f"[harness] warn - {freed['stuck']} runner(s) would not die (still resident, excluded from the freed total)")


def local_models_menu():
    picked = pick("Local models", [
        "Show resident models",
        "Unload idle runners",
        "Back",
    ])
    if picked == 0:
        ol = ollama_state()
        if ol is None:
            print("[harness] local models: ollama not detected")
        else:
            names = ", ".join(m["name"] for m in ol["models"])
            print(f"[harness] local models: {len(ol['runners'])} resident ~{fmt_mem(ol['totalKb'])}{f' ({names})' if names else ''}")
    elif picked == 1:
        report_unload(unload_ollama_runners())

def setup_menu():
    picked = pick("Set up this project", [
        "Auto-detect + install",
        "Install for a specific harness",
        "Migrate (fill gaps)",
        "Preview only",
        "Back",
    ])
    if picked == 0:
        cmd_init(SimpleNamespace(harness="auto", auto=True, migrate=False))
    elif picked == 1:
        name = pick_adapter("Install for which harness?")
        if name:
            initialized = os.path.exists(os.path.join(os.getcwd(), ".harness", "config.json"))
            ns = SimpleNamespace(harness=name, auto=False, migrate=initialized)
            cmd_init(ns)
    elif picked == 2:
        cmd_init(SimpleNamespace(harness="auto", auto=True, migrate=True))
    elif picked == 3:
        cmd_init(SimpleNamespace(harness="auto", auto=True, migrate=False, dry_run=True))

def check_menu():
    picked = pick("Check setup", ["Check", "Check + fix", "Strict check", "Back"])
    if picked == 0:
        cmd_doctor(SimpleNamespace(fix=False, strict=False))
    elif picked == 1:
        cmd_doctor(SimpleNamespace(fix=True, strict=False))
    elif picked == 2:
        cmd_doctor(SimpleNamespace(fix=False, strict=True))

def bench_menu():
    picked = pick("Run benchmark", ["Quick", "Full", "Compare with baseline", "Back"])
    if picked == 0:
        cmd_bench(SimpleNamespace(quick=True, compare=False))
    elif picked == 1:
        cmd_bench(SimpleNamespace(quick=False, compare=False))
    elif picked == 2:
        cmd_bench(SimpleNamespace(quick=False, compare=True))

def skills_menu():
    picked = pick("Skills", ["List", "Search", "Show info", "Add", "Remove", "Verify", "Lint", "Update", "Back"])
    if picked == 0:
        cmd_skill_list()
    elif picked == 1:
        q = ask_question("Search skills for?")
        if q:
            cmd_skill_search(q)
    elif picked == 2:
        n = ask_question("Which skill?")
        if n:
            cmd_skill_info(n)
    elif picked == 3:
        s = ask_question("Add what? (owner/repo, URL, or --path dir)")
        if s:
            cmd_skill_add(shlex.split(s))
    elif picked == 4:
        n = ask_question("Remove which added skill?")
        if n:
            cmd_skill_remove(n)
    elif picked == 5:
        cmd_skill_verify(None)
    elif picked == 6:
        cmd_skill_lint("")
    elif picked == 7:
        n = ask_question("Update which added skill?")
        if n:
            cmd_skill_update(n)

def confirm_prune(optimize=False):
    if not prune_project_memory(preview=True):
        return False
    if optimize:
        print("Optimize may format files and interrupt active Ollama runners.")
    answer = ask_question("Run optimize? [y/N]" if optimize else "Apply pruning? [y/N]")
    return (answer or "").strip().lower() in ("y", "yes")


def memory_menu():
    picked = pick("Memory", ["Show", "Prune", "Sync a note", "Edit", "Stats", "Search", "Backup", "Backup archive", "Preview pruning", "Back"])
    if picked == 0:
        text = read_text(os.path.join(os.getcwd(), "MEMORY.md"))
        print(text if text is not None else "[harness] memory - no MEMORY.md here (run harness init)")
    elif picked == 1:
        if confirm_prune():
            cmd_memory_prune()
    elif picked == 2:
        n = ask_question("Note to append?")
        if n:
            cmd_memory_sync(n)
    elif picked == 3:
        cmd_memory_edit()
    elif picked == 4:
        cmd_memory_stats()
    elif picked == 5:
        n = ask_question("Search memory for?")
        if n:
            cmd_memory_search(n)
    elif picked == 6:
        cmd_memory_backup()
    elif picked == 7:
        cmd_memory_backup(archive=True)
    elif picked == 8:
        prune_project_memory(preview=True)

def instinct_menu():
    picked = pick("Instincts", ["List", "Enable", "Disable", "Test hook", "Back"])
    if picked == 0:
        cmd_instinct_list()
    elif picked in (1, 2):
        n = ask_question(f"{'Enable' if picked == 1 else 'Disable'} which hook?")
        if n:
            cmd_instinct_toggle("enable" if picked == 1 else "disable", n)
    elif picked == 3:
        n = ask_question("Test which hook?")
        if n:
            cmd_instinct_test(n)

def research_menu():
    picked = pick("Research", ["List findings", "Capture query", "Search findings", "Remove", "Back"])
    if picked == 0:
        cmd_research_list()
    elif picked == 1:
        q = ask_question("Query to capture?")
        if q:
            cmd_research(q)
    elif picked == 2:
        q = ask_question("Search findings for?")
        if q:
            cmd_research_search(q)
    elif picked == 3:
        n = ask_question("Remove which finding?")
        if n:
            cmd_research_remove(n)

def security_menu():
    picked = pick("Security", ["Audit", "Staged scan", "Back"])
    if picked == 0:
        cmd_security("audit", [])
    elif picked == 1:
        cmd_security("scan", [])

def adapter_menu():
    picked = pick("Adapters", ["List", "Add", "Remove", "Back"])
    if picked == 0:
        cmd_adapter_list()
    elif picked == 1:
        n = ask_question("New adapter name? (lowercase-hyphen)")
        if n:
            cmd_adapter_add(n)
    elif picked == 2:
        n = ask_question("Remove which custom adapter?")
        if n:
            cmd_adapter_remove(n)

def show_settings():
    initial = 0
    while True:
        opts = read_optimizations(os.getcwd())
        labels = [f"{'[on] ' if opts[o['name']] else '[off]'}  {o['name']}" for o in OPTIMIZATIONS]
        picked = pick("Settings", labels + ["Back"], [o["desc"] for o in OPTIMIZATIONS], initial)
        if picked < 0 or picked >= len(labels):
            return
        initial = picked
        name = OPTIMIZATIONS[picked]["name"]
        if not cmd_optimizations(["disable" if opts[name] else "enable", name]) and _panel:
            ask_question("Press Enter to return to Settings.")


def read_text(p, *, newline=None):
    try:
        with open(p, encoding="utf-8", newline=newline) as f:
            return f.read()
    except OSError:
        return None

CHARS_PER_TOKEN = 4

def est_tokens(text):
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN

def fmt_tok(t):
    return f"{t / 1000:.1f}k" if t >= 1000 else str(t)

def parse_frontmatter(text):
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    # no closing fence: not frontmatter (matches the node twin's regex)
    if "---" not in [l.strip() for l in lines[1:]]:
        return None
    out = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip()] = v.strip()
    if not out.get("name") or not out.get("description"):
        return None
    return {"name": out["name"], "desc": out["description"]}

def list_skills(root):
    try:
        entries = sorted(os.listdir(os.path.join(root, "skills")))
    except OSError:
        return []
    out = []
    for e in entries:
        f = os.path.join(root, "skills", e, "SKILL.md")
        text = read_text(f)
        if text is None:
            continue
        fm = parse_frontmatter(text)
        out.append({"name": e, "file": f, "tokens": est_tokens(text),
                    "desc": fm["desc"] if fm else "", "fm_ok": bool(fm)})
    return out

def list_hooks(root):
    try:
        groups = sorted(os.listdir(os.path.join(root, "instincts")))
    except OSError:
        return []
    out = []
    for g in groups:
        gd = os.path.join(root, "instincts", g)
        try:
            files = sorted(os.listdir(gd))
        except OSError:
            continue
        for f in files:
            if f.endswith(".sh"):
                out.append(os.path.join("instincts", g, f))
    return out

def list_adapters(root, sub="adapters"):
    base = os.path.join(root, sub)
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        return []
    out = []
    for e in entries:
        d = os.path.join(base, e)
        if not os.path.isdir(d):
            continue
        text = read_text(os.path.join(d, "adapter.json"))
        if text is None:
            out.append({"name": e, "json": None, "error": "missing adapter.json"})
            continue
        try:
            j = json.loads(text)
        except ValueError:
            out.append({"name": e, "json": None, "error": "invalid JSON"})
            continue
        if not isinstance(j, dict):
            out.append({"name": e, "json": None, "error": "invalid adapter object"})
            continue
        invalid = next((key for key in ("name", "skillPath")
                        if not isinstance(j.get(key), str) or not j[key].strip()), None)
        if invalid is None:
            invalid = next((key for key in ("agentsPath", "memoryPath", "hookPath", "displayName", "transpile")
                            if j.get(key) is not None and not isinstance(j[key], str)), None)
        if invalid:
            out.append({"name": e, "json": None, "error": f"invalid {invalid}"})
        else:
            out.append({"name": j["name"], "json": j, "error": None})
    return out

def is_exec(p):
    return os.path.isfile(p) and os.access(p, os.X_OK)

def fmt_mem(kb):
    mb = kb / 1024
    return f"{mb / 1024:.1f}GB" if mb >= 1024 else f"{round(mb)}MB"

def parse_ollama_ps(text):
    try:
        d = json.loads(text)
    except ValueError:
        return []
    if not isinstance(d.get("models"), list):
        return []
    out = []
    for m in d["models"]:
        size = m.get("size_vram", m.get("size", 0)) or 0
        out.append({"name": str(m.get("name", "?")), "sizeKb": round(size / 1024)})
    return out

def ollama_api(pathname):
    try:
        r = subprocess.run(["curl", "-s", "-m", "5", f"http://localhost:11434{pathname}"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        if r.returncode != 0 or not r.stdout:
            return None
        return r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return None

def rss_of(pid):
    try:
        r = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        if r.returncode != 0:
            return None
        n = int(r.stdout.strip())
        return n
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None

def ollama_runner_pids():
    """Resident ollama-managed runners only: other tools' llama-servers
    are never touched (see is_ollama_runner)."""
    try:
        r = subprocess.run(["pgrep", "-f", "llama-server"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        if r.returncode != 0:
            return []
        pids = [int(p) for p in r.stdout.split() if p.strip().isdigit()]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    return [pid for pid in pids if is_ollama_runner(pid)]

def ollama_state():
    runners = []
    for pid in ollama_runner_pids():
        rss = rss_of(pid)
        if rss is not None:
            runners.append({"pid": pid, "rssKb": rss})
    ps_text = ollama_api("/api/ps")
    if not runners and ps_text is None:
        return None
    # /api/ps keeps listing models after their runners die externally, so
    # names are only shown when every listed model has a live runner.
    listed = parse_ollama_ps(ps_text) if runners and ps_text else []
    models = listed if len(listed) == len(runners) else []
    return {"runners": runners,
            "totalKb": sum(r["rssKb"] for r in runners),
            "models": models}

def unload_ollama_runners():
    """SIGTERM, short grace, SIGKILL survivors. Only ollama-managed runners;
    the server itself is never touched. Every kill re-verifies identity
    first, and runners that survive everything are excluded from the freed
    total (reported as stuck). The next inference reloads transparently."""
    held = {}
    for pid in ollama_runner_pids():
        if not is_ollama_runner(pid):
            continue
        rss = rss_of(pid) or 0
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            continue
        held[pid] = rss
    if not held:
        return {"freedKb": 0, "count": 0, "stuck": 0}
    deadline = time.monotonic() + 3
    def alive(pid):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    pending = [p for p in held if alive(p)]
    while pending and time.monotonic() < deadline:
        time.sleep(0.1)
        pending = [p for p in pending if alive(p)]
    for pid in pending:
        if not is_ollama_runner(pid):
            del held[pid]
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            del held[pid]
    time.sleep(0.5)
    freed, count, stuck = 0, 0, 0
    for pid, rss in held.items():
        if alive(pid) and is_ollama_runner(pid):
            stuck += 1
            continue
        freed += rss
        count += 1
    return {"freedKb": freed, "count": count, "stuck": stuck}

def runner_cmdline(pid):
    try:
        r = subprocess.run(["ps", "-o", "args=", "-p", str(pid)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        if r.returncode != 0:
            return None
        return r.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return None

def is_ollama_runner(pid):
    """Identity check, re-run immediately before every kill: pids can be
    recycled, so 'matched a minute ago' is not proof enough to signal.
    Strictly safer than pkill -f, which never rechecks."""
    args = runner_cmdline(pid)
    return args is not None and "llama-server" in args and ".ollama/models" in args

def run_hook(abs_path, timeout_s=10):
    t0 = time.perf_counter()
    try:
        r = subprocess.run(["bash", abs_path], input="", timeout=timeout_s,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
        return (time.perf_counter() - t0) * 1000, r.returncode
    except (OSError, subprocess.TimeoutExpired):
        return (time.perf_counter() - t0) * 1000, None

def cmd_bench(args=None):
    root = self_root()
    if not root:
        missing_data("bench")
        return False
    quick = bool(getattr(args, "quick", False))
    compare = bool(getattr(args, "compare", False))
    runs = 1 if quick else 3
    print(f"[harness] bench - {runs} run{'s' if runs > 1 else ''} per hook (tokens are estimates, ~4 chars each)")
    ok = True
    t0 = time.perf_counter()
    subprocess.run([sys.executable, os.path.realpath(__file__), "--version"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cold = (time.perf_counter() - t0) * 1000
    cold_ok = cold < 1500
    if not cold_ok:
        ok = False
    print(f"  cold-start {cold:.0f}ms (want <1500ms) {'ok' if cold_ok else 'FAIL'}")
    hooks = list_hooks(root)
    if not hooks:
        print("  hooks: none found FAIL")
        ok = False
    hook_ms = {}
    for h in hooks:
        total, status = 0.0, 0
        for _ in range(runs):
            ms, st = run_hook(os.path.join(root, h))
            total += ms
            if st != 0:
                status = st
        mean = total / runs
        hook_ms[h] = round(mean, 1)
        good = status == 0
        if not good:
            ok = False
        mark = "FAIL" if not good else ("slow" if mean > 2000 else "ok")
        print(f"  hook {os.path.basename(h)} mean {mean:.0f}ms exit {status} {mark}")
    skills = list_skills(root)
    total_tok = sum(s["tokens"] for s in skills)
    skills_ok = bool(skills) and total_tok < 50000
    if not skills_ok:
        ok = False
    for s in skills:
        print(f"  skill {s['name']} ~{fmt_tok(s['tokens'])}")
    print(f"  skills {len(skills)} files ~{fmt_tok(total_tok)} (want <50k) {'ok' if skills_ok else 'FAIL'}")
    t0 = time.perf_counter()
    adapters = list_adapters(root)
    valid = sum(1 for a in adapters if a["json"])
    adapter_ms = (time.perf_counter() - t0) * 1000
    ad_ok = bool(adapters) and valid == len(adapters)
    if not ad_ok:
        ok = False
    for a in adapters:
        if not a["json"]:
            print(f"  adapter {a['name']}: {a['error']} FAIL")
    print(f"  adapters {valid}/{len(adapters)} valid in {adapter_ms:.0f}ms {'ok' if ad_ok else 'FAIL'}")
    ol = ollama_state()
    ollama = None
    if ol is None:
        print("  ollama: no local server detected")
    else:
        names = ", ".join(m["name"] for m in ol["models"])
        print(f"  ollama {len(ol['runners'])} resident ~{fmt_mem(ol['totalKb'])}{f' ({names})' if names else ''}")
        ollama = {"runners": len(ol["runners"]), "rssKb": ol["totalKb"],
                  "models": [m["name"] for m in ol["models"]]}
    baseline = {"version": VERSION, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "platform": platform.system(), "arch": platform.machine(),
                "runtime": "python " + sys.version.split()[0],
                "coldStartMs": round(cold, 1), "hooks": hook_ms,
                "skillTokens": total_tok, "adapterMs": round(adapter_ms, 1),
                "ollama": ollama}
    bfile = os.path.join(os.getcwd(), ".harness", "bench.json")
    if compare:
        prev = read_text(bfile)
        if prev is None:
            print("  compare: no baseline yet, saving current")
        else:
            try:
                p = json.loads(prev)

                def measurement(value):
                    return type(value) in (int, float) and 0 <= value <= sys.float_info.max

                if not isinstance(p, dict) or not measurement(p.get("coldStartMs")):
                    raise ValueError("invalid cold-start measurement")
                hooks = p.get("hooks", {})
                if not isinstance(hooks, dict) or not all(measurement(v) for v in hooks.values()):
                    raise ValueError("invalid hook measurements")
                if "skillTokens" in p and not measurement(p["skillTokens"]):
                    raise ValueError("invalid skill tokens")

                def d(c, o):
                    diff = round(c - o, 1)
                    return f"{c} (was {o}, {'+' if diff > 0 else ''}{diff})"
                print(f"  compare cold-start {d(baseline['coldStartMs'], p['coldStartMs'])}ms")
                for h, ms in hook_ms.items():
                    if p.get("hooks", {}).get(h) is not None:
                        print(f"  compare hook {os.path.basename(h)} {d(ms, p['hooks'][h])}ms")
                if p.get("skillTokens") is not None:
                    print(f"  compare skills ~{fmt_tok(total_tok)} (was ~{fmt_tok(p['skillTokens'])})")
            except ValueError:
                print("  compare: baseline corrupt, overwriting")
    try:
        write_project_file(bfile, json.dumps(baseline, indent=2), os.path.exists(bfile))
        print("[harness] baseline saved to .harness/bench.json")
    except OSError:
        print("[harness] FAIL - could not write .harness/bench.json")
        return False
    return ok

SECRET_RE = [re.compile(p) for p in [
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"AKIA[0-9A-Z]{16}",
    r"ghp_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]+",
    r"xox[bap]-[A-Za-z0-9-]+",
]]


def looks_like_pem(line):
    return "-----BEGIN" in line and "PRIVATE KEY-----" in line

def scan_staged():
    hits = []
    try:
        # errors="replace": a staged non-utf8 file must not crash the scan
        # (strings mode decodes with the locale codec by default; the node
        # twin is inherently lossy-safe, so graceful is the intent).
        r = subprocess.run(["git", "diff", "--cached", "--no-color"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=30)
        out = r.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return hits
    fname, line = "", 0
    in_hunk = False
    for l in out.split("\n"):
        if l.startswith("+++ b/"):
            fname, line, in_hunk = l[6:], 0, False
            continue
        # hunk headers carry the real new-file line number; context lines
        # advance it too, or reported positions drift into wrong code.
        hm = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", l)
        if hm:
            line, in_hunk = int(hm.group(1)), True
            continue
        if not in_hunk:
            continue
        if l.startswith("+") and not l.startswith("+++"):
            if looks_like_pem(l) or any(p.search(l) for p in SECRET_RE):
                hits.append((fname, line))
            line += 1
        elif l.startswith(" "):
            line += 1
    return hits

def fmt_age(ts):
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        ago = time.time() - dt.timestamp()
    except (ValueError, TypeError):
        return "unknown age"
    if ago < 0:
        return "unknown age"
    mins = int(ago // 60)
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{mins}m ago"
    h = mins // 60
    if h < 48:
        return f"{h}h ago"
    return f"{h // 24}d ago"

def cmd_status():
    """Project snapshot: init state, memory, findings, baseline, install.
    Reads only; never fails, missing pieces are reported as missing."""
    cwd = os.getcwd()
    hdir = os.path.join(cwd, ".harness")
    print("[harness] status")
    print("Project")
    if os.path.isfile(os.path.join(hdir, "config.json")):
        init_state = "yes"
    elif os.path.isdir(hdir):
        init_state = "partial (.harness/ without config.json)"
    else:
        init_state = "no"
    suffix = " (run harness init)" if init_state == "no" else ""
    print(f"  initialized: {init_state}{suffix}")
    mem = read_text(os.path.join(cwd, "MEMORY.md"))
    if mem is None:
        print("  MEMORY.md: missing")
    else:
        print(f"  MEMORY.md: ~{fmt_tok(est_tokens(mem))} tokens")
    try:
        findings = len([f for f in os.listdir(os.path.join(cwd, "research", "findings"))
                        if f.endswith(".md")])
    except OSError:
        findings = 0
    print(f"  research findings: {findings}")
    btext = read_text(os.path.join(hdir, "bench.json"))
    if btext is None:
        print("  last benchmark: none yet (run harness bench)")
    else:
        try:
            b = json.loads(btext)
            cold = f", cold-start {b['coldStartMs']}ms" if isinstance(b.get("coldStartMs"), (int, float)) else ""
            print(f"  last benchmark: {fmt_age(b.get('ts'))}{cold}")
        except (ValueError, TypeError, AttributeError):
            print("  last benchmark: baseline corrupt (run harness bench)")
    opts = read_optimizations(cwd)
    on = sum(1 for o in OPTIMIZATIONS if opts.get(o["name"]))
    print(f"  optimizations: {on}/{len(OPTIMIZATIONS)} on")
    ol = ollama_state()
    if ol is None:
        print("  local models: ollama not detected")
    else:
        names = ", ".join(m["name"] for m in ol["models"])
        print(f"  local models: {len(ol['runners'])} resident ~{fmt_mem(ol['totalKb'])}{f' ({names})' if names else ''}")
    root = self_root()
    if root is None:
        print("[harness] status - cannot locate install")
        return True
    print("Install")
    print(f"  version: {VERSION}")
    skills = list_skills(root)
    print(f"  skills: {len(skills)} (~{fmt_tok(sum(s['tokens'] for s in skills))} tokens)")
    hooks = list_hooks(root)
    print(f"  hooks: {len(hooks)} ({sum(1 for h in hooks if is_exec(os.path.join(root, h)))} executable)")
    adapters = list_adapters(root)
    print(f"  adapters: {sum(1 for a in adapters if a['json'])}/{len(adapters)} valid")
    return True

def cmd_doctor(args=None):
    root = self_root()
    if not root:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "failures": [missing_data_message("doctor")],
                              "warnings": [], "version": VERSION}))
        else:
            missing_data("doctor")
        return False
    fix = bool(getattr(args, "fix", False))
    strict = bool(getattr(args, "strict", False))
    as_json = bool(getattr(args, "json", False))
    state = {"ok": True}
    jFails, jWarns = [], []
    def fail(s):
        state["ok"] = False
        if as_json:
            jFails.append(s)
            return
        print(s)
    def warn(s):
        if as_json:
            jWarns.append(s)
            if strict:
                state["ok"] = False
            return
        print(s)
        if strict:
            state["ok"] = False
    # machine-readable mode: info lines would corrupt the JSON, so they go
    # to a buffer while fail/warn capture above; only the final object
    # reaches real stdout (crash paths exit the process, so no restore needed).
    _real_stdout = sys.stdout
    if as_json:
        sys.stdout = io.StringIO()
    skills = list_skills(root)
    bad_fm = [s["name"] for s in skills if not s["fm_ok"]]
    if not skills:
        fail("[harness] FAIL - skills: none found")
    elif bad_fm:
        fail(f"[harness] FAIL - skills frontmatter missing name/description: {', '.join(bad_fm)}")
    else:
        print(f"[harness] ok - skills: {len(skills)} checked, frontmatter ok")
    hooks = list_hooks(root)

    def read_regular_text(file):
        return read_utf8_text(file) if os.path.isfile(file) else None

    man_file = os.path.join(os.getcwd(), ".harness", "config.json")
    man = read_regular_text(man_file)
    perf_off = read_disabled_by_perf(man)
    noexec = [h for h in hooks if not is_exec(os.path.join(root, h))]
    skipped_perf = [h for h in noexec if h in perf_off]
    repairable = [h for h in noexec if h not in perf_off]
    if skipped_perf:
        print(f"[harness] info - left disabled by optimize: {', '.join(skipped_perf)}")
    if repairable:
        if fix:
            repaired = 0
            for h in repairable:
                try:
                    os.chmod(os.path.join(root, h), 0o755)
                    if is_exec(os.path.join(root, h)):
                        repaired += 1
                except OSError:
                    pass
            still = [h for h in hooks if not is_exec(os.path.join(root, h)) and h not in perf_off]
            if not still:
                print(f"[harness] ok - hooks: repaired exec on {repaired}, {len(hooks) - len(skipped_perf)} executable")
            else:
                fail(f"[harness] FAIL - hooks not executable: {', '.join(still)}")
        else:
            fail(f"[harness] FAIL - hooks not executable (run --fix): {', '.join(repairable)}")
    elif not hooks:
        fail("[harness] FAIL - hooks: none found")
    else:
        skipped = f" ({len(skipped_perf)} disabled by optimize)" if skipped_perf else ""
        print(f"[harness] ok - hooks: {len(hooks) - len(skipped_perf)} executable{skipped}")
    adapters = list_adapters(root)
    bad = [a for a in adapters if not a["json"]]
    if not adapters:
        fail("[harness] FAIL - adapters: none found")
    elif bad:
        fail("[harness] FAIL - adapters invalid: " + ", ".join(f"{a['name']} ({a['error']})" for a in bad))
    else:
        print(f"[harness] ok - adapters: {len(adapters)}/{len(adapters)} valid")
    tpl_bad = []
    for a in adapters:
        if not a["json"] or not a["json"].get("transpile"):
            continue
        if not re.fullmatch(r"[a-z0-9-]+", a["name"]):
            continue
        f = os.path.join(root, "adapters", a["name"], "transpile.sh")
        if not os.path.isfile(f):
            tpl_bad.append(f"{a['name']} (missing transpile.sh)")
            continue
        if not is_exec(f):
            if fix:
                try:
                    os.chmod(f, 0o755)
                except OSError:
                    pass
            if not is_exec(f):
                tpl_bad.append(f"{a['name']} (transpile.sh not executable)")
    if tpl_bad:
        fail(f"[harness] FAIL - adapter transpilers: {', '.join(tpl_bad)}")
    elif any(a["json"] and a["json"].get("transpile") for a in adapters):
        print("[harness] ok - adapter transpilers executable")

    if man is None:
        try:
            os.lstat(man_file)
        except FileNotFoundError:
            print("[harness] info - project not initialized here (run harness init)")
        except OSError:
            fail("[harness] FAIL - project: .harness/config.json unreadable")
        else:
            fail("[harness] FAIL - project: .harness/config.json unreadable")
    else:
        try:
            manifest = json.loads(man)
            if isinstance(manifest.get("pendingInit"), list):
                fail("[harness] FAIL - project installation incomplete; rerun harness init")
            files = manifest.get("files", [])
            if not isinstance(files, list):
                raise ValueError("invalid project file list")
            unavailable = []
            modified = []
            for f in files:
                rel = f if isinstance(f, str) else f["path"]
                abs_path = os.path.join(os.getcwd(), rel)
                if not os.path.isfile(abs_path):
                    unavailable.append(rel)
                    continue
                if isinstance(f, str):
                    continue
                text = read_utf8_text(abs_path)
                if text is None:
                    unavailable.append(rel)
                elif sha256(text) != f.get("sha"):
                    modified.append(rel)
            if unavailable:
                fail(f"[harness] FAIL - project init files missing or unreadable: {', '.join(unavailable)}")
            if modified:
                fail(f"[harness] FAIL - project files modified: {', '.join(modified)} (delete + migrate to restore, or keep your edit)")
            if not unavailable and not modified:
                print(f"[harness] ok - project: {len(files)}/{len(files)} init files present, hashes match")
            added = skill_pins(manifest)
            added_bad = [r for r in (verify_added_skill(os.getcwd(), a) for a in added) if r]
            if added_bad:
                fail(f"[harness] FAIL - added skills: {', '.join(added_bad)}")
            elif added:
                print(f"[harness] ok - added skills: {len(added)} verified")
        except (ValueError, AttributeError, KeyError, TypeError):
            fail("[harness] FAIL - project: .harness/config.json corrupt")

    mem = read_regular_text(os.path.join(os.getcwd(), "MEMORY.md"))
    ag = read_regular_text(os.path.join(os.getcwd(), "AGENTS.md"))
    if mem is not None or ag is not None:
        print(f"[harness] info - project context ~{fmt_tok(est_tokens((mem or '') + (ag or '')))} tokens (AGENTS.md + MEMORY.md)")
    if mem is not None:
        t = est_tokens(mem)
        if t > 4000:
            warn(f"[harness] warn - MEMORY.md ~{fmt_tok(t)} tokens (run harness optimize)")
        else:
            print(f"[harness] ok - memory: MEMORY.md ~{fmt_tok(t)} tokens")
    ol = ollama_state()
    if ol is not None:
        names = ", ".join(m["name"] for m in ol["models"])
        print(f"[harness] info - local models: {len(ol['runners'])} resident ~{fmt_mem(ol['totalKb'])}{f' ({names})' if names else ''}")
        if len(ol["runners"]) > 1:
            warn(f"[harness] warn - {len(ol['runners'])} local models resident (switching residue?) - harness optimize unloads them")
    try:
        in_repo = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        in_repo = False
    if not in_repo:
        print("[harness] info - security: not a git repo, staged scan skipped")
    else:
        hits = scan_staged()
        if hits:
            shown = ", ".join(f"{f}:{n}" for f, n in hits[:5])
            fail(f"[harness] FAIL - security: possible secrets in staged ({len(hits)}): {shown} - unstage and remove them")
        else:
            print("[harness] ok - security: no secrets in staged")
    if as_json:
        sys.stdout = _real_stdout
        print(json.dumps({"ok": state["ok"], "failures": jFails,
                          "warnings": jWarns, "version": VERSION}, indent=2))
    return state["ok"]

def read_utf8_text(path, *, newline=""):
    try:
        return read_text(path, newline=newline)
    except UnicodeDecodeError:
        return None

def plan_prune(text, budget):
    before = est_tokens(text)
    if before <= budget:
        return text, []
    lines = text.split("\n")
    kept = []
    max_characters = budget * CHARS_PER_TOKEN
    characters = 0
    for line in lines:
        characters += len(line) + (1 if kept else 0)
        if len(kept) >= 10 and characters > max_characters:
            break
        kept.append(line)
    rest = lines[len(kept):]
    if not rest or rest == [""]:
        return text, []
    # Splitting on LF leaves a boundary CR and possibly a final empty field.
    if rest[-1] == "":
        rest.pop()
    return "\n".join(kept).removesuffix("\r"), rest


def archive_entry(rest):
    stamp = time.strftime("%Y-%m-%d", time.gmtime())
    return f"\n## pruned {stamp}\n\n" + "\n".join(rest) + "\n" if rest else ""


def prune_file(abs_path, budget):
    text = read_utf8_text(abs_path)
    if text is None:
        return None
    kept, rest = plan_prune(text, budget)
    if rest:
        archive = os.path.splitext(abs_path)[0] + ".archive.md"
        try:
            with open(archive, "a", encoding="utf-8") as f:
                f.write(archive_entry(rest))
            with open(abs_path, "w", encoding="utf-8") as f:
                f.write(kept)
        except OSError:
            return None
    return {"before": est_tokens(text), "after": est_tokens(kept), "moved": len(rest)}


def preview_prune(mem, opts):
    text = read_utf8_text(mem)
    archive = os.path.splitext(mem)[0] + ".archive.md"
    prior = read_utf8_text(archive) if os.path.exists(archive) else ""
    if text is None or prior is None:
        print("[harness] cannot preview unreadable memory or archive")
        return False
    kept, rest = (text, []) if opts.get("prune-memory") is False else plan_prune(text, 2000)
    projected = prior + archive_entry(rest)
    lines = projected.count("\n") + int(bool(projected) and not projected.endswith("\n"))
    dropped = 0 if opts.get("archive-rotate") is False else max(0, lines - 500)
    print(f"[harness] preview - ~{est_tokens(text)} -> ~{est_tokens(kept)} tokens, "
          f"{len(rest)} line{'s' if len(rest) != 1 else ''} to archive, {dropped} archive lines to drop")
    return True


def cmd_memory_prune():
    """prune MEMORY.md + rotate its archive, nothing else. optimize layers
    hook timing, exec repair, ollama unload and the skill report on top."""
    return with_memory_lock("prune", prune_project_memory)


def prune_project_memory(preview=False):
    cwd = os.getcwd()
    opts = read_optimizations(cwd)
    mem = next((os.path.join(cwd, f) for f in ["MEMORY.md", os.path.join(".kiro", "MEMORY.md")]
                if os.path.exists(os.path.join(cwd, f))), None)
    if not mem:
        print("[harness] optimize - no MEMORY.md here (run harness init)")
        return True
    if preview:
        return preview_prune(mem, opts)
    if opts.get("prune-memory", True) is False:
        text = read_utf8_text(mem)
        if text is None:
            print("[harness] FAIL - cannot read MEMORY.md as UTF-8")
            return False
        print(f"[harness] info - prune-memory off, MEMORY.md ~{fmt_tok(est_tokens(text))} (enable: harness optimizations enable prune-memory)")
    else:
        r = prune_file(mem, 2000)
        if not r:
            print("[harness] FAIL - optimize: could not prune MEMORY.md")
            return False
        if r["moved"] == 0:
            if r["before"] <= 2000:
                print(f"[harness] ok - memory ~{fmt_tok(r['before'])} - under 2k budget, nothing to do")
            else:
                print(f"[harness] ok - memory ~{fmt_tok(r['before'])} - over budget but kept (first ten lines protected, archive manually)")
        else:
            print(f"[harness] ok - memory ~{fmt_tok(r['before'])} -> ~{fmt_tok(r['after'])}, {r['moved']} lines archived")
            refresh_manifest_sha(cwd, os.path.relpath(mem, cwd))
    if opts.get("archive-rotate", True) is not False:
        base, _ext = os.path.splitext(mem)
        archive = base + ".archive.md"
        text = read_utf8_text(archive)
        if text is not None:
            lines = text.split("\n")
            line_count = len(lines) - 1 if lines[-1] == "" else len(lines)
            if line_count > 500:
                trimmed = lines[line_count - 500:]
                try:
                    with open(archive, "w", encoding="utf-8") as f:
                        f.write("\n".join(trimmed))
                    print(f"[harness] ok - archive rotated: {line_count} -> 500 lines (oldest dropped)")
                except OSError:
                    print("[harness] warn - could not rotate archive")
    return True

def cmd_optimize(args=None):
    root = self_root()
    if not root:
        missing_data("optimize")
        return False
    cwd = os.getcwd()
    if not cmd_memory_prune():
        return False
    opts = read_optimizations(cwd)
    repaired = 0
    for h in list_hooks(root):
        abs_path = os.path.join(root, h)
        if not is_exec(abs_path):
            try:
                os.chmod(abs_path, 0o755)
                if is_exec(abs_path):
                    repaired += 1
            except OSError:
                pass
    if repaired:
        print(f"[harness] ok - repaired exec on {repaired} hooks")
    if opts.get("fast-hooks", True) is not False:
        times = {}
        for h in list_hooks(root):
            total = 0.0
            for _ in range(3):
                ms, _st = run_hook(os.path.join(root, h))
                total += ms
            times[h] = round(total / 3, 1)
        slow = slow_hooks(times, 2000)
        if slow:
            man_file = os.path.join(cwd, ".harness", "config.json")
            man = {"version": VERSION, "harness": [], "files": []}
            man_text = read_text(man_file)
            if man_text is not None:
                try:
                    man = json.loads(man_text)
                except (ValueError, AttributeError):
                    pass
                if not isinstance(man, dict):
                    man = {"version": VERSION, "harness": [], "files": []}
            disabled = set(x for x in (man.get("disabledByPerf", []) or []) if isinstance(x, str))
            dropped = 0
            for h in slow:
                try:
                    os.chmod(os.path.join(root, h), 0o644)
                    disabled.add(h)
                    dropped += 1
                except OSError:
                    pass
            man["disabledByPerf"] = sorted(disabled)
            try:
                os.makedirs(os.path.dirname(man_file), exist_ok=True)
                with open(man_file, "w", encoding="utf-8") as f:
                    json.dump(man, f, indent=2)
            except OSError:
                print("[harness] warn - could not record disabled hooks")
            print(f"[harness] ok - fast-hooks: disabled {dropped} slow hook(s) over 2s mean: {', '.join(slow)} (re-enable: harness instinct enable <name>)")
    skills = list_skills(root)
    total = sum(s["tokens"] for s in skills)
    top = max(skills, key=lambda s: s["tokens"]) if skills else None
    extra = f", largest {top['name']} ~{fmt_tok(top['tokens'])}" if top else ""
    print(f"[harness] ok - skills {len(skills)} files ~{fmt_tok(total)} total{extra}")
    freed = unload_ollama_runners()
    report_unload(freed)
    return True

def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def strip_fm(text):
    # same fence rule as parse_frontmatter, else a file ending at the
    # closing fence keeps two frontmatter blocks after strip.
    return re.sub(r"^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)", "", text, count=1)

def hook_filename(rel):
    return os.path.basename(os.path.dirname(rel)) + "--" + os.path.basename(rel)

def hook_blurb(root, rel):
    text = read_text(os.path.join(root, rel))
    if text is None:
        return rel
    for line in text.split("\n"):
        if line.startswith("# ") and not line.startswith("#!"):
            return line[2:]
    return rel

OPENCODE_PLUGIN = """// harness opencode plugin: wires .harness/hooks into tool events.
// guard blocks by throwing (opencode plugin pattern); check runs best-effort.
import { spawnSync } from "node:child_process";
import path from "node:path";

function runHook(directory, script, input) {
  const r = spawnSync("bash", [path.join(directory, ".harness", "hooks", script)], {
    input: input === undefined ? undefined : JSON.stringify(input),
    encoding: "utf8",
    timeout: 10000,
    cwd: directory,
  });
  return typeof r.status === "number" ? r.status : 1;
}

export const HarnessPlugin = async ({ directory }) => ({
  "tool.execute.before": async (input, output) => {
    // opencode passes the command in the second arg (output.args); the first
    // arg carries only tool/session/call IDs.
    const args = (output && output.args) || {};
    const seen = { tool: input && input.tool, args };
    if (runHook(directory, "pre-tool--guard.sh", seen) === 2) {
      throw new Error("Blocked by harness guard (possible prompt injection or secret).");
    }
  },
  "tool.execute.after": async () => {
    runHook(directory, "post-edit--check.sh");
  },
});
"""

AUTO_MARKERS = {"claude": ".claude", "cursor": ".cursor", "opencode": "opencode.json",
                "codex": ".agents", "kiro-cli": ".kiro", "kiro-desktop": ".kiro",
                "aider": ".aider.conf.yml", "cline": ".clinerules", "generic": ""}

def write_project_file(file, text, replace, executable=False, *, newline=None):
    parent = os.path.dirname(file)
    os.makedirs(parent, exist_ok=True)
    if not replace:
        stream = open(file, "x", encoding="utf-8", newline=newline)
        try:
            with stream:
                stream.write(text)
                if executable:
                    os.chmod(file, 0o755)
        except OSError:
            os.unlink(file)
            raise
        return
    mode = 0o755 if executable else stat.S_IMODE(os.stat(file).st_mode)
    with tempfile.TemporaryDirectory(prefix=".harness-write-", dir=parent) as stage:
        temp = os.path.join(stage, "file")
        with open(temp, "w", encoding="utf-8", newline=newline) as stream:
            stream.write(text)
        os.chmod(temp, mode)
        os.replace(temp, file)


def cmd_init(args=None):
    root = self_root()
    if not root:
        missing_data("init")
        return False
    migrate = bool(getattr(args, "migrate", False))
    dry = bool(getattr(args, "dry_run", False))
    force_all = bool(getattr(args, "force", False))
    raw = getattr(args, "harness", "auto") or "auto"
    if raw.startswith("--"):
        # argparse swallows `init --harness --force` as a harness named --force
        print("[harness] init - --harness needs a name (harness init --harness claude)")
        return False
    explicit = [s.strip() for s in raw.split(",") if s.strip()] if raw != "auto" else []
    adapters = [a for a in list_adapters(root) if a["json"]]
    by_name = {a["name"]: a for a in adapters}
    for c in list_adapters(os.getcwd(), os.path.join(".harness", "adapters")):
        by_name[c["name"]] = c
    cwd = os.getcwd()
    man_file = os.path.join(cwd, ".harness", "config.json")
    prior = read_text(man_file)
    prior_state = {}
    if prior is not None:
        try:
            parsed = json.loads(prior)
            if isinstance(parsed, dict):
                prior_state = parsed
        except ValueError:
            pass
    pending = prior_state.get("pendingInit")
    if prior is not None and not isinstance(pending, list) and not migrate and not dry and not force_all:
        print("[harness] init - already initialized here (use --migrate to fill gaps)")
        return False
    previous_names = prior_state.get("harness")
    prior_harness = [n for n in previous_names if isinstance(n, str) and n in by_name] if isinstance(previous_names, list) else []
    if explicit:
        unknown = [n for n in explicit if n not in by_name]
        if unknown:
            print(f"[harness] init - unknown harness: {', '.join(unknown)} (try: harness adapter list)")
            return False
        names = explicit
    elif isinstance(pending, list):
        if any(not isinstance(name, str) or name not in by_name for name in pending):
            print("[harness] init - pending adapter unavailable; select an adapter with --harness")
            return False
        names = pending
    elif migrate and prior_harness:
        names = prior_harness
    else:
        names = [a["name"] for a in adapters
                 if (AUTO_MARKERS.get(a["name"], "") or "") and os.path.exists(os.path.join(os.getcwd(), AUTO_MARKERS[a["name"]]))]
    for name in names:
        adapter = by_name[name]
        if adapter["json"] is None:
            print(f"[harness] init - adapter {name}: {adapter['error']}")
            return False
    tracked = set()
    prior_files = []
    if isinstance(prior_state.get("files"), list):
        for entry in prior_state["files"]:
            if isinstance(entry, str):
                tracked.add(entry)
            elif isinstance(entry, dict) and isinstance(entry.get("path"), str):
                tracked.add(entry["path"])
            else:
                continue
            prior_files.append(entry)
    written, skipped, planned = [], [], []
    recorded = {}
    for f in prior_files:
        if not isinstance(f, str) and f.get("sha"):
            recorded[f.get("path", "")] = f["sha"]
    failed = False
    memory_paths = {"MEMORY.md"}
    def put(rel, content, exec=False, force=False):
        nonlocal failed
        abs_path = os.path.join(cwd, rel)
        exists = os.path.exists(abs_path)
        overwriting = force and rel in tracked
        if exists and not force and force_all and rel not in memory_paths:
            want = recorded.get(rel)
            current = read_utf8_text(abs_path) if want is not None else None
            overwriting = current is not None and sha256(current) == want
            if not dry and want is not None and not overwriting:
                print(f"[harness] init - {rel} edited by you, keeping (delete it to force overwrite)")
        if dry:
            action = "write" if not exists else ("overwrite" if overwriting else "skip")
            planned.append({"rel": rel, "action": action})
            if action == "skip":
                skipped.append(rel)
            else:
                written.append({"path": rel, "sha": sha256(content)})
            return
        if not overwriting and exists:
            skipped.append(rel)
            return
        try:
            write_project_file(abs_path, content, exists, exec)
            written.append({"path": rel, "sha": sha256(content)})
        except OSError:
            failed = True
            print(f"[harness] init - could not write {rel}")
    agents_src = None
    if read_optimizations(cwd).get("slim-agents", True) is False:
        agents_src = read_text(os.path.join(root, "AGENTS.md"))
    else:
        agents_src = read_text(os.path.join(root, "templates", "AGENTS.project.md"))
        if agents_src is None:
            agents_src = read_text(os.path.join(root, "AGENTS.md"))
    mem_src = read_text(os.path.join(root, "templates", "MEMORY.project.md"))
    dests = {}
    if agents_src is not None:
        dests["AGENTS.md"] = agents_src
    if mem_src is not None:
        dests["MEMORY.md"] = mem_src
    for n in names:
        j = by_name[n]["json"]
        if j.get("memoryPath") and mem_src is not None:
            memory_paths.add(j["memoryPath"])
            dests[j["memoryPath"]] = mem_src
        if j.get("agentsPath") and agents_src is not None:
            dests[j["agentsPath"]] = agents_src
    for rel, content in dests.items():
        put(rel, content)
    bodies = {}
    for s in list_skills(root):
        t = read_text(s["file"])
        if t is not None:
            bodies[s["name"]] = t
    hooks = list_hooks(root)
    for n in names:
        sp = by_name[n]["json"]["skillPath"]
        if not sp:
            print(f"[harness] init - {n}: fill in skillPath in its adapter.json first")
            continue
        if n == "cursor":
            for name, body in bodies.items():
                fm = parse_frontmatter(body)
                desc = re.sub(r"\s+", " ", fm["desc"] if fm else name)
                put(f"{sp}/{name}.mdc",
                    f"---\ndescription: {desc}\nalwaysApply: false\n---\n\n{strip_fm(body)}\n")
        elif n == "kiro-desktop":
            for name, body in bodies.items():
                fm = parse_frontmatter(body)
                desc = re.sub(r"\s+", " ", fm["desc"] if fm else name)
                put(f"{sp}/{name}.md",
                    f"---\ninclusion: auto\nname: {name}\ndescription: {desc}\n---\n\n{strip_fm(body)}\n")
        elif n == "cline":
            for name, body in bodies.items():
                put(f"{sp}/{name}.md", f"# {name}\n\n{strip_fm(body)}\n")
            lines = [f"- `.harness/hooks/{hook_filename(h)}`: {hook_blurb(root, h)}" for h in hooks]
            put(f"{sp}/00-harness-instincts.md",
                "# Harness instincts\n\nThis adapter installs instructions only. Review these project scripts before using them. Guard and plan checks read tool input on stdin.\n\n"
                + "\n".join(lines) + "\n")
        elif sp.endswith(".md"):
            content = "\n\n---\n\n".join(f"# {name}\n\n{body}" for name, body in bodies.items()) + "\n"
            put(sp, content)
        else:
            for name, body in bodies.items():
                put(f"{sp}/{name}/SKILL.md", body)
    if "aider" in names:
        if not os.path.exists(os.path.join(cwd, ".aider.conf.yml")):
            put(".aider.conf.yml", "# written by harness init\nread: CONVENTIONS.md\n")
        elif ".aider.conf.yml" not in tracked:
            print("[harness] init - .aider.conf.yml exists, add read: CONVENTIONS.md manually")
    copied = []
    def copy_hook(rel):
        text = read_text(os.path.join(root, rel))
        if text is None:
            return
        base = hook_filename(rel)
        put(os.path.join(".harness", "hooks", base), text, True)
        copied.append(base)
    for h in hooks:
        copy_hook(h)
    copy_hook(os.path.join("security", "audit.sh"))
    if "claude" in names:
        rel = os.path.join(".claude", "settings.json")
        if not os.path.exists(os.path.join(cwd, rel)):
            def entry(base, matcher, timeout):
                return {"matcher": matcher,
                        "hooks": [{"type": "command", "command": f"./.harness/hooks/{base}", "timeout": timeout}]}
            find = next((c for c in copied if c.endswith("session-start--hydrate.sh")), None)
            hj = {}
            if find:
                hj["SessionStart"] = [entry(find, "*", 15)]
            find = next((c for c in copied if c.endswith("pre-tool--guard.sh")), None)
            if find:
                hj["PreToolUse"] = [entry(find, "Bash|Edit|Write", 5)]
            find = next((c for c in copied if c.endswith("post-edit--check.sh")), None)
            if find:
                hj["PostToolUse"] = [entry(find, "Edit|Write", 5)]
            put(rel, json.dumps({"hooks": hj}, indent=2) + "\n")
        elif rel.replace(os.sep, "/") not in tracked:
            print("[harness] init - .claude/settings.json exists, merge hooks manually (see docs/cli.md)")
    def find_hook(sfx):
        return next((c for c in copied if c.endswith(sfx)), None)
    if "cursor" in names:
        rel = os.path.join(".cursor", "hooks.json")
        if not os.path.exists(os.path.join(cwd, rel)):
            def centry(base, timeout):
                return {"command": f".harness/hooks/{base}", "timeout": timeout}
            ch = {}
            hyd = find_hook("session-start--hydrate.sh")
            grd = find_hook("pre-tool--guard.sh")
            chk = find_hook("post-edit--check.sh")
            if hyd:
                ch["sessionStart"] = [centry(hyd, 15)]
            if grd:
                ch["preToolUse"] = [centry(grd, 5)]
            if chk:
                ch["afterFileEdit"] = [centry(chk, 5)]
            put(rel, json.dumps({"version": 1, "hooks": ch}, indent=2) + "\n")
        elif rel.replace(os.sep, "/") not in tracked:
            print("[harness] init - .cursor/hooks.json exists, merge hooks manually (see docs/cli.md)")
    if "kiro-cli" in names or "kiro-desktop" in names:
        def kentry(nm, trigger, base, timeout):
            return {"name": nm, "trigger": trigger,
                    "action": {"type": "command", "command": f"./.harness/hooks/{base}"},
                    "timeout": timeout}
        hyd = find_hook("session-start--hydrate.sh")
        grd = find_hook("pre-tool--guard.sh")
        chk = find_hook("post-edit--check.sh")
        if hyd:
            put(os.path.join(".kiro", "hooks", "session-hydrate.json"), json.dumps({
                "version": "v1",
                "hooks": [
                    kentry("harness hydrate on session start", "SessionStart", hyd, 15),
                    kentry("harness hydrate on agent spawn", "Agent Spawn", hyd, 15),
                ]}, indent=2) + "\n")
        if grd:
            put(os.path.join(".kiro", "hooks", "pre-tool-guard.json"), json.dumps({
                "version": "v1",
                "hooks": [kentry("harness pre-tool guard", "Pre Tool Use", grd, 5)]}, indent=2) + "\n")
        if chk:
            put(os.path.join(".kiro", "hooks", "post-tool-check.json"), json.dumps({
                "version": "v1",
                "hooks": [kentry("harness post-edit check", "Post Tool Use", chk, 5)]}, indent=2) + "\n")
    if "opencode" in names:
        rel = os.path.join(".opencode", "plugins", "harness.js")
        if not os.path.exists(os.path.join(cwd, rel)):
            put(rel, OPENCODE_PLUGIN)
    if "codex" in names:
        rel = os.path.join(".codex", "hooks.json")
        if not os.path.exists(os.path.join(cwd, rel)):
            gitroot = '"$(git rev-parse --show-toplevel)"'
            def xentry(matcher, base, timeout):
                return {"matcher": matcher, "hooks": [{
                    "type": "command",
                    "command": f"bash {gitroot}/.harness/hooks/{base}",
                    "timeout": timeout}]}
            xh = {}
            hyd = find_hook("session-start--hydrate.sh")
            grd = find_hook("pre-tool--guard.sh")
            chk = find_hook("post-edit--check.sh")
            if hyd:
                xh["SessionStart"] = [xentry("startup|resume", hyd, 15)]
            if grd:
                xh["PreToolUse"] = [xentry("Bash", grd, 5)]
            if chk:
                xh["PostToolUse"] = [xentry("Bash", chk, 5)]
            put(rel, json.dumps({"hooks": xh}, indent=2) + "\n")
        elif rel.replace(os.sep, "/") not in tracked:
            print("[harness] init - .codex/hooks.json exists, merge hooks manually (see docs/cli.md); review new hooks with /hooks on first run")
    if read_optimizations(cwd).get("map-index", True) is not False:
        m = build_map(cwd)
        put(os.path.join(".harness", "MAP.md"), m["text"], False, True)
        extra = f" ({m['omitted']} omitted, capped at {MAP_MAX_FILES})" if m['omitted'] else ""
        print(f"[harness] init - map: {m['files']} files, ~{fmt_tok(m['tokens'])} tokens{extra}")
    files = list(prior_files) + written
    seen_paths = set()
    deduped = []
    for f in reversed(files):
        p = f if isinstance(f, str) else f.get("path", "")
        if p in seen_paths:
            continue
        seen_paths.add(p)
        deduped.append(f)
    files = list(reversed(deduped))
    prior_opts = prior_state.get("optimizations")
    if not isinstance(prior_opts, dict):
        prior_opts = {}
    optimizations = dict(default_optimizations())
    for o in OPTIMIZATIONS:
        if isinstance(prior_opts.get(o["name"]), bool):
            optimizations[o["name"]] = prior_opts[o["name"]]
    scope = ",".join(names) if names else "core only"
    if dry:
        mark = {"write": "+", "overwrite": "!", "skip": "="}
        print(f"[harness] init {scope} - dry run: nothing written")
        for p in planned:
            print(f"  {mark[p['action']]} {p['rel']}")
        print(f"[harness] init - would write .harness/config.json ({len(files)} files tracked)")
        return True
    if failed:
        prior_state["pendingInit"] = names
    else:
        prior_state.pop("pendingInit", None)
    manifest = {**prior_state, "version": VERSION, "harness": prior_harness if failed else names,
                "files": files, "optimizations": optimizations,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        write_project_file(man_file, json.dumps(manifest, indent=2), prior is not None)
    except OSError:
        print("[harness] init - could not write .harness/config.json")
        return False
    if failed:
        print("[harness] init - installation incomplete; resolve the write errors and rerun harness init")
        return False
    print(f"[harness] init {scope} - {len(written)} written, {len(skipped)} skipped (run harness doctor to verify)")
    return True

UPGRADE_TARBALL = "https://codeload.github.com/TheElephantCoder/agent-harness/tar.gz/refs/heads/main"

def self_root():
    try:
        node = os.path.realpath(__file__)
        for _ in range(6):
            node = os.path.dirname(node)
            pkg = os.path.join(node, "pyproject.toml")
            if os.path.isfile(pkg):
                with open(pkg) as f:
                    if 'name = "agent-harness-cli"' in f.read():
                        return node
    except OSError:
        pass
    return None

def resolve_main_sha():
    try:
        req = Request("https://api.github.com/repos/TheElephantCoder/agent-harness/commits/main",
                      headers={"User-Agent": "agent-harness", "Accept": "application/vnd.github+json"})
        with urlopen(req, timeout=10) as res:
            if res.status != 200:
                return None
            sha = json.loads(res.read().decode("utf-8")).get("sha", "")
            return sha if len(sha) == 40 else None
    except Exception:
        return None

UPGRADE_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

def plain_len(s):
    return len(re.sub(r"\x1b\[[0-9;]*m", "", s))

def use_upgrade_bar():
    if not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return False
    try:
        return shutil.get_terminal_size().columns >= 50
    except OSError:
        return False

def upgrade_bar(pct, stage, frame):
    try:
        width = shutil.get_terminal_size().columns
    except OSError:
        width = 80
    width = max(40, width)
    head = f"upgrade {frame} "
    tail = f" {round(pct)}% {stage}"
    bar_w = max(10, width - len(head) - len(tail) - 2)
    filled = min(bar_w, round(pct / 100 * bar_w))
    bar = "█" * filled + "░" * (bar_w - filled)
    return "\r" + head + "[" + bar + "]" + tail

def animated_run(cmd, stage):
    """run cmd with a creeping progress bar, return (returncode, output)."""
    state = {"frame": 0, "pct": 18.0, "stage": stage}
    def draw():
        sys.stdout.write(upgrade_bar(state["pct"], state["stage"], UPGRADE_FRAMES[state["frame"] % len(UPGRADE_FRAMES)]))
        sys.stdout.flush()
    sys.stdout.write("\x1b[?25l")
    try:
        # drain the pipe while the bar animates, or a chatty child fills the
        # 64k pipe buffer, blocks on write, and poll() never returns.
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        chunks = []
        def drain():
            try:
                while True:
                    chunk = p.stdout.read(4096) if p.stdout else b""
                    if not chunk:
                        break
                    chunks.append(chunk)
            except (OSError, ValueError):
                pass
        t = threading.Thread(target=drain, daemon=True)
        t.start()
        while p.poll() is None:
            draw()
            time.sleep(0.09)
            state["frame"] += 1
            state["pct"] = min(90.0, state["pct"] + (90 - state["pct"]) * 0.06 + 0.25)
        t.join(timeout=5)
        out = b"".join(chunks).decode("utf-8", "replace")
        return p.returncode, out
    except OSError:
        return 1, ""
    finally:
        sys.stdout.write("\x1b[?25h\n")
        sys.stdout.flush()

MAP_EXTS = {".ts", ".js", ".py", ".md", ".json", ".sh"}
MAP_SKIP_DIRS = {"node_modules", "dist", ".git", ".harness", "coverage"}

def map_symbols(text):
    out = []
    def push(s):
        if s and len(out) < 12 and s not in out:
            out.append(s)
    for line in text.split("\n"):
        m = re.match(r"^\s*export\s+(?:async\s+)?function\s+([A-Za-z0-9_]+)", line)
        if m:
            push(m.group(1) + "()")
            continue
        m = re.match(r"^\s*export\s+(?:const|let|var|class|interface|type|enum)\s+([A-Za-z0-9_]+)", line)
        if m:
            push(m.group(1))
            continue
        if re.match(r"^\s*export\s+default\b", line):
            push("default")
            continue
        m = re.match(r"^(?:async\s+)?def\s+([A-Za-z0-9_]+)", line)
        if m:
            push(m.group(1) + "()")
            continue
        m = re.match(r"^class\s+([A-Za-z0-9_]+)", line)
        if m:
            push(m.group(1))
            continue
        m = re.match(r"^# (.+)", line)
        if m and not out:
            push(m.group(1)[:60])
    return out

MAP_MAX_FILES = 200

def build_map(cwd):
    rows = []
    def walk(d):
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            return
        for e in entries:
            if e.startswith("."):
                continue
            abs_path = os.path.join(d, e)
            try:
                info = os.lstat(abs_path)
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode):
                if e in MAP_SKIP_DIRS:
                    continue
                walk(abs_path)
            elif (stat.S_ISREG(info.st_mode) and os.path.splitext(e)[1] in MAP_EXTS
                  and info.st_size <= 200000):
                text = read_text(abs_path)
                if text is not None:
                    rows.append({"rel": os.path.relpath(abs_path, cwd), "syms": map_symbols(text)})
    walk(cwd)
    # the index must stay a snack, not a meal: directory layout stays
    # complete, file rows cap at MAP_MAX_FILES with a trailer pointing
    # at grep. without this a monorepo writes a 25k-token MAP.
    omitted = max(0, len(rows) - MAP_MAX_FILES)
    shown = rows[:MAP_MAX_FILES]
    dirs = {}
    for r in rows:
        d = os.path.dirname(r["rel"])
        dirs[d] = dirs.get(d, 0) + 1
    stamp = time.strftime("%Y-%m-%d", time.gmtime())
    out = ["# Repo map", "",
           f"Generated by `harness map` on {stamp}. File -> exported symbols, one line each.",
           "", "## Layout"]
    out += [f"- {(d if d not in ('', '.') else '.')}/: {n} files" for d, n in sorted(dirs.items())]
    out += ["", "## Files"]
    out += [f"- {r['rel']}" + (": " + ", ".join(r['syms']) if r['syms'] else "") for r in shown]
    if omitted:
        out += [f"- ... +{omitted} more files omitted (grep the repo)"]
    out += [""]
    text = "\n".join(out)
    return {"lines": len(out), "files": len(shown), "omitted": omitted,
            "tokens": est_tokens(text), "text": text}

def cmd_map(args=None):
    cwd = os.getcwd()
    r = build_map(cwd)
    lock = os.path.join(cwd, ".harness", "config.json.skill-add.lock")
    try:
        write_project_file(lock, "", False)
    except OSError:
        print("[harness] map - could not reserve the manifest for writing")
        return False
    try:
        with open(os.path.join(cwd, ".harness", "MAP.md"), "w", encoding="utf-8") as f:
            f.write(r["text"])
        if not refresh_manifest_sha(cwd, os.path.join(".harness", "MAP.md")):
            print("[harness] FAIL - map written, could not update .harness/config.json")
            return False
    except OSError:
        print("[harness] FAIL - map: could not write .harness/MAP.md")
        return False
    finally:
        os.unlink(lock)
    print(f"[harness] ok - map: {r['files']} files, {r['lines']} lines, ~{fmt_tok(r['tokens'])} tokens -> .harness/MAP.md" + (f" ({r['omitted']} omitted, capped at {MAP_MAX_FILES})" if r['omitted'] else ""))
    return True

# ---------- cost estimator ----------

# cost = would this fit where I want to load it? rows use the same
# 4-chars-per-token basis as bench and memory stats; budgets cited are
# the ones the tool itself enforces (2k memory, 50k skills).
COST_MAX_ROWS = 12
COST_MAX_BYTES = 512 * 1024

def cost_rows(root, target, all=False):
    abs_path = os.path.abspath(os.path.join(root, target))
    rows = []
    skipped = {"binary": 0, "large": 0}

    def add_file(p):
        # NUL byte in the head = binary, for direct paths and walks alike.
        try:
            with open(p, "rb") as f:
                head = f.read(8192)
                if b"\x00" in head:
                    skipped["binary"] += 1
                    return
                text = (head + f.read()).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            skipped["binary"] += 1
            return
        rows.append({"rel": os.path.relpath(p, root), "tokens": est_tokens(text)})

    def walk(d):
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            return
        for e in entries:
            if e.startswith("."):
                continue
            p = os.path.join(d, e)
            try:
                # lstat, not stat: symlink cycles would recurse forever, and a
                # symlinked file would be counted twice. linked content stays out.
                st = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                if e not in MAP_SKIP_DIRS:
                    walk(p)
            elif not stat.S_ISREG(st.st_mode):
                continue
            elif st.st_size > COST_MAX_BYTES:
                skipped["large"] += 1
            else:
                add_file(p)

    try:
        target_stat = os.lstat(abs_path)
    except OSError:
        return {"rows": [], "total": 0, "shown": 0, "target_unavailable": True, **skipped}
    if stat.S_ISREG(target_stat.st_mode):
        if target_stat.st_size > COST_MAX_BYTES:
            skipped["large"] += 1
        else:
            add_file(abs_path)
    elif stat.S_ISDIR(target_stat.st_mode):
        walk(abs_path)
    rows.sort(key=lambda r: (-r["tokens"], r["rel"]))
    total = sum(r["tokens"] for r in rows)
    return {"rows": rows, "total": total,
            "shown": len(rows) if all else min(len(rows), COST_MAX_ROWS), **skipped}

def _cost_budget_line(total):
    def ratio(base):
        pct = total / base * 100
        return f"{pct:.1f}%" if pct < 10 else f"{pct:.0f}%"
    return (f"  ~{fmt_tok(total)} total - {total / 2000:.1f}x the 2k memory budget - "
            f"{ratio(50000)} of the 50k skills budget - {ratio(200000)} of a 200k context")

def cmd_cost(arg_list=None):
    arg_list = list(arg_list or [])
    group = None
    if "--group" in arg_list:
        at = arg_list.index("--group")
        group = arg_list[at + 1] if at + 1 < len(arg_list) else ""
        if group not in ("dir", "ext") or arg_list.count("--group") != 1:
            print(json.dumps({"error": "invalid group"}) if "--json" in arg_list
                  else "[harness] cost - --group needs dir or ext")
            return False
        del arg_list[at:at + 2]
    budget = None
    if "--budget" in arg_list:
        at = arg_list.index("--budget")
        value = arg_list[at + 1] if at + 1 < len(arg_list) else ""
        if not re.fullmatch("[0-9]{1,12}", value) or arg_list.count("--budget") != 1:
            print(json.dumps({"error": "invalid budget"}) if "--json" in arg_list
                  else "[harness] cost - --budget needs one nonnegative integer up to 12 digits")
            return False
        budget = int(value)
        del arg_list[at:at + 2]
    bad = next((f for f in arg_list if f.startswith("--") and f not in ("--all", "--json")), None)
    if bad:
        print(json.dumps({"error": "unknown flag"}) if "--json" in arg_list else
              f"[harness] cost - unknown flag {bad} (run harness --help)")
        return False
    paths = [arg for arg in arg_list if arg not in ("--all", "--json")]
    if len(paths) > 1:
        print(json.dumps({"error": "too many paths"}) if "--json" in arg_list else
              "[harness] cost accepts at most one path (run harness --help)")
        return False
    target = paths[0] if paths else "."
    r = cost_rows(os.getcwd(), target, "--all" in arg_list)
    within = budget is None or r["total"] <= budget
    totals = {}
    if group:
        for file in r["rows"]:
            name = (os.path.dirname(file["rel"]) or ".") if group == "dir" else (
                os.path.splitext(file["rel"])[1].lower() or "(none)")
            row = totals.setdefault(name, {"name": name, "tokens": 0, "count": 0})
            row["tokens"] += file["tokens"]
            row["count"] += 1
    groups = sorted(totals.values(), key=lambda x: (-x["tokens"], x["name"]))
    if "--json" in arg_list:
        report = {"target": target, "total": r["total"], "files": r["rows"],
                  "skippedBinary": r["binary"], "skippedLarge": r["large"]}
        if r.get("target_unavailable"):
            report["error"] = "cannot inspect target"
        if group:
            report.update(group=group, groups=groups)
        if budget is not None:
            report.update(budget=budget, withinBudget=within and "error" not in report)
        print(json.dumps(report))
        return "error" not in report and within
    if r.get("target_unavailable"):
        print(f"[harness] cost - cannot inspect {target}")
        return False
    if not r["rows"]:
        skip_note = (f" ({r['binary']} binary, {r['large']} oversize skipped)"
                     if r["binary"] + r["large"] else "")
        print(f"[harness] cost - {target}: nothing text-readable here{skip_note}")
        return True
    n = len(r["rows"])
    print(f"[harness] cost - {target} ({n} file{'s' if n != 1 else ''})")
    if group:
        for row in groups:
            print(f"  ~{fmt_tok(row['tokens'])}  {row['name']} ({row['count']})")
    else:
        for row in r["rows"][:r["shown"]]:
            print(f"  ~{fmt_tok(row['tokens'])}  {row['rel']}")
        rest = n - r["shown"]
        if rest:
            rest_tok = sum(row["tokens"] for row in r["rows"][r["shown"]:])
            print(f"  ... +{rest} more files, ~{fmt_tok(rest_tok)} tokens (--all shows them)")
    if r["binary"] + r["large"]:
        print(f"  ... {r['binary']} binary, {r['large']} oversize file{'s' if r['large'] != 1 else ''} skipped")
    print(_cost_budget_line(r["total"]))
    if budget is not None:
        print(f"  budget {budget} - {abs(budget - r['total'])} tokens {'remaining' if within else 'over'}")
    return within

OPTIMIZATIONS = [
    {"name": "slim-agents", "scope": "ram",
     "desc": "use the short AGENTS.md template on init"},
    {"name": "prune-memory", "scope": "ram",
     "desc": "prune MEMORY.md toward a 2k-token target"},
    {"name": "map-index", "scope": "ram",
     "desc": "write .harness/MAP.md file index on init"},
    {"name": "fast-hooks", "scope": "cpu",
     "desc": "disable hooks averaging over 2s, measured in optimize"},
    {"name": "archive-rotate", "scope": "disk",
     "desc": "keep the last 500 archive lines on prune or optimize"},
]

def default_optimizations():
    return {o["name"]: True for o in OPTIMIZATIONS}

def read_optimizations(cwd):
    out = default_optimizations()
    try:
        text = read_text(os.path.join(cwd, ".harness", "config.json"))
        if text is None:
            return out
        saved = json.loads(text).get("optimizations", {})
        for o in OPTIMIZATIONS:
            if isinstance(saved.get(o["name"]), bool):
                out[o["name"]] = saved[o["name"]]
    except (ValueError, AttributeError):
        pass
    return out

def load_optimization_config(man_file):
    """Report invalid configs for explicit settings commands."""
    try:
        try:
            os.lstat(man_file)
        except FileNotFoundError:
            man = {"version": VERSION, "harness": [], "files": []}
        else:
            if not os.path.isfile(man_file):
                raise ValueError("unreadable manifest")
            with open(man_file, encoding="utf-8") as source:
                man = json.load(source)
            if not isinstance(man, dict):
                raise ValueError("invalid manifest")
        saved = man.get("optimizations", {})
        if not isinstance(saved, dict):
            raise ValueError("invalid optimizations")
        merged = {**default_optimizations(), **saved}
        if any(not isinstance(merged[o["name"]], bool) for o in OPTIMIZATIONS):
            raise ValueError("invalid toggle")
        man["optimizations"] = merged
        return man
    except (OSError, ValueError):
        print("[harness] FAIL - .harness/config.json corrupt or unreadable")
        return None

def write_optimizations(cwd, patch):
    man_file = os.path.join(cwd, ".harness", "config.json")
    lock = man_file + ".skill-add.lock"
    try:
        os.makedirs(os.path.dirname(man_file), exist_ok=True)
        reservation = open(lock, "x")
    except OSError:
        print("[harness] optimizations - could not reserve the manifest for writing")
        return False
    try:
        reservation.close()
        man = load_optimization_config(man_file)
        if man is None:
            return False
        man["optimizations"].update(patch)
        with open(man_file, "w", encoding="utf-8") as f:
            json.dump(man, f, indent=2)
    except OSError:
        print("[harness] FAIL - could not write .harness/config.json")
        return False
    finally:
        os.unlink(lock)
    return True

def read_disabled_by_perf(text):
    try:
        if text is None:
            return set()
        lst = json.loads(text).get("disabledByPerf", [])
        return set(x for x in lst if isinstance(x, str)) if isinstance(lst, list) else set()
    except (ValueError, AttributeError):
        return set()

def slow_hooks(measurements, budget_ms):
    return sorted(n for n, ms in measurements.items() if ms > budget_ms)

def cmd_optimizations(args=None):
    args = args or []
    cwd = os.getcwd()
    if not args or args == ["list"]:
        man = load_optimization_config(os.path.join(cwd, ".harness", "config.json"))
        if man is None:
            return False
        opts = man["optimizations"]
        print("[harness] optimizations (all on by default):")
        for o in OPTIMIZATIONS:
            print(f"  {o['name']} [{o['scope']}] {'on' if opts[o['name']] else 'off'} - {o['desc']}")
        return True
    if len(args) != 2 or args[0] not in ("enable", "disable"):
        print("[harness] optimizations - use list or (enable|disable) <name|all>")
        return False
    sub, target = args
    names = [o["name"] for o in OPTIMIZATIONS] if target == "all" else [o["name"] for o in OPTIMIZATIONS if o["name"] == target]
    if not names:
        print(f"[harness] optimizations - unknown name \"{target}\" (try: {', '.join(o['name'] for o in OPTIMIZATIONS)})")
        return False
    if not write_optimizations(cwd, {n: sub == "enable" for n in names}):
        return False
    print(f"[harness] ok - optimizations {sub}d: {', '.join(names)}")
    return True

def missing_data_message(cmd):
    here = os.path.realpath(__file__)
    if "site-packages" in here or "dist-packages" in here:
        return f"[harness] {cmd} - pip installs ship the CLI only: run from a source checkout or npm install for project files (pip still handles upgrade)"
    else:
        return f"[harness] {cmd} - cannot locate install"

def missing_data(cmd):
    print(missing_data_message(cmd))

def cmp_versions(a, b):
    pa = [(int(n) if n.isdigit() else 0) for n in str(a).split(".")]
    pb = [(int(n) if n.isdigit() else 0) for n in str(b).split(".")]
    for x, y in zip(pa + [0] * len(pb), pb + [0] * len(pa)):
        if x != y:
            return -1 if x < y else 1
    return 0

def cmd_upgrade_check():
    """Read-only version of upgrade: report only, change nothing."""
    root = self_root()
    if root and os.path.isdir(os.path.join(root, ".git")):
        try:
            r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
            head = (r.stdout or "").strip()
        except (OSError, subprocess.TimeoutExpired):
            head = ""
        sha = resolve_main_sha()
        if not sha:
            print("[harness] upgrade check - could not reach github")
            return False
        if head == sha[:7]:
            print(f"[harness] ok - up to date ({head})")
        else:
            print(f"[harness] upgrade available - local {head or '?'}, main {sha[:7]} (run: git pull)")
        return True
    here = os.path.realpath(__file__)
    pipx_home = os.environ.get("PIPX_HOME", "")
    under_pipx = (os.sep + "pipx" + os.sep + "venvs" + os.sep in here) or (bool(pipx_home) and here.startswith(pipx_home))
    if under_pipx or "site-packages" in here or "dist-packages" in here:
        try:
            req = Request("https://raw.githubusercontent.com/TheElephantCoder/agent-harness/main/pyproject.toml",
                          headers={"User-Agent": "agent-harness"})
            text = urlopen(req, timeout=15).read().decode("utf-8", "replace")
            m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
            main = m.group(1) if m else None
        except Exception:
            main = None
        if not main:
            print("[harness] upgrade check - could not reach github")
            return False
        if cmp_versions(VERSION, main) >= 0:
            print(f"[harness] ok - up to date (v{VERSION})")
        else:
            print(f"[harness] upgrade available - installed v{VERSION}, main v{main} (run: harness upgrade)")
        return True
    print("[harness] upgrade check - manual install (upgrade: reinstall from source or the curl script)")
    return True

def cmd_upgrade(args=None):
    if bool(getattr(args, "check", False)) or getattr(args, "args", [""])[0:1] == ["--check"]:
        return cmd_upgrade_check()
    root = self_root()
    if root and os.path.exists(os.path.join(root, ".git")):
        if _panel:
            if __package__:
                from .update_notice import update_checkout
            else:
                from update_notice import update_checkout
            return update_checkout(root)
        print("[harness] source checkout - run: git pull")
        return True
    here = os.path.realpath(__file__)
    pipx_home = os.environ.get("PIPX_HOME", "")
    under_pipx = (os.sep + "pipx" + os.sep + "venvs" + os.sep in here) or (bool(pipx_home) and here.startswith(pipx_home))
    if under_pipx and shutil.which("pipx"):
        print("[harness] upgrade - reinstalling via pipx...")
        try:
            r = subprocess.run(["pipx", "reinstall", "agent-harness-cli"])
        except OSError:
            r = None
        if r is not None and r.returncode == 0:
            print("[harness] upgraded - takes effect on next run")
            return True
        print("[harness] upgrade failed - try: pipx reinstall agent-harness-cli")
        return False
    if sys.executable:
        if use_upgrade_bar():
            sys.stdout.write(upgrade_bar(4, "resolving main", UPGRADE_FRAMES[0]))
            sys.stdout.flush()
            sha = resolve_main_sha()
            url = f"https://codeload.github.com/TheElephantCoder/agent-harness/tar.gz/{sha}" if sha else UPGRADE_TARBALL
            code, out = animated_run(
                [sys.executable, "-m", "pip", "install", "--upgrade", "--force-reinstall", "--progress-bar", "off", url],
                f"reinstalling {sha[:7] if sha else 'latest'}",
            )
            if code == 0:
                print(upgrade_bar(100, "verifying", "●").lstrip("\r"))
                print("[harness] upgraded - takes effect on next run")
                return True
            tail = "\n".join(out.strip().split("\n")[-12:])
            if tail.strip():
                print(tail)
            print("[harness] upgrade failed. run one of:")
            print(f"  pipx install --force {UPGRADE_TARBALL}")
            print(f"  python3 -m pip install --upgrade --force-reinstall {UPGRADE_TARBALL}  (use a venv or pipx on PEP 668 systems)")
            return False
        sha = resolve_main_sha()
        url = f"https://codeload.github.com/TheElephantCoder/agent-harness/tar.gz/{sha}" if sha else UPGRADE_TARBALL
        print(f"[harness] upgrade - reinstalling {sha[:7] if sha else 'latest'} via pip...")
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "--force-reinstall", url])
        except OSError:
            r = None
        if r is not None and r.returncode == 0:
            print("[harness] upgraded - takes effect on next run")
            return True
    print("[harness] automatic upgrade failed. run one of:")
    print(f"  pipx install --force {UPGRADE_TARBALL}")
    print(f"  python3 -m pip install --upgrade --force-reinstall {UPGRADE_TARBALL}  (use a venv or pipx on PEP 668 systems)")
    return False

def slugify(s):
    slug = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40]
    return slug or "note"

def skill_pins(manifest):
    if not isinstance(manifest, dict):
        raise ValueError("invalid manifest")
    pins = manifest.get("addedSkills", [])
    if not isinstance(pins, list) or not all(
        isinstance(pin, dict) and isinstance(pin.get("name"), str) for pin in pins
    ):
        raise ValueError("invalid skill pins")
    return pins


def read_added_skills(cwd):
    man_text = read_text(os.path.join(cwd, ".harness", "config.json"))
    if man_text is None:
        return [], False
    try:
        return skill_pins(json.loads(man_text)), False
    except ValueError:
        return [], True


def installed_skill_digest(path):
    try:
        with open(path, "rb") as skill:
            return hashlib.sha256(skill.read()).hexdigest()
    except OSError:
        return None


def verify_added_skill(cwd, a):
    p = os.path.join(cwd, ".harness", "skills", str(a.get("name", "")), "SKILL.md")
    digest = installed_skill_digest(p)
    if digest is None:
        return f"{a.get('name')} (missing)"
    if digest != a.get("sha256"):
        return f"{a.get('name')} (modified)"
    return None

def refresh_manifest_sha(cwd, rel):
    file = os.path.join(cwd, ".harness", "config.json")
    if not os.path.exists(file):
        return True
    try:
        with open(file, encoding="utf-8") as stream:
            manifest = json.load(stream)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
            return False
        with open(os.path.join(cwd, rel), encoding="utf-8", newline="") as stream:
            entry = {"path": rel, "sha": sha256(stream.read())}
        for index, item in enumerate(manifest["files"]):
            if item == rel or (isinstance(item, dict) and item.get("path") == rel):
                manifest["files"][index] = entry
                break
        else:
            manifest["files"].append(entry)
        write_project_file(file, json.dumps(manifest, indent=2), True)
        return True
    except (ValueError, OSError):
        return False


def cmd_memory_sync(note):
    note = (note or "").strip()
    if not note:
        print("[harness] memory sync - give a note to append")
        return False
    mem_file = os.path.join(os.getcwd(), "MEMORY.md")
    if read_utf8_text(mem_file) is None:
        if os.path.exists(mem_file):
            print("[harness] FAIL - cannot read MEMORY.md as UTF-8")
        else:
            print("[harness] memory - no MEMORY.md here (run harness init)")
        return False
    return with_memory_lock("sync", lambda: append_memory_note(mem_file, note))


def with_memory_lock(command, action):
    lock = os.path.join(os.getcwd(), ".harness", "config.json.skill-add.lock")
    if not os.path.exists(os.path.dirname(lock)):
        return action()
    try:
        write_project_file(lock, "", False)
    except OSError:
        print(f"[harness] memory {command} - could not reserve the manifest for writing")
        return False
    try:
        return action()
    finally:
        os.unlink(lock)


def append_memory_note(mem_file, note):
    stamp = time.strftime("%Y-%m-%d", time.gmtime())
    try:
        with open(mem_file, "a", encoding="utf-8") as f:
            f.write(f"\n- ({stamp}) {note}\n")
    except OSError:
        print("[harness] FAIL - memory: could not write MEMORY.md")
        return False
    refresh_manifest_sha(os.getcwd(), "MEMORY.md")
    if read_optimizations(os.getcwd()).get("prune-memory", True) is False:
        t = est_tokens(read_utf8_text(mem_file) or "")
        print(f"[harness] ok - memory synced (~{fmt_tok(t)}, pruning off)")
        return True
    r = prune_file(mem_file, 2000)
    if not r:
        print("[harness] FAIL - memory: could not prune MEMORY.md")
        return False
    refresh_manifest_sha(os.getcwd(), "MEMORY.md")
    extra = f", {r['moved']} lines archived" if r["moved"] else ""
    print(f"[harness] ok - memory synced (~{fmt_tok(r['after'])}{extra})")
    return True

def cmd_security(sub, rest):
    root = self_root()
    if not root:
        missing_data("security")
        return False
    abs_path = os.path.join(root, "security", "audit.sh")
    if not os.path.isfile(abs_path):
        print("[harness] security - audit.sh missing from install")
        return False
    args = ["--staged"] + rest if sub == "scan" and "--staged" not in rest else rest
    try:
        r = subprocess.run(["bash", abs_path] + args, cwd=os.getcwd())
    except OSError:
        return False
    return r.returncode == 0

def cmd_research_list():
    d = os.path.join(os.getcwd(), "research", "findings")
    try:
        files = sorted(f for f in os.listdir(d) if f.endswith(".md"))
    except OSError:
        files = []
    if not files:
        print("[harness] research - no findings yet (capture one: harness research \"query\")")
        return True
    for f in files:
        text = read_text(os.path.join(d, f)) or ""
        title = next((l for l in text.split("\n") if l.startswith("# ")), f)
        print(f"  {f} - {title.lstrip('# ')}")
    return True

def cmd_research(query):
    query = (query or "").strip()
    if not query:
        print("[harness] research - give a query to capture")
        return False
    rel = os.path.join("research", "findings", slugify(query) + ".md")
    abs_path = os.path.join(os.getcwd(), rel)
    if os.path.exists(abs_path):
        print(f"[harness] research - {rel} exists already")
        return True
    stamp = time.strftime("%Y-%m-%d", time.gmtime())
    try:
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(f"# Findings: {query}\n\nDate: {stamp}\nStatus: draft\nSources:\n\n- \n\n## Verdict\n\n\n")
    except OSError:
        print("[harness] FAIL - research: could not write finding")
        return False
    print(f"[harness] ok - research stub: {rel} (fill it in, then plan)")
    return True

def cmd_research_search(term):
    q = (term or "").strip().lower()
    if not q:
        print("[harness] research search - give a term to find")
        return False
    d = os.path.join(os.getcwd(), "research", "findings")
    try:
        files = sorted(f for f in os.listdir(d) if f.endswith(".md"))
    except OSError:
        files = []
    hits = 0
    for f in files:
        text = read_text(os.path.join(d, f))
        if text is None:
            continue
        line = next((l for l in text.split("\n") if q in l.lower()), None)
        if line is not None and hits < 20:
            title = line.strip()
            if title.startswith("# "):
                title = title[2:]
            print(f"  {f} - {title[:120]}")
            hits += 1
    if hits == 0:
        print(f"[harness] research - no findings mention \"{(term or '').strip()}\"")
    return True

def cmd_research_remove(name):
    q = (name or "").strip()
    if not q:
        print("[harness] research remove - give a finding name")
        return False
    filename = q if q.endswith(".md") and os.path.basename(q) == q and "\\" not in q else slugify(q) + ".md"
    abs_path = os.path.join(os.getcwd(), "research", "findings", filename)
    if not os.path.isfile(abs_path):
        print(f"[harness] research remove - no finding named \"{q}\"")
        return False
    try:
        os.remove(abs_path)
    except OSError:
        print(f"[harness] research remove - could not remove {os.path.basename(abs_path)}")
        return False
    print(f"[harness] ok - research {os.path.basename(abs_path)} removed")
    return True

def sanitize_skill_name(s):
    slug = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:64]
    return slug

def fetch_tarball(url, max_bytes=8 * 1024 * 1024):
    try:
        req = Request(url, headers={"User-Agent": "agent-harness"})
        with urlopen(req, timeout=15) as res:
            if res.status != 200 or "gzip" not in (res.headers.get("Content-Type") or ""):
                return None
            chunks, size = [], 0
            while True:
                c = res.read(65536)
                if not c:
                    break
                size += len(c)
                if size > max_bytes:
                    return None
                chunks.append(c)
            return b"".join(chunks)
    except Exception:
        return None

def fetch_text(url, max_bytes=256 * 1024):
    try:
        req = Request(url, headers={"User-Agent": "agent-harness"})
        with urlopen(req, timeout=15) as res:
            if res.status != 200:
                return None
            chunks, size = [], 0
            while True:
                c = res.read(65536)
                if not c:
                    break
                size += len(c)
                if size > max_bytes:
                    return None
                chunks.append(c)
            return b"".join(chunks).decode("utf-8")
    except Exception:
        return None

def extract_skill_body(buf):
    import io
    import tarfile
    try:
        tf = tarfile.open(fileobj=io.BytesIO(buf), mode="r:gz")
        names = tf.getnames()
    except (tarfile.TarError, OSError):
        return None
    top = names[0].split("/")[0] + "/" if names else ""
    cands = sorted(
        (n for n in names
         if n == top + "SKILL.md" or re.fullmatch(r"[^/]+/skills/[^/]+/SKILL\.md", n)),
        key=len,
    )
    body = None
    if cands:
        try:
            f = tf.extractfile(cands[0])
            body = f.read().decode("utf-8") if f else None
        except (KeyError, OSError, UnicodeDecodeError):
            body = None
    try:
        tf.close()
    except OSError:
        pass
    return body

def finish_skill_add(body, repo_label, ref):
    cwd = os.getcwd()
    fm = parse_frontmatter(body)
    if not fm:
        print(f"[harness] skill add - {repo_label} SKILL.md lacks name/description frontmatter")
        return False
    name = sanitize_skill_name(fm["name"])
    if not name:
        print("[harness] skill add - unusable skill name in frontmatter")
        return False
    rel = os.path.join(".harness", "skills", name, "SKILL.md")
    target = os.path.join(cwd, rel)
    manifest = os.path.join(cwd, ".harness", "config.json")
    lock = manifest + ".skill-add.lock"
    try:
        os.makedirs(os.path.dirname(manifest), exist_ok=True)
        stream = open(lock, "x", encoding="utf-8")
    except OSError:
        print("[harness] skill add - could not reserve the manifest for writing")
        return False
    published = False
    try:
        with stream:
            if os.path.exists(target):
                print(f"[harness] skill add - {rel} exists already")
                return False
            state = {"version": VERSION, "harness": [], "files": []}
            if os.path.exists(manifest):
                with open(manifest, encoding="utf-8") as existing:
                    state = json.load(existing)
                os.chmod(lock, stat.S_IMODE(os.stat(manifest).st_mode))
            pins = skill_pins(state)
            state["addedSkills"] = [pin for pin in pins if pin["name"] != name]
            state["addedSkills"].append({"name": name, "repo": repo_label, "ref": ref,
                                         "sha256": sha256(body),
                                         "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            json.dump(state, stream, indent=2)
        write_project_file(target, body, False, newline="")
        try:
            os.replace(lock, manifest)
            published = True
        except OSError:
            os.unlink(target)
            raise
    except (OSError, ValueError):
        print(f"[harness] skill add - could not install and register {rel}; check .harness/config.json")
        return False
    finally:
        if not published:
            os.unlink(lock)
    where = repo_label if ref == "-" else f"{repo_label}@{ref}"
    print(f"[harness] ok - skill {name} from {where} pinned in manifest")
    return True

def add_from_dir(d):
    abs_path = os.path.realpath(os.path.expanduser(d))
    if not os.path.isdir(abs_path):
        print(f"[harness] skill add - not a directory: {d}")
        return False
    cands = []
    direct = os.path.join(abs_path, "SKILL.md")
    if os.path.isfile(direct):
        cands.append(direct)
    skills_dir = os.path.join(abs_path, "skills")
    try:
        for e in sorted(os.listdir(skills_dir)):
            f = os.path.join(skills_dir, e, "SKILL.md")
            if os.path.isfile(f):
                cands.append(f)
    except OSError:
        pass
    if not cands:
        print(f"[harness] skill add - no SKILL.md in {d} (want SKILL.md at root or skills/<name>/SKILL.md)")
        return False
    body = read_utf8_text(cands[0], newline="")
    if body is None:
        print(f"[harness] skill add - cannot read {cands[0]}")
        return False
    return finish_skill_add(body, f"local:{abs_path}", "-")

def add_from_url(url):
    # codeload URLs carry tar.gz as a path segment (.../tar.gz/<ref>).
    path_part = re.split(r"[?#]", url)[0].lower()
    segs = set(path_part.split("/"))
    is_md = path_part.endswith(".md")
    is_tarball = not is_md and (
        "tar.gz" in segs or "tgz" in segs
        or path_part.endswith((".tar.gz", ".tgz", ".tar", ".gz"))
    )
    if not is_md and not is_tarball:
        print("[harness] skill add - want a .md file or .tar.gz archive URL (or owner/repo, or --path)")
        return False
    print(f"[harness] skill add - fetching {url}...")
    if is_md:
        body = fetch_text(url)
        if not body:
            print(f"[harness] skill add - could not fetch {url}")
            return False
        return finish_skill_add(body, url, "-")
    buf = fetch_tarball(url)
    if not buf:
        print(f"[harness] skill add - could not fetch {url}")
        return False
    body = extract_skill_body(buf)
    if not body:
        print(f"[harness] skill add - no SKILL.md in {url} (want SKILL.md at root or skills/<name>/SKILL.md)")
        return False
    return finish_skill_add(body, url, "-")

def cmd_skill_add(args):
    if args and args[0] == "--path":
        if len(args) != 2 or not args[1].strip():
            print("[harness] skill add - usage: skill add --path <dir>")
            return False
        return add_from_dir(args[1])
    if len(args) != 1 or not args[0].strip():
        print("[harness] skill add - give one source (owner/repo[@ref], URL, or --path <dir>)")
        return False
    spec = args[0].strip()
    if re.match(r"https?://", spec):
        return add_from_url(spec)
    if spec.startswith((".", "/", "~")) or os.path.exists(spec):
        return add_from_dir(spec)
    m = re.fullmatch(r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(?:@([A-Za-z0-9_.\-/]+))?", spec or "")
    if not m:
        print("[harness] skill add - want owner/repo[@ref], an https URL, or --path <dir>")
        return False
    repo, given_ref = m.group(1), m.group(2)
    for ref in [given_ref] if given_ref else ["main", "master"]:
        url = f"https://codeload.github.com/{repo}/tar.gz/{ref}"
        print(f"[harness] skill add - fetching {repo}@{ref}...")
        buf = fetch_tarball(url)
        if not buf:
            continue
        body = extract_skill_body(buf)
        if not body:
            print(f"[harness] skill add - no SKILL.md in {repo}@{ref} (want SKILL.md at root or skills/<name>/SKILL.md)")
            return False
        return finish_skill_add(body, repo, ref)
    print(f"[harness] skill add - could not fetch {repo} (tried main, master)")
    return False

def cmd_skill_list():
    root = self_root()
    if not root:
        missing_data("skill")
        return False
    for s in list_skills(root):
        print(f"  {s['name']} - {s['desc'] or '(no description)'} (~{fmt_tok(s['tokens'])})")
    return True

def cmd_skill_search(q):
    q = (q or "").lower().strip()
    if not q:
        print("[harness] skill search - give a query")
        return False
    root = self_root()
    if not root:
        missing_data("skill")
        return False
    hits = [s for s in list_skills(root)
            if q in s["name"] or q in s["desc"].lower() or q in (read_text(s["file"]) or "").lower()]
    if not hits:
        print(f"[harness] skill search - no skills match \"{q}\"")
    for s in hits:
        print(f"  {s['name']} - {s['desc'] or '(no description)'}")
    return True

def cmd_skill_info(name):
    root = self_root()
    if not root:
        missing_data("skill")
        return False
    s = next((x for x in list_skills(root) if x["name"] == (name or "")), None)
    if not s:
        print("[harness] skill info - unknown skill (try: harness skill list)")
        return False
    text = read_text(s["file"])
    if text is None:
        print(f"[harness] skill info - cannot read {name}")
        return False
    print(text)
    return True

def cmd_skill_lint(name):
    root = self_root()
    if not root:
        missing_data("skill")
        return False
    skills = list_skills(root)
    lst = [s for s in skills if s["name"] == (name or "")] if name else skills
    if name and not lst:
        print(f"[harness] skill lint - unknown skill \"{name}\" (try: harness skill list)")
        return False
    bad = 0
    for s in lst:
        fm = parse_frontmatter(read_text(s["file"]) or "")
        problems = []
        if not fm:
            problems.append("frontmatter missing name/description")
        elif not fm.get("desc"):
            problems.append("description missing")
        if problems:
            print(f"  {s['name']} FAIL - {'; '.join(problems)}")
            bad += 1
        else:
            print(f"  {s['name']} ok")
    return bad == 0

def cmd_skill_update(name):
    # mirror the add/verify path: match against the sanitized manifest name.
    name = sanitize_skill_name(name or "")
    if not name:
        print("[harness] skill update - give an added skill name")
        return False
    cwd = os.getcwd()
    added, corrupt = read_added_skills(cwd)
    if corrupt:
        print("[harness] FAIL - .harness/config.json corrupt")
        return False
    entry = next((a for a in added if a.get("name") == name), None)
    if not entry:
        print(f"[harness] skill update - no added skill named \"{name}\"")
        return False
    repo = str(entry.get("repo") or "")
    recorded_ref = str(entry.get("ref") or "")
    if not repo:
        print(f"[harness] skill update - {name} has no recorded source (added before source pinning)")
        return False
    body = None
    if repo.startswith("local:"):
        abs_path = repo[len("local:"):]
        cands = [os.path.join(abs_path, "SKILL.md")]
        try:
            for e in sorted(os.listdir(os.path.join(abs_path, "skills"))):
                cands.append(os.path.join(abs_path, "skills", e, "SKILL.md"))
        except OSError:
            pass
        for candidate in cands:
            text = read_utf8_text(candidate, newline="")
            frontmatter = parse_frontmatter(text) if text is not None else None
            if frontmatter and sanitize_skill_name(frontmatter["name"]) == name:
                body = text
                break
    elif re.match(r"https?://", repo):
        low = re.split(r"[?#]", repo)[0].lower()
        if low.endswith(".md"):
            body = fetch_text(repo)
        else:
            buf = fetch_tarball(repo)
            body = extract_skill_body(buf) if buf else None
    else:
        refs = [recorded_ref] if recorded_ref and recorded_ref != "-" else ["main", "master"]
        for ref in refs:
            buf = fetch_tarball(f"https://codeload.github.com/{repo}/tar.gz/{ref}")
            if not buf:
                continue
            body = extract_skill_body(buf)
            if body:
                break
    if not body:
        print(f"[harness] skill update - could not re-fetch {name} from {repo}")
        return False
    fm = parse_frontmatter(body)
    if not fm or sanitize_skill_name(fm.get("name", "")) != name:
        print(f"[harness] skill update - fetched body fails validation (name must stay {name})")
        return False
    dest = os.path.join(cwd, ".harness", "skills", name, "SKILL.md")
    digest = sha256(body)
    if entry.get("sha256") == digest and installed_skill_digest(dest) == digest:
        print(f"[harness] ok - skill {name} already up to date")
        return True
    # Fetch outside the lock, then recheck the registration before either write.
    manifest = os.path.join(cwd, ".harness", "config.json")
    lock = manifest + ".skill-add.lock"
    try:
        stream = open(lock, "x", encoding="utf-8")
    except OSError:
        print("[harness] skill update - could not reserve the manifest for writing")
        return False
    published = False
    try:
        with stream:
            with open(manifest, encoding="utf-8") as existing:
                state = json.load(existing)
            pin = next((item for item in skill_pins(state) if item["name"] == name), None)
            if not pin or any(pin.get(key) != entry.get(key) for key in ("repo", "ref", "sha256")):
                raise ValueError("registration changed")
            pin.update(sha256=digest, ts=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            os.chmod(lock, stat.S_IMODE(os.stat(manifest).st_mode))
            json.dump(state, stream, indent=2)
        current_digest = installed_skill_digest(dest)
        if current_digest != digest:
            write_project_file(dest, body, current_digest is not None, newline="")
        os.replace(lock, manifest)
        published = True
    except (ValueError, TypeError, OSError):
        print(f"[harness] skill update - could not update {name}; retry skill update")
        return False
    finally:
        if not published:
            os.unlink(lock)
    print(f"[harness] ok - skill {name} updated")
    return True

def cmd_memory_show():
    text = read_text(os.path.join(os.getcwd(), "MEMORY.md"))
    if text is None:
        print("[harness] memory - no MEMORY.md here (run harness init)")
    else:
        print(text)
    return True

def cmd_memory_stats(as_json=False):
    active = read_utf8_text("MEMORY.md")
    archive = read_utf8_text("MEMORY.archive.md")
    if active is None or (archive is None and os.path.exists("MEMORY.archive.md")):
        error = "missing or unreadable memory file"
        print(json.dumps({"error": error}) if as_json else f"[harness] memory - {error}")
        return False

    def metrics(text):
        return {"tokens": est_tokens(text),
                "lines": text.count("\n") + int(bool(text) and not text.endswith("\n")),
                "sections": len(re.findall(r"^#{1,6}[ \t]", text, re.M))}

    opts = read_optimizations(os.getcwd())
    current = metrics(active)
    history = metrics(archive) if archive is not None else None
    if as_json:
        print(json.dumps({"active": current, "archive": history,
                          "prune": opts.get("prune-memory") is not False,
                          "rotate": opts.get("archive-rotate") is not False}))
    else:
        print(f"  MEMORY.md ~{fmt_tok(current['tokens'])} tokens, {current['lines']} lines, {current['sections']} sections")
        if history:
            print(f"  MEMORY.archive.md ~{fmt_tok(history['tokens'])} tokens, {history['lines']} lines")
    return True


def cmd_memory_search(term):
    q = (term or "").strip().lower()
    if not q:
        print("[harness] memory search - give a term to find")
        return False
    hits = 0
    for f in ("MEMORY.md", "MEMORY.archive.md"):
        text = read_text(os.path.join(os.getcwd(), f))
        if text is None:
            continue
        for i, l in enumerate(text.split("\n")):
            if hits < 20 and q in l.lower():
                print(f"  {f}:{i + 1}: {l.strip()[:120]}")
                hits += 1
    if hits == 0:
        print(f"[harness] memory - no hits for \"{(term or '').strip()}\"")
    return True

def cmd_memory_backup(archive=False):
    base = "MEMORY.archive" if archive else "MEMORY"
    mem_file = os.path.join(os.getcwd(), base + ".md")
    if os.path.islink(mem_file) or not os.path.isfile(mem_file):
        print(f"[harness] memory - no regular {base}.md here")
        return False
    stamp = time.strftime("%Y-%m-%d", time.gmtime())
    try:
        with open(mem_file, "rb") as source:
            mode = stat.S_IMODE(os.fstat(source.fileno()).st_mode)
            number = 1
            while True:
                suffix = "" if number == 1 else f"-{number}"
                dest = os.path.join(os.getcwd(), f"{base}.backup.{stamp}{suffix}.md")
                try:
                    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode)
                    break
                except FileExistsError:
                    number += 1
            try:
                with os.fdopen(fd, "wb") as backup:
                    shutil.copyfileobj(source, backup)
            except OSError:
                os.unlink(dest)
                raise
    except FileNotFoundError:
        print("[harness] memory - no MEMORY.md here (run harness init)")
        return False
    except OSError:
        print("[harness] FAIL - memory: could not write backup")
        return False
    print(f"[harness] ok - memory backed up to {os.path.basename(dest)}")
    return True

def cmd_memory_edit():
    mem_file = os.path.join(os.getcwd(), "MEMORY.md")
    if not os.path.isfile(mem_file):
        print("[harness] memory - no MEMORY.md here (run harness init)")
        return False
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(f"[harness] memory - no terminal, edit {mem_file} by hand")
        return False
    editor = shlex.split(os.environ.get("EDITOR") or os.environ.get("VISUAL") or "vi")
    try:
        r = subprocess.run(editor + [mem_file])
        return r.returncode == 0
    except OSError:
        print("[harness] memory - could not launch editor")
        return False

def cmd_instinct_list():
    root = self_root()
    if not root:
        missing_data("instinct")
        return False
    for h in list_hooks(root):
        print(f"  {h} {'exec' if is_exec(os.path.join(root, h)) else 'noexec'}")
    return True

def cmd_instinct_toggle(op, name):
    root = self_root()
    if not root:
        missing_data("instinct")
        return False
    if not name:
        print(f"[harness] instinct {op} - give a hook name")
        return False
    matched = [h for h in list_hooks(root) if name in h]
    if not matched:
        print(f"[harness] instinct - no hooks match \"{name}\"")
        return False
    # record intent in the manifest, or the next `doctor --fix` would
    # silently chmod the hooks back on (same list optimize maintains).
    cwd = os.getcwd()
    man_file = os.path.join(cwd, ".harness", "config.json")
    man = {"version": VERSION, "harness": [], "files": []}
    man_text = read_text(man_file)
    if man_text is not None:
        try:
            man = json.loads(man_text)
            if not isinstance(man, dict):
                print("[harness] FAIL - .harness/config.json corrupt (fix it first)")
                return False
        except ValueError:
            print("[harness] FAIL - .harness/config.json corrupt (fix it first)")
            return False
    disabled = set(x for x in (man.get("disabledByPerf", []) or []) if isinstance(x, str))
    done = 0
    for h in matched:
        try:
            os.chmod(os.path.join(root, h), 0o755 if op == "enable" else 0o644)
            disabled.add(h) if op == "disable" else disabled.discard(h)
            done += 1
        except OSError:
            pass
    man["disabledByPerf"] = sorted(disabled)
    try:
        os.makedirs(os.path.dirname(man_file), exist_ok=True)
        with open(man_file, "w", encoding="utf-8") as f:
            json.dump(man, f, indent=2)
    except OSError:
        print("[harness] warn - could not record disabled hooks")
    print(f"[harness] ok - instinct {op}d {done}/{len(matched)}")
    return done == len(matched)

def cmd_instinct_test(name):
    root = self_root()
    if not root:
        missing_data("instinct")
        return False
    if not name:
        print("[harness] instinct test - give a hook name")
        return False
    matched = [h for h in list_hooks(root) if name in h]
    if not matched:
        print(f"[harness] instinct - no hooks match \"{name}\"")
        return False
    bad = 0
    for h in matched:
        ms, status = run_hook(os.path.join(root, h))
        mark = "ok" if status == 0 else "FAIL"
        print(f"  {h} {ms:.0f}ms exit {'timeout' if status is None else status} {mark}")
        if status != 0:
            bad += 1
    return bad == 0

def cmd_adapter_list():
    root = self_root()
    if not root:
        missing_data("adapter")
        return False
    packaged = list_adapters(root)
    packaged_names = {a["name"] for a in packaged}
    for a in packaged:
        extra = f" - {a['json']['displayName']}" if a["json"] and a["json"].get("displayName") else ""
        err = f" ({a['error']})" if a["error"] else ""
        print(f"  {a['name']}{extra}{err}")
    for a in list_adapters(os.getcwd(), os.path.join(".harness", "adapters")):
        if a["name"] in packaged_names:
            err = f" ({a['error']})" if a["error"] else ""
            print(f"  {a['name']} (custom override){err}")
        else:
            err = f" ({a['error']})" if a["error"] else ""
            print(f"  {a['name']} (custom){err}")
    return True

def cmd_adapter_add(name):
    if not re.fullmatch(r"[a-z0-9-]+", name or ""):
        print("[harness] adapter add - want a lowercase-hyphen name")
        return False
    d = os.path.join(os.getcwd(), ".harness", "adapters", name)
    if os.path.exists(d):
        print(f"[harness] adapter add - {d} exists already")
        return False
    adapter_json = json.dumps({
        "name": name, "displayName": name, "skillPath": "",
        "hookPath": "", "memoryPath": "MEMORY.md", "agentsPath": "AGENTS.md",
        "transpile": "./transpile.sh",
        "notes": f"Fill in skillPath, then run: harness init --harness {name}",
    }, indent=2) + "\n"
    wrapper = ("#!/usr/bin/env bash\n"
               "# install this adapter's files into the current project.\n"
               "# delegates to harness init so there is one real implementation.\n"
               "set -euo pipefail\n"
               "if ! command -v harness >/dev/null 2>&1; then\n"
               f"  echo \"[{name}] harness not found - install it first\" >&2\n"
               "  exit 1\n"
               "fi\n"
               f"exec harness init --harness {name} --migrate\n")
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "adapter.json"), "w", encoding="utf-8") as f:
            f.write(adapter_json)
        with open(os.path.join(d, "transpile.sh"), "w", encoding="utf-8") as f:
            f.write(wrapper)
        os.chmod(os.path.join(d, "transpile.sh"), 0o755)
    except OSError:
        print(f"[harness] adapter add - could not scaffold {name}")
        return False
    print(f"[harness] ok - adapter {name} scaffolded (fill in skillPath, then: harness init --harness {name})")
    return True

def cmd_adapter_remove(name):
    if not re.fullmatch(r"[a-z0-9-]+", name or ""):
        print("[harness] adapter remove - want a lowercase-hyphen name")
        return False
    d = os.path.join(os.getcwd(), ".harness", "adapters", name)
    if not os.path.isdir(d) or not os.path.isfile(os.path.join(d, "adapter.json")):
        print(f"[harness] adapter remove - no custom adapter named \"{name}\"")
        return False
    try:
        shutil.rmtree(d)
    except OSError:
        print(f"[harness] adapter remove - could not remove {d}")
        return False
    print(f"[harness] ok - adapter {name} removed")
    return True

def cmd_skill_remove(name="", *extra):
    if extra or not name or name.lstrip().startswith("-"):
        print("[harness] skill remove - expected one skill name and no options")
        return False
    name = sanitize_skill_name(name)
    if not name:
        print("[harness] skill remove - give an added skill name")
        return False
    root = os.path.join(os.getcwd(), ".harness")
    manifest = os.path.join(root, "config.json")
    directory = os.path.join(root, "skills", name)
    lock = manifest + ".skill-add.lock"
    try:
        stream = open(lock, "x", encoding="utf-8")
    except OSError:
        print("[harness] skill remove - could not reserve the manifest for writing")
        return False
    published = False
    try:
        with stream:
            with open(manifest, encoding="utf-8") as existing:
                state = json.load(existing)
            pins = skill_pins(state)
            state["addedSkills"] = [pin for pin in pins if pin["name"] != name]
            if len(state["addedSkills"]) == len(pins):
                print(f'[harness] skill remove - no added skill named "{name}"')
                return False
            os.chmod(lock, stat.S_IMODE(os.stat(manifest).st_mode))
            json.dump(state, stream, indent=2)
        # Only SKILL.md belongs to the installation. The directory may predate it.
        if os.path.islink(directory):
            raise OSError("linked skill directory")
        try:
            os.unlink(os.path.join(directory, "SKILL.md"))
        except FileNotFoundError:
            pass
        os.replace(lock, manifest)
        published = True
        try:
            os.rmdir(directory)
        except OSError:
            pass  # Leave nonempty directories alone.
    except (ValueError, OSError):
        print(f"[harness] skill remove - could not remove {name}; check .harness/config.json")
        return False
    finally:
        if not published:
            os.unlink(lock)
    print(f"[harness] ok - skill {name} removed")
    return True

def cmd_skill_verify(namesel):
    added, corrupt = read_added_skills(os.getcwd())
    if corrupt:
        print("[harness] FAIL - .harness/config.json corrupt")
        return False
    lst = [a for a in added if a.get("name") == namesel] if namesel else added
    if namesel and not lst:
        print(f"[harness] skill verify - no added skill named \"{namesel}\"")
        return False
    if not lst:
        print("[harness] skill verify - no added skills (add one with: harness skill add owner/repo)")
        return True
    bad = [r for r in (verify_added_skill(os.getcwd(), a) for a in lst) if r]
    if bad:
        print(f"[harness] FAIL - skills: {', '.join(bad)}")
        return False
    print(f"[harness] ok - {len(lst)} added skill(s) verified")
    return True

def launch_shell():
    global _panel
    if use_color() and sys.stdin.isatty() and os.name == "posix":
        if __package__:
            from . import terminal_menu as panel
        else:
            import terminal_menu as panel
        _panel = panel
        if __package__:
            from .update_notice import should_offer
        else:
            from update_notice import should_offer

        notice = _update_ready

        def check_update():
            if should_offer("pip", self_root(), VERSION):
                notice.set()

        threading.Thread(target=check_update, daemon=True).start()
    def terminate(_signum, _frame):
        raise SystemExit(143)
    if _panel:
        previous = signal.signal(signal.SIGTERM, terminate)
        sys.stdout.write(_panel.ENTER)
        sys.stdout.flush()
    else:
        print("agent-harness" if _plain_menu else welcome())
    try:
        while not show_menu():
            pass
    finally:
        if _panel:
            sys.stdout.write(_panel.LEAVE)
            sys.stdout.flush()
            signal.signal(signal.SIGTERM, previous)
            _panel = None
    print("bye.")


def cmd_gui(args=None):
    """The web gui lives in the node build. Hand off to it when node and
    the compiled CLI are present; otherwise say exactly what to install."""
    argv = ["gui"]
    raw = list(getattr(args, "args", []) or [])
    if raw[:1] == ["--port"]:
        if len(raw) < 2 or not re.fullmatch(r"[0-9]+", raw[1] or ""):
            print("[harness] gui - --port needs a number (harness gui --port 5000)")
            return False
        argv += ["--port", raw[1]]
    node = shutil.which("node")
    root = self_root()
    dist = os.path.join(root, "dist", "harness", "cli.js") if root else ""
    if node and dist and os.path.isfile(dist):
        os.execvp(node, [node, dist] + argv)
        return True
    print("[harness] gui - needs the node build (curl installer or source checkout with node); plain pip installs cannot serve it")
    return False

def main():
    global _plain_menu
    p = argparse.ArgumentParser(prog="harness", description="harness - agent harness perf layer by TheElephantCoder")
    p.add_argument("--version", "-v", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    # `harness security --staged` is a valid spell; argparse would reject the
    # flag before dispatch gets a say, so normalize it to `security audit`.
    if len(sys.argv) > 2 and sys.argv[1] == "security" and sys.argv[2].startswith("--"):
        sys.argv.insert(2, "audit")
    if sys.argv[1:2] == ["context"]:
        sys.exit(cmd_context(sys.argv[2:]))
    sub.add_parser("context", help="rank project files for a task")
    if sys.argv[1:2] == ["cost"] and any(x in ("-h", "--help") for x in sys.argv[2:]):
        print("harness cost [path] [--all] [--json] [--budget N] [--group dir|ext]")
        return
    # Preserve option order without inventing a positional path for leading flags.
    if sys.argv[1:2] == ["cost"]:
        sys.exit(0 if cmd_cost(sys.argv[2:]) else 1)

    a = sub.add_parser("init")
    a.add_argument("--harness", default="auto")
    a.add_argument("--auto", action="store_true")
    a.add_argument("--migrate", action="store_true")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--force", action="store_true")

    b = sub.add_parser("doctor")
    b.add_argument("--fix", action="store_true")
    b.add_argument("--strict", action="store_true")
    b.add_argument("--json", action="store_true")

    c = sub.add_parser("bench")
    c.add_argument("--harness", help=argparse.SUPPRESS)
    c.add_argument("--task", help=argparse.SUPPRESS)
    c.add_argument("--compare", action="store_true")
    c.add_argument("--quick", action="store_true")

    u = sub.add_parser("upgrade")
    u.add_argument("--check", action="store_true")

    sub.add_parser("map", description="Index the current directory in .harness/MAP.md")

    for name in ["skill", "memory", "instinct", "research", "security", "optimize", "optimizations", "adapter", "cost", "status", "version"]:
        s = sub.add_parser(name)
        s.add_argument("args", nargs=argparse.REMAINDER)

    g = sub.add_parser("gui")
    g.add_argument("--port")

    p.add_argument("--plain", action="store_true", help="line-by-line interactive menu for screen readers")
    p.add_argument("--reduced-motion", action="store_true", help="skip the interactive startup animation")
    args = p.parse_args()
    _plain_menu = args.plain
    if args.reduced_motion:
        os.environ["HARNESS_REDUCED_MOTION"] = "1"
    if args.version:
        print(f"harness {VERSION}")
        return
    if not args.cmd:
        if sys.stdin.isatty() or args.plain or args.reduced_motion:
            launch_shell()
        else:
            p.print_help()
        return
    dispatch = {"init": cmd_init, "doctor": cmd_doctor, "bench": cmd_bench, "upgrade": cmd_upgrade,
                "optimize": cmd_optimize, "map": cmd_map}
    if args.cmd in dispatch:
        if not dispatch[args.cmd](args):
            sys.exit(1)
        return
    if args.cmd == "adapter" and args.args[:1] == ["add"]:
        if not cmd_adapter_add(args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "adapter" and (not args.args or args.args == ["list"]):
        if not cmd_adapter_list():
            sys.exit(1)
        return
    if args.cmd == "adapter" and args.args[:1] == ["remove"]:
        if not cmd_adapter_remove(args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "skill" and args.args[:1] == ["add"]:
        if not cmd_skill_add(args.args[1:]):
            sys.exit(1)
        return
    if args.cmd == "skill" and args.args[:1] == ["remove"]:
        if not cmd_skill_remove(*args.args[1:]):
            sys.exit(1)
        return
    if args.cmd == "skill" and args.args[:1] == ["verify"]:
        if not cmd_skill_verify(args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "skill" and (not args.args or args.args[:1] == ["list"]):
        if not cmd_skill_list():
            sys.exit(1)
        return
    if args.cmd == "skill" and args.args[:1] == ["search"]:
        if not cmd_skill_search(" ".join(args.args[1:])):
            sys.exit(1)
        return
    if args.cmd == "skill" and args.args[:1] == ["info"]:
        if not cmd_skill_info(args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "skill" and args.args[:1] == ["lint"]:
        if not cmd_skill_lint(args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "skill" and args.args[:1] == ["update"]:
        if not cmd_skill_update(args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "memory" and args.args[:1] == ["show"]:
        cmd_memory_show()
        return
    if args.cmd == "memory" and args.args[:1] == ["prune"]:
        if args.args[1:] == ["--dry-run"]:
            sys.exit(0 if prune_project_memory(preview=True) else 1)
        if args.args[1:]:
            print("usage: harness memory prune [--dry-run]")
            sys.exit(1)
        if not cmd_memory_prune():
            sys.exit(1)
        return
    if args.cmd == "memory" and args.args[:1] == ["sync"]:
        if not cmd_memory_sync(" ".join(args.args[1:]).strip()):
            sys.exit(1)
        return
    if args.cmd == "memory" and args.args[:1] == ["edit"]:
        if not cmd_memory_edit():
            sys.exit(1)
        return
    if args.cmd == "memory" and args.args[:1] == ["stats"]:
        if args.args[1:] not in ([], ["--json"]):
            print("usage: harness memory stats [--json]")
            sys.exit(1)
        if not cmd_memory_stats(args.args[1:] == ["--json"]):
            sys.exit(1)
        return
    if args.cmd == "memory" and args.args[:1] == ["search"]:
        if not cmd_memory_search(" ".join(args.args[1:])):
            sys.exit(1)
        return
    if args.cmd == "memory" and args.args[:1] == ["backup"]:
        if args.args[1:] not in ([], ["--archive"]):
            print("usage: harness memory backup [--archive]")
            sys.exit(1)
        if not cmd_memory_backup(args.args[1:] == ["--archive"]):
            sys.exit(1)
        return
    if args.cmd == "instinct" and (not args.args or args.args[:1] == ["list"]):
        if not cmd_instinct_list():
            sys.exit(1)
        return
    if args.cmd == "instinct" and args.args[:1] in (["enable"], ["disable"]):
        if not cmd_instinct_toggle(args.args[0], args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "instinct" and args.args[:1] == ["test"]:
        if not cmd_instinct_test(args.args[1] if len(args.args) > 1 else ""):
            sys.exit(1)
        return
    if args.cmd == "security" and (not args.args or args.args[0] in ("--staged",) or args.args[:1] in (["audit"], ["scan"])):
        the_rest = list(args.args or []) if args.args else []
        sub = the_rest[0] if the_rest and the_rest[0] in ("audit", "scan") else "audit"
        rest = the_rest[1:] if the_rest and the_rest[0] in ("audit", "scan") else the_rest
        if not cmd_security(sub, rest):
            sys.exit(1)
        return
    if args.cmd == "research":
        if not (args.args or []):
            cmd_research_list()
            return
        if (args.args or [])[:1] == ["search"]:
            if not cmd_research_search(" ".join((args.args or [])[1:])):
                sys.exit(1)
            return
        if (args.args or [])[:1] == ["remove"]:
            if not cmd_research_remove(" ".join((args.args or [])[1:])):
                sys.exit(1)
            return
        if not cmd_research(" ".join(args.args or [])):
            sys.exit(1)
        return
    if args.cmd == "optimizations":
        if not cmd_optimizations(list(args.args or [])):
            sys.exit(1)
        return
    if args.cmd == "cost":
        if not cmd_cost(list(args.args or [])):
            sys.exit(1)
        return
    if args.cmd == "status":
        if not cmd_status():
            sys.exit(1)
        return
    if args.cmd == "gui":
        raw = ["--port", args.port] if getattr(args, "port", None) else []
        if not cmd_gui(SimpleNamespace(args=raw)):
            sys.exit(1)
        return
    if args.cmd == "version":
        print(f"harness {VERSION}")
        return
    rest = " ".join(getattr(args, "args", []) or [])
    print(f"[harness] {args.cmd} {rest} - not implemented yet".rstrip())

if __name__ == "__main__":
    main()
