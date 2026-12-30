#!/usr/bin/env node
// harness cli - small shim, real logic lives in the scripts and hooks
// node >=20
import * as readline from "node:readline";
import { spawn, spawnSync } from "node:child_process";
import { isUtf8 } from "node:buffer";
import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as http from "node:http";
import * as https from "node:https";
import * as os from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
export const VERSION = "0.4.0";
// true while serving the web gui: prompts have no terminal to read from,
// so askQuestion/selectOption bail out and callers degrade gracefully.
let guiMode = false;
const ART = [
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
];
function termWidth() {
    const w = process.stdout.columns;
    return typeof w === "number" && w > 20 ? w : 80;
}
function centerLine(line, width) {
    const plain = line.replace(/\x1b\[[0-9;]*m/g, "");
    const pad = Math.max(0, Math.floor((width - plain.length) / 2));
    return " ".repeat(pad) + line;
}
// width override exists for tests; the live call reads the terminal.
export function welcome(width = termWidth()) {
    const rule = "·".repeat(width);
    const divider = "╌".repeat(width);
    // the starfield is 48 wide; on narrower screens it would wrap-tear,
    // so it steps aside and the banner carries the welcome alone.
    const art = width < 50 ? "" : ART.map((l) => centerLine(l, width)).join("\n");
    const titleText = width < 31
        ? `agent-harness v${VERSION}`
        : `Welcome to agent-harness v${VERSION}`;
    const title = centerLine(bold(titleText), width);
    const sub = centerLine("Let's get started.", width);
    const credit = centerLine("by TheElephantCoder", width);
    return ([rule, "", art, "", title, "", sub, credit, ""].join("\n") + "\n" + divider);
}
function help() {
    console.log(`
harness v${VERSION} - agent harness perf layer by TheElephantCoder

usage: harness <command> [options]

  init [--harness <name>] [--auto] [--migrate] [--dry-run] [--force] install into current project
  doctor [--fix] [--strict] [--json]               verify install and project
  status                                         project snapshot: memory, skills, hooks, last bench
  bench [--compare] [--quick]                    measure costs, save baseline
  optimize                                       prune, run hooks and unload Ollama runners
  optimizations [enable|disable] [name|all]      list, toggle optimizations
  map                                            index repo to .harness/MAP.md
  context [query] [options]                      rank project files for a task (context --help)
  cost [path] [--all] [--json] [--budget N] [--group dir|ext] estimate and check token costs
  skill <list|search|info|add|remove|verify|lint|update> ... list, search, show, fetch, check, refresh skills
  memory <show|prune|sync|edit|stats|search|backup> [note] show, prune, append, edit, inspect MEMORY.md
  instinct <list|enable|disable|test> [name]     list, toggle, run hooks
  research [query|search|remove] ...             capture, find, drop findings
  security <audit|scan> [--staged]               run the audit script
  adapter <list|add|remove> [name]                 list, scaffold, drop harnesses
  upgrade [--check]                              self-update to latest
  gui [--port <n>]                               local web gui on 127.0.0.1

options:
  memory prune --dry-run, memory stats --json, memory backup --archive

  --plain           line-by-line interactive menu for screen readers
  --reduced-motion  skip the interactive startup animation
  -h, --help
  -v, --version

run with no args on a terminal to open the interactive menu.

examples:
  harness init --auto
  harness doctor --fix
  harness bench --quick --compare
  harness optimize

https://github.com/TheElephantCoder/agent-harness
`);
}
function parseArgs(argv) {
    const cmd = (argv[2] ?? "help");
    const flags = argv.slice(3);
    return { cmd, flags };
}
function useColor() {
    return (!plainMenu &&
        !!process.stdout.isTTY &&
        !process.env.NO_COLOR &&
        process.env.TERM !== "dumb");
}
let plainMenu = false;
let startupPending = true;
let panelScript = null;
let updateCheck = null;
let backedOut = false;
let activePicker = null;
function bold(text) {
    return useColor() ? `\x1b[1m${text}\x1b[0m` : text;
}
async function selectFallback(title, options, details) {
    console.log(bold(title));
    options.forEach((o, i) => {
        console.log(details[i] ? `  ${o} — ${details[i]}` : `  ${o}`);
    });
    const rl = readline.createInterface({
        input: process.stdin,
        output: process.stdout,
        terminal: false,
    });
    const answer = await new Promise((resolve) => {
        rl.question("Command name ❯ ", (a) => {
            resolve(a);
            rl.close();
        });
        rl.once("close", () => resolve(""));
    });
    const query = answer.trim().toLowerCase();
    if (!query)
        return -1;
    const exact = options.findIndex((o) => o.toLowerCase() === query);
    if (exact >= 0)
        return exact;
    const matches = options.filter((o) => o.toLowerCase().includes(query));
    return matches.length === 1 ? options.indexOf(matches[0]) : -1;
}
async function selectOption(title, options, details = [], initial = 0) {
    if (panelScript && options.length <= 253) {
        const showUpdate = title === "What do you want to do?" && updateCheck !== null;
        const picker = spawn("python3", [
            panelScript,
            JSON.stringify({
                title,
                options,
                details,
                initial,
                version: VERSION,
                startup: startupPending,
                update_pipe: showUpdate,
            }),
        ], { stdio: showUpdate ? ["inherit", "inherit", "inherit", "pipe"] : "inherit" });
        const notice = picker.stdio[3];
        if (showUpdate && notice && "end" in notice) {
            notice.on("error", () => { }); // the menu may close before the check finishes
            void updateCheck?.then((available) => {
                if (!notice.destroyed)
                    notice.end(available ? "1" : "0");
            });
        }
        startupPending = false;
        activePicker = picker;
        const status = await new Promise((resolve) => {
            picker.once("error", () => resolve(null));
            picker.once("close", resolve);
        });
        activePicker = null;
        if (status !== null && status >= 0 && status <= options.length) {
            const choice = status - 1;
            backedOut = choice < 0 || options[choice] === "Back";
            return choice;
        }
    }
    // arrow redraw math assumes no line wraps (longest line is 44 cells),
    // so narrow screens get the numbered fallback instead of torn redraws.
    if (guiMode)
        return -1;
    if (plainMenu ||
        !process.stdin.isTTY ||
        !process.stdout.isTTY ||
        termWidth() < 45) {
        return selectFallback(title, options, details);
    }
    return new Promise((resolve) => {
        let index = 0;
        let rendered = 0;
        let finished = false;
        const stdin = process.stdin;
        const hint = "↑↓ to move · enter to select · esc back";
        const draw = () => {
            let out = `${bold(title)}\n`;
            options.forEach((o, i) => {
                out += i === index ? `${bold(`❯ ${o}`)}\n` : `  ${o}` + "\n";
            });
            out += `${hint}\n`;
            const lines = out.split("\n").length;
            if (rendered > 0) {
                process.stdout.write(`\x1b[${rendered}A`);
            }
            out.split("\n").forEach((l) => {
                process.stdout.write("\x1b[G\x1b[K" + l + "\n");
            });
            rendered = lines;
        };
        const done = (n) => {
            if (finished)
                return;
            finished = true;
            stdin.setRawMode(false);
            stdin.removeAllListeners("keypress");
            stdin.pause();
            resolve(n);
        };
        readline.emitKeypressEvents(stdin);
        stdin.setRawMode(true);
        stdin.resume();
        stdin.on("keypress", (_ch, key) => {
            if (!key) {
                return;
            }
            if (key.ctrl && key.name === "c") {
                process.stdout.write("\n");
                done(-1);
                return;
            }
            if (key.name === "return" || key.name === "enter") {
                process.stdout.write("\n");
                done(index);
                return;
            }
            if (key.name === "up" || key.name === "k") {
                index = (index - 1 + options.length) % options.length;
                draw();
                return;
            }
            if (key.name === "down" || key.name === "j") {
                index = (index + 1) % options.length;
                draw();
                return;
            }
            if (key.name === "escape" || key.name === "q") {
                process.stdout.write("\n");
                done(-1);
                return;
            }
        });
        draw();
    });
}
async function askQuestion(prompt) {
    // under the web gui there is no terminal to ask on: callers treat ""
    // as "cancelled", so every guided flow degrades to a usage message.
    if (guiMode)
        return "";
    const rl = readline.createInterface({
        input: process.stdin,
        output: process.stdout,
        terminal: plainMenu ? false : undefined,
    });
    try {
        const answer = await new Promise((resolve) => {
            rl.question(`${prompt} `, (a) => {
                resolve(a.trim());
            });
            rl.on("close", () => resolve(""));
        });
        return answer;
    }
    catch {
        return "";
    }
    finally {
        try {
            rl.close();
        }
        catch {
            // ignore
        }
    }
}
async function pickAdapter(title) {
    const root = selfRoot();
    if (!root) {
        console.log("[harness] adapter - cannot locate install");
        return null;
    }
    const names = listAdapters(root)
        .filter((a) => a.json)
        .map((a) => a.name);
    const picked = await selectOption(title, [...names, "Back"]);
    if (picked < 0 || picked >= names.length)
        return null;
    return names[picked];
}
async function showMenu() {
    const options = [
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
    ];
    const picked = await selectOption("What do you want to do?", options);
    if (picked < 0 || picked === options.length - 1)
        return true;
    if (picked === 0) {
        await setupMenu();
    }
    else if (picked === 1) {
        await checkMenu();
    }
    else if (picked === 2) {
        await runCommand("status", []);
    }
    else if (picked === 3) {
        await benchMenu();
    }
    else if (picked === 4) {
        if (await confirmPrune(true))
            await runCommand("optimize", []);
    }
    else if (picked === 5) {
        await showSettings();
        return false;
    }
    else if (picked === 6) {
        await runCommand("map", []);
    }
    else if (picked === 7) {
        await skillsMenu();
    }
    else if (picked === 8) {
        await memoryMenu();
    }
    else if (picked === 9) {
        await instinctMenu();
    }
    else if (picked === 10) {
        await researchMenu();
    }
    else if (picked === 11) {
        await securityMenu();
    }
    else if (picked === 12) {
        await adapterMenu();
    }
    else if (picked === 13) {
        if (await runCommand("upgrade", []))
            updateCheck = null;
    }
    else if (picked === 14) {
        await localModelsMenu();
    }
    else if (picked === 15) {
        await runCommand("gui", []);
    }
    else if (picked === 16) {
        const kind = await selectOption("Task context", [
            "Find source", "Review staged files", "Working changes", "Back",
        ]);
        if (kind === 0) {
            const query = await askQuestion("Search tracked code for?");
            if (query)
                await runCommand("context", ["--lines", "2", "--", query]);
        }
        else if (kind === 1 || kind === 2) {
            await runCommand("context", [kind === 1 ? "--staged" : "--changed", "--markdown"]);
        }
    }
    else if (picked === 17) {
        const kind = await selectOption("Token costs", ["Files", "Directories", "Extensions", "Back"]);
        if (kind === 0)
            await runCommand("cost", []);
        if (kind === 1 || kind === 2)
            await runCommand("cost", ["--group", kind === 1 ? "dir" : "ext"]);
    }
    if (panelScript && !backedOut)
        await askQuestion("Press Enter to return to the menu.");
    return false;
}
function reportUnload(freed) {
    if (freed.count === 0 && freed.stuck === 0) {
        console.log("[harness] ok - local models: no resident ollama runners");
        return;
    }
    const alive = ollamaApi("/api/tags") !== null;
    if (freed.count > 0) {
        console.log(`[harness] ok - local models: unloaded ${freed.count} resident runner(s), ~${fmtMem(freed.freedKb)} freed${alive ? " (server healthy, reloads on next use)" : " (ollama api unreachable after unload - restart ollama if needed)"}`);
    }
    if (freed.stuck > 0) {
        console.log(`[harness] warn - ${freed.stuck} runner(s) would not die (still resident, excluded from the freed total)`);
    }
}
async function localModelsMenu() {
    const picked = await selectOption("Local models", [
        "Show resident models",
        "Unload idle runners",
        "Back",
    ]);
    if (picked === 0) {
        const ol = ollamaState();
        if (ol === null) {
            console.log("[harness] local models: ollama not detected");
        }
        else {
            const names = ol.models.map((m) => m.name).join(", ");
            console.log(`[harness] local models: ${ol.runners.length} resident ~${fmtMem(ol.totalKb)}${names ? ` (${names})` : ""}`);
        }
    }
    else if (picked === 1) {
        reportUnload(unloadOllamaRunners());
    }
}
async function setupMenu() {
    const picked = await selectOption("Set up this project", [
        "Auto-detect + install",
        "Install for a specific harness",
        "Migrate (fill gaps)",
        "Preview only",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("init", ["--auto"]);
    }
    else if (picked === 1) {
        const name = await pickAdapter("Install for which harness?");
        if (name) {
            const initialized = fs.existsSync(path.join(process.cwd(), ".harness", "config.json"));
            await runCommand("init", initialized ? ["--harness", name, "--migrate"] : ["--harness", name]);
        }
    }
    else if (picked === 2) {
        await runCommand("init", ["--migrate"]);
    }
    else if (picked === 3) {
        await runCommand("init", ["--auto", "--dry-run"]);
    }
}
async function checkMenu() {
    const picked = await selectOption("Check setup", [
        "Check",
        "Check + fix",
        "Strict check",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("doctor", []);
    }
    else if (picked === 1) {
        await runCommand("doctor", ["--fix"]);
    }
    else if (picked === 2) {
        await runCommand("doctor", ["--strict"]);
    }
}
async function benchMenu() {
    const picked = await selectOption("Run benchmark", [
        "Quick",
        "Full",
        "Compare with baseline",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("bench", ["--quick"]);
    }
    else if (picked === 1) {
        await runCommand("bench", []);
    }
    else if (picked === 2) {
        await runCommand("bench", ["--compare"]);
    }
}
async function skillsMenu() {
    const picked = await selectOption("Skills", [
        "List",
        "Search",
        "Show info",
        "Add",
        "Remove",
        "Verify",
        "Lint",
        "Update",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("skill", ["list"]);
    }
    else if (picked === 1) {
        const q = await askQuestion("Search skills for?");
        if (q)
            await runCommand("skill", ["search", q]);
    }
    else if (picked === 2) {
        const n = await askQuestion("Which skill?");
        if (n)
            await runCommand("skill", ["info", n]);
    }
    else if (picked === 3) {
        const s = await askQuestion("Add what? (owner/repo, URL, or --path dir)");
        if (s)
            await runCommand("skill", ["add", ...s.split(/\s+/)]);
    }
    else if (picked === 4) {
        const n = await askQuestion("Remove which added skill?");
        if (n)
            await runCommand("skill", ["remove", n]);
    }
    else if (picked === 5) {
        await runCommand("skill", ["verify"]);
    }
    else if (picked === 6) {
        await runCommand("skill", ["lint"]);
    }
    else if (picked === 7) {
        const n = await askQuestion("Update which added skill?");
        if (n)
            await runCommand("skill", ["update", n]);
    }
}
async function confirmPrune(optimize = false) {
    if (!pruneProjectMemory(true))
        return false;
    if (optimize)
        console.log("Optimize may format files and interrupt active Ollama runners.");
    const answer = await askQuestion(optimize ? "Run optimize? [y/N]" : "Apply pruning? [y/N]");
    return /^(y|yes)$/i.test(answer.trim());
}
async function memoryMenu() {
    const picked = await selectOption("Memory", [
        "Show",
        "Prune",
        "Sync a note",
        "Edit",
        "Stats",
        "Search",
        "Backup",
        "Backup archive",
        "Preview pruning",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("memory", ["show"]);
    }
    else if (picked === 1) {
        if (await confirmPrune())
            await runCommand("memory", ["prune"]);
    }
    else if (picked === 2) {
        const n = await askQuestion("Note to append?");
        if (n)
            await runCommand("memory", ["sync", n]);
    }
    else if (picked === 3) {
        await runCommand("memory", ["edit"]);
    }
    else if (picked === 4) {
        await runCommand("memory", ["stats"]);
    }
    else if (picked === 5) {
        const n = await askQuestion("Search memory for?");
        if (n)
            await runCommand("memory", ["search", n]);
    }
    else if (picked === 6) {
        await runCommand("memory", ["backup"]);
    }
    else if (picked === 7) {
        await runCommand("memory", ["backup", "--archive"]);
    }
    else if (picked === 8) {
        await runCommand("memory", ["prune", "--dry-run"]);
    }
}
async function instinctMenu() {
    const picked = await selectOption("Instincts", [
        "List",
        "Enable",
        "Disable",
        "Test hook",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("instinct", ["list"]);
    }
    else if (picked === 1 || picked === 2) {
        const n = await askQuestion(`${picked === 1 ? "Enable" : "Disable"} which hook?`);
        if (n)
            await runCommand("instinct", [picked === 1 ? "enable" : "disable", n]);
    }
    else if (picked === 3) {
        const n = await askQuestion("Test which hook?");
        if (n)
            await runCommand("instinct", ["test", n]);
    }
}
async function researchMenu() {
    const picked = await selectOption("Research", [
        "List findings",
        "Capture query",
        "Search findings",
        "Remove",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("research", []);
    }
    else if (picked === 1) {
        const q = await askQuestion("Query to capture?");
        if (q)
            await runCommand("research", [q]);
    }
    else if (picked === 2) {
        const q = await askQuestion("Search findings for?");
        if (q)
            await runCommand("research", ["search", q]);
    }
    else if (picked === 3) {
        const n = await askQuestion("Remove which finding?");
        if (n)
            await runCommand("research", ["remove", n]);
    }
}
async function securityMenu() {
    const picked = await selectOption("Security", [
        "Audit",
        "Staged scan",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("security", ["audit"]);
    }
    else if (picked === 1) {
        await runCommand("security", ["scan"]);
    }
}
async function adapterMenu() {
    const picked = await selectOption("Adapters", [
        "List",
        "Add",
        "Remove",
        "Back",
    ]);
    if (picked === 0) {
        await runCommand("adapter", ["list"]);
    }
    else if (picked === 1) {
        const n = await askQuestion("New adapter name? (lowercase-hyphen)");
        if (n)
            await runCommand("adapter", ["add", n]);
    }
    else if (picked === 2) {
        const n = await askQuestion("Remove which custom adapter?");
        if (n)
            await runCommand("adapter", ["remove", n]);
    }
}
async function showSettings() {
    let initial = 0;
    for (;;) {
        const values = readOptimizations(process.cwd());
        const labels = OPTIMIZATIONS.map((o) => `${values[o.name] ? "[on] " : "[off]"}  ${o.name}`);
        const picked = await selectOption("Settings", [...labels, "Back"], OPTIMIZATIONS.map((o) => o.desc), initial);
        if (picked < 0 || picked >= labels.length)
            return;
        initial = picked;
        const name = OPTIMIZATIONS[picked].name;
        if (!cmdOptimizations([values[name] ? "disable" : "enable", name]) &&
            panelScript)
            await askQuestion("Press Enter to return to Settings.");
    }
}
async function interactive() {
    const root = selfRoot();
    if (root &&
        process.platform !== "win32" &&
        !process.env.HARNESS_EMBEDDED_TERMINAL &&
        useColor() &&
        process.stdin.isTTY &&
        haveBin("python3")) {
        const script = path.join(root, "src", "harness", "terminal_menu.py");
        if (fs.existsSync(script))
            panelScript = script;
    }
    const restore = () => {
        if (!panelScript)
            return;
        panelScript = null;
        fs.writeSync(1, "\x1b[?1006l\x1b[?1000l\x1b[?25h\x1b[0m\x1b[?1049l");
    };
    const terminate = () => {
        if (activePicker) {
            activePicker.once("close", () => {
                restore();
                process.exit(143);
            });
            activePicker.kill("SIGTERM");
        }
        else {
            restore();
            process.exit(143);
        }
    };
    let checker = null;
    if (panelScript && root) {
        const script = path.join(path.dirname(panelScript), "update_notice.py");
        checker = spawn("python3", [script, "check", "npm", root, VERSION], { stdio: "ignore" });
        const child = checker;
        updateCheck = new Promise((resolve) => {
            child.once("error", () => resolve(false));
            child.once("close", (code) => resolve(code === 0));
        });
        process.once("exit", restore);
        process.once("SIGTERM", terminate);
        process.stdout.write("\x1b[?1049h\x1b[38;2;240;240;240;48;2;0;0;0m\x1b[2J\x1b[H");
    }
    else
        console.log(plainMenu ? "agent-harness" : welcome());
    try {
        while (!(await showMenu())) {
            /* return to the workspace */
        }
    }
    finally {
        checker?.kill();
        updateCheck = null;
        restore();
        process.removeListener("exit", restore);
        process.removeListener("SIGTERM", terminate);
    }
    console.log("bye.");
}
// same tarball the README install uses; registry publish is still pending,
// so self-update reinstalls from here instead of `npm update -g`.
const UPGRADE_TARBALL = "https://codeload.github.com/TheElephantCoder/agent-harness/tar.gz/refs/heads/main";
const NPM_MANUAL = `npm install -g ${UPGRADE_TARBALL}`;
// install root of the running copy, or null when it cannot be located.
function selfRoot() {
    try {
        const self = fs.realpathSync(fileURLToPath(import.meta.url));
        const root = path.dirname(path.dirname(path.dirname(self)));
        const pkg = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"));
        if (pkg?.name === "@theelephantcoder/agent-harness")
            return root;
    }
    catch {
        // fall through to manual instructions
    }
    return null;
}
export function haveBin(bin) {
    // Presence check only: scan PATH in-process instead of spawning
    // `bin --version` (~10-20ms a call). Callers run the binary for real
    // when it matters, so a broken-but-present binary still fails honestly.
    try {
        if (bin.includes(path.sep)) {
            fs.accessSync(bin, fs.constants.X_OK);
            return fs.statSync(bin).isFile();
        }
        const dirs = (process.env.PATH ?? "").split(path.delimiter);
        const exts = process.platform === "win32"
            ? (process.env.PATHEXT ?? ".EXE").split(";")
            : [""];
        for (const d of dirs) {
            if (!d)
                continue;
            for (const e of exts) {
                const f = path.join(d, bin + e);
                try {
                    fs.accessSync(f, fs.constants.X_OK);
                    if (fs.statSync(f).isFile())
                        return true;
                }
                catch {
                    // next candidate
                }
            }
        }
    }
    catch {
        // not found
    }
    return false;
}
// branch tarballs are cached aggressively (npm served a stale one twice),
// so upgrade resolves main to a sha and installs the immutable sha tarball.
function resolveMainSha() {
    return new Promise((resolve) => {
        try {
            const req = https.get("https://api.github.com/repos/TheElephantCoder/agent-harness/commits/main", {
                headers: {
                    "User-Agent": "agent-harness",
                    Accept: "application/vnd.github+json",
                },
            }, (res) => {
                let body = "";
                res.on("data", (c) => {
                    body += c;
                });
                res.on("end", () => {
                    const m = /"sha"\s*:\s*"([0-9a-f]{40})"/.exec(body);
                    resolve(res.statusCode === 200 && m ? m[1] : null);
                });
            });
            req.setTimeout(10000, () => {
                req.destroy();
                resolve(null);
            });
            req.on("error", () => resolve(null));
        }
        catch {
            resolve(null);
        }
    });
}
function plainLen(s) {
    return s.replace(/\x1b\[[0-9;]*m/g, "").length;
}
const UPGRADE_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"];
function useUpgradeBar() {
    return (!!process.stdout.isTTY && process.env.TERM !== "dumb" && termWidth() >= 50);
}
function upgradeBar(pct, stage, frame) {
    const width = termWidth();
    const head = `upgrade ${frame} `;
    const tail = ` ${Math.round(pct)}% ${stage}`;
    const barWidth = Math.max(10, width - plainLen(head) - plainLen(tail) - 2);
    const filled = Math.min(barWidth, Math.round((pct / 100) * barWidth));
    const bar = "█".repeat(filled) + "░".repeat(barWidth - filled);
    return `\r${head}[${bar}]${tail}`;
}
// npm quiets down when piped, so its output is captured and only the
// tail is shown on failure. the bar creeps toward 90% while npm works.
function runNpmUpgrade(url) {
    return new Promise((resolve) => {
        const child = spawn("npm", ["install", "-g", url], {
            stdio: ["ignore", "pipe", "pipe"],
        });
        let out = "";
        child.stdout?.on("data", (d) => {
            out += d.toString();
        });
        child.stderr?.on("data", (d) => {
            out += d.toString();
        });
        child.on("error", () => resolve({ status: 1, out }));
        child.on("close", (status) => resolve({ status, out }));
    });
}
async function animatedNpmUpgrade(pinned, label) {
    let frame = 0;
    let pct = 18;
    let stage = `reinstalling ${label}`;
    const draw = () => {
        process.stdout.write(upgradeBar(pct, stage, UPGRADE_FRAMES[frame % UPGRADE_FRAMES.length]));
    };
    process.stdout.write("\x1b[?25l");
    const tick = setInterval(() => {
        frame += 1;
        pct = Math.min(90, pct + (90 - pct) * 0.06 + 0.25);
        draw();
    }, 90);
    try {
        draw();
        const result = await runNpmUpgrade(pinned);
        stage = result.status === 0 ? "verifying" : "failed";
        pct = 100;
        frame += 1;
        draw();
        return result;
    }
    finally {
        clearInterval(tick);
        process.stdout.write("\x1b[?25h\n");
    }
}
export function cmpVersions(a, b) {
    const pa = a.split(".").map((n) => parseInt(n, 10) || 0);
    const pb = b.split(".").map((n) => parseInt(n, 10) || 0);
    for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
        if ((pa[i] ?? 0) !== (pb[i] ?? 0))
            return (pa[i] ?? 0) < (pb[i] ?? 0) ? -1 : 1;
    }
    return 0;
}
// read-only version of upgrade: report only, change nothing.
async function cmdUpgradeCheck() {
    const root = selfRoot();
    if (root && fs.existsSync(path.join(root, ".git"))) {
        const r = spawnSync("git", ["rev-parse", "--short", "HEAD"], {
            cwd: root,
            encoding: "utf8",
        });
        const head = typeof r.stdout === "string" ? r.stdout.trim() : "";
        const sha = await resolveMainSha();
        if (!sha) {
            console.log("[harness] upgrade check - could not reach github");
            return false;
        }
        if (head === sha.slice(0, 7)) {
            console.log(`[harness] ok - up to date (${head})`);
        }
        else {
            console.log(`[harness] upgrade available - local ${head || "?"}, main ${sha.slice(0, 7)} (run: git pull)`);
        }
        return true;
    }
    const npmManaged = !!root &&
        root.includes(["node_modules", "@theelephantcoder", "agent-harness"].join(path.sep));
    if (npmManaged && root) {
        let installed = VERSION;
        try {
            installed =
                JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"))
                    .version ?? VERSION;
        }
        catch {
            // keep compiled-in VERSION
        }
        const text = await fetchText("https://raw.githubusercontent.com/TheElephantCoder/agent-harness/main/package.json", 64 * 1024);
        if (!text) {
            console.log("[harness] upgrade check - could not reach github");
            return false;
        }
        let main = null;
        try {
            main = JSON.parse(text).version ?? null;
        }
        catch {
            main = null;
        }
        if (!main) {
            console.log("[harness] upgrade check - could not read main version");
            return false;
        }
        if (cmpVersions(installed, main) >= 0) {
            console.log(`[harness] ok - up to date (v${installed})`);
        }
        else {
            console.log(`[harness] upgrade available - installed v${installed}, main v${main} (run: harness upgrade)`);
        }
        return true;
    }
    // brew/apt/manual installs: same pointers upgrade itself prints.
    if (root &&
        root.includes([path.sep + "Cellar", "agent-harness"].join(path.sep))) {
        console.log("[harness] upgrade check - brew install: compare with `brew info agent-harness` (upgrade: brew upgrade agent-harness)");
        return true;
    }
    if (root &&
        root.includes([path.sep + "usr", "lib", "agent-harness"].join(path.sep))) {
        console.log("[harness] upgrade check - apt install (upgrade: sudo apt update && sudo apt upgrade agent-harness)");
        return true;
    }
    console.log(`[harness] upgrade check - manual install (upgrade: ${NPM_MANUAL})`);
    return true;
}
async function selfUpgrade() {
    const root = selfRoot();
    if (root && fs.existsSync(path.join(root, ".git"))) {
        if (panelScript) {
            const script = path.join(path.dirname(panelScript), "update_notice.py");
            return spawnSync("python3", [script, "update-checkout", root], { stdio: "inherit" }).status === 0;
        }
        console.log("[harness] source checkout - run: git pull");
        return true;
    }
    const npmManaged = !!root &&
        root.includes(["node_modules", "@theelephantcoder", "agent-harness"].join(path.sep));
    if (npmManaged && root) {
        if (!haveBin("npm")) {
            console.log(`[harness] npm not found - run: ${NPM_MANUAL}`);
            return false;
        }
        const sha = await resolveMainSha();
        const url = sha
            ? `https://codeload.github.com/TheElephantCoder/agent-harness/tar.gz/${sha}`
            : UPGRADE_TARBALL;
        const tag = sha ? sha.slice(0, 7) : "latest";
        if (useUpgradeBar()) {
            const result = await animatedNpmUpgrade(url, tag);
            if (result.status !== 0) {
                const tail = result.out.trim().split("\n").slice(-12).join("\n");
                if (tail)
                    console.log(tail);
                console.log(`[harness] upgrade failed - try: ${NPM_MANUAL}`);
                return false;
            }
        }
        else {
            console.log(`[harness] upgrade - reinstalling ${sha ? sha.slice(0, 7) : "latest"} via npm...`);
            const r = spawnSync("npm", ["install", "-g", url], {
                stdio: "inherit",
            });
            if (r.status !== 0) {
                console.log(`[harness] upgrade failed - try: ${NPM_MANUAL}`);
                return false;
            }
        }
        let v = VERSION;
        try {
            v =
                JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"))
                    .version ?? VERSION;
        }
        catch {
            // keep compiled-in VERSION
        }
        console.log(`[harness] upgraded to v${v} - takes effect on next run`);
        return true;
    }
    if (root &&
        root.includes([path.sep + "Cellar", "agent-harness"].join(path.sep))) {
        console.log("[harness] brew install detected - run: brew upgrade agent-harness");
        return true;
    }
    if (root &&
        root.includes([path.sep + "usr", "lib", "agent-harness"].join(path.sep))) {
        console.log("[harness] apt install detected - run: sudo apt update && sudo apt upgrade agent-harness");
        return true;
    }
    console.log(`[harness] cannot self-update this install - run: ${NPM_MANUAL}`);
    return false;
}
// ---------- real inspection: everything below measures the disk ----------
function readText(p) {
    try {
        return fs.readFileSync(p, "utf8");
    }
    catch {
        return null;
    }
}
// ~4 chars per token for markdown. always printed with a ~ prefix.
const CHARS_PER_TOKEN = 4;
function characterCount(text) {
    // Each supplementary code point occupies two UTF-16 units in JS.
    let characters = text.length;
    const supplementary = /[\u{10000}-\u{10FFFF}]/gu;
    while (supplementary.test(text))
        characters--;
    return characters;
}
export function estTokens(text) {
    return Math.ceil(characterCount(text) / CHARS_PER_TOKEN);
}
export function fmtTok(t) {
    return t >= 1000 ? `${(t / 1000).toFixed(1)}k` : `${t}`;
}
const FRONTMATTER = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/;
export function parseFrontmatter(text) {
    const m = FRONTMATTER.exec(text);
    if (!m)
        return null;
    const out = {};
    for (const line of m[1].split("\n")) {
        const i = line.indexOf(":");
        if (i === -1)
            continue;
        out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
    }
    if (!out.name || !out.description)
        return null;
    return { name: out.name, desc: out.description };
}
function listSkills(root) {
    let entries = [];
    try {
        entries = fs.readdirSync(path.join(root, "skills")).sort();
    }
    catch {
        return [];
    }
    const out = [];
    for (const e of entries) {
        const f = path.join(root, "skills", e, "SKILL.md");
        const text = readText(f);
        if (text === null)
            continue;
        const fm = parseFrontmatter(text);
        out.push({
            name: e,
            file: f,
            tokens: estTokens(text),
            desc: fm?.desc ?? "",
            fmOk: !!fm,
        });
    }
    return out;
}
function listHooks(root) {
    let groups = [];
    try {
        groups = fs.readdirSync(path.join(root, "instincts")).sort();
    }
    catch {
        return [];
    }
    const out = [];
    for (const g of groups) {
        let files = [];
        try {
            files = fs.readdirSync(path.join(root, "instincts", g)).sort();
        }
        catch {
            continue;
        }
        for (const f of files) {
            if (f.endsWith(".sh"))
                out.push(path.join("instincts", g, f));
        }
    }
    return out;
}
function listAdapters(root, sub = "adapters") {
    const base = path.join(root, sub);
    let entries = [];
    try {
        entries = fs.readdirSync(base).sort();
    }
    catch {
        return [];
    }
    const out = [];
    for (const e of entries) {
        const d = path.join(base, e);
        try {
            if (!fs.statSync(d).isDirectory())
                continue;
        }
        catch {
            continue;
        }
        const text = readText(path.join(d, "adapter.json"));
        if (text === null) {
            out.push({ name: e, json: null, error: "missing adapter.json" });
            continue;
        }
        try {
            const json = JSON.parse(text);
            const required = ["name", "skillPath"];
            const optional = ["agentsPath", "memoryPath", "hookPath", "displayName", "transpile"];
            const invalid = required.find((key) => typeof json?.[key] !== "string" || !json[key].trim())
                ?? optional.find((key) => json[key] != null && typeof json[key] !== "string");
            if (invalid) {
                out.push({ name: e, json: null, error: `invalid ${invalid}` });
            }
            else {
                out.push({ name: json.name, json, error: null });
            }
        }
        catch {
            out.push({ name: e, json: null, error: "invalid JSON" });
        }
    }
    return out;
}
function isExec(p) {
    try {
        fs.accessSync(p, fs.constants.X_OK);
        return true;
    }
    catch {
        return false;
    }
}
export function fmtMem(kb) {
    const mb = kb / 1024;
    return mb >= 1024 ? `${(mb / 1024).toFixed(1)}GB` : `${Math.round(mb)}MB`;
}
// installed-size table from /api/ps. exported for tests.
export function parseOllamaPs(text) {
    try {
        const d = JSON.parse(text);
        if (!Array.isArray(d.models))
            return [];
        return d.models.map((m) => ({
            name: String(m.name ?? "?"),
            sizeKb: Math.round(Number(m.size_vram ?? m.size ?? 0) / 1024),
        }));
    }
    catch {
        return [];
    }
}
function ollamaApi(pathname) {
    try {
        const r = spawnSync("curl", ["-s", "-m", "5", `http://localhost:11434${pathname}`], {
            encoding: "utf8",
        });
        if (r.status !== 0)
            return null;
        const body = typeof r.stdout === "string" ? r.stdout : "";
        return body ? body : null;
    }
    catch {
        return null;
    }
}
function rssOf(pid) {
    try {
        const r = spawnSync("ps", ["-o", "rss=", "-p", String(pid)], {
            encoding: "utf8",
        });
        if (r.status !== 0)
            return null;
        const n = parseInt(String(r.stdout ?? "").trim(), 10);
        return Number.isFinite(n) ? n : null;
    }
    catch {
        return null;
    }
}
function runnerCmdline(pid) {
    try {
        const r = spawnSync("ps", ["-o", "args=", "-p", String(pid)], {
            encoding: "utf8",
        });
        if (r.status !== 0)
            return null;
        return String(r.stdout ?? "");
    }
    catch {
        return null;
    }
}
// identity check, re-run immediately before every kill: pids can be
// recycled, so "matched a minute ago" is not proof enough to signal.
// strictly safer than pkill -f, which never rechecks.
function isOllamaRunner(pid) {
    const args = runnerCmdline(pid);
    return (args !== null &&
        args.includes("llama-server") &&
        args.includes(".ollama/models"));
}
// resident ollama-managed runners only: other tools' llama-servers are
// never touched.
function ollamaRunnerPids() {
    let pids = [];
    try {
        const r = spawnSync("pgrep", ["-f", "llama-server"], { encoding: "utf8" });
        if (r.status !== 0)
            return [];
        pids = String(r.stdout ?? "")
            .split(/\s+/)
            .map(Number)
            .filter((n) => n > 0);
    }
    catch {
        return [];
    }
    return pids.filter(isOllamaRunner);
}
export function ollamaState() {
    const runners = [];
    for (const pid of ollamaRunnerPids()) {
        const rss = rssOf(pid);
        if (rss !== null)
            runners.push({ pid, rssKb: rss });
    }
    const psText = ollamaApi("/api/ps");
    if (runners.length === 0 && psText === null)
        return null;
    // /api/ps keeps listing models after their runners die externally, so
    // names are only shown when every listed model has a live runner.
    const listed = runners.length > 0 && psText !== null ? parseOllamaPs(psText) : [];
    const models = listed.length === runners.length ? listed : [];
    return {
        runners,
        totalKb: runners.reduce((t, r) => t + r.rssKb, 0),
        models,
    };
}
// SIGTERM, short grace, SIGKILL survivors. only ollama-managed runners;
// the server itself is never touched. every kill re-verifies identity
// first, and runners that survive everything are excluded from the freed
// total (reported as stuck). the next inference reloads transparently.
export function unloadOllamaRunners() {
    const held = new Map();
    for (const pid of ollamaRunnerPids()) {
        if (!isOllamaRunner(pid))
            continue;
        const rss = rssOf(pid) ?? 0;
        try {
            process.kill(pid, "SIGTERM");
        }
        catch {
            continue;
        }
        held.set(pid, rss);
    }
    if (held.size === 0)
        return { freedKb: 0, count: 0, stuck: 0 };
    const wait = new Int32Array(new SharedArrayBuffer(4));
    const deadline = Date.now() + 3000;
    const alive = (pid) => {
        try {
            process.kill(pid, 0);
            return true;
        }
        catch {
            return false;
        }
    };
    let pending = [...held.keys()].filter(alive);
    while (pending.length > 0 && Date.now() < deadline) {
        Atomics.wait(wait, 0, 0, 100);
        pending = pending.filter(alive);
    }
    for (const pid of pending) {
        if (!isOllamaRunner(pid)) {
            held.delete(pid);
            continue;
        }
        try {
            process.kill(pid, "SIGKILL");
        }
        catch {
            held.delete(pid);
        }
    }
    Atomics.wait(wait, 0, 0, 500);
    let freed = 0;
    let count = 0;
    let stuck = 0;
    for (const [pid, rss] of held) {
        if (alive(pid) && isOllamaRunner(pid)) {
            stuck += 1;
            continue;
        }
        freed += rss;
        count += 1;
    }
    return { freedKb: freed, count, stuck };
}
function timeMs(fn) {
    const t0 = process.hrtime.bigint();
    fn();
    return Number(process.hrtime.bigint() - t0) / 1e6;
}
function runHook(abs, timeoutMs) {
    const t0 = process.hrtime.bigint();
    const r = spawnSync("bash", [abs], {
        input: "",
        timeout: timeoutMs,
        stdio: ["pipe", "ignore", "ignore"],
    });
    return { ms: Number(process.hrtime.bigint() - t0) / 1e6, status: r.status };
}
const AUTO_MARKERS = {
    claude: ".claude",
    cursor: ".cursor",
    opencode: "opencode.json",
    "kiro-cli": ".kiro",
    "kiro-desktop": ".kiro",
    aider: ".aider.conf.yml",
    cline: ".clinerules",
    codex: ".agents",
    generic: "",
};
export function stripFm(text) {
    return text.replace(FRONTMATTER, "");
}
function hookFilename(rel) {
    return `${path.basename(path.dirname(rel))}--${path.basename(rel)}`;
}
// first "# comment" line of a hook script (shebang excluded by the space).
function hookBlurb(root, rel) {
    const text = readText(path.join(root, rel));
    if (text === null)
        return rel;
    for (const line of text.split("\n")) {
        const m = /^# (.+)/.exec(line);
        if (m)
            return m[1];
    }
    return rel;
}
export function sha256(data) {
    return createHash("sha256").update(data).digest("hex");
}
const OPENCODE_PLUGIN = `// harness opencode plugin: wires .harness/hooks into tool events.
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
`;
// Publish complete replacements and remove an incomplete file only if this call created it.
function writeProjectFile(file, text, replace, executable = false) {
    const parent = path.dirname(file);
    fs.mkdirSync(parent, { recursive: true });
    if (!replace) {
        const fd = fs.openSync(file, "wx");
        try {
            try {
                fs.writeFileSync(fd, text);
                if (executable)
                    fs.fchmodSync(fd, 0o755);
            }
            finally {
                fs.closeSync(fd);
            }
        }
        catch (error) {
            fs.unlinkSync(file);
            throw error;
        }
        return;
    }
    const mode = executable ? 0o755 : fs.statSync(file).mode & 0o777;
    const stage = fs.mkdtempSync(path.join(parent, ".harness-write-"));
    const temp = path.join(stage, "file");
    try {
        fs.writeFileSync(temp, text);
        fs.chmodSync(temp, mode);
        fs.renameSync(temp, file);
    }
    finally {
        fs.rmSync(stage, { recursive: true, force: true });
    }
}
function cmdInit(flags) {
    const root = selfRoot();
    if (!root) {
        console.log("[harness] init - cannot locate install");
        return false;
    }
    const migrate = flags.includes("--migrate");
    const dry = flags.includes("--dry-run");
    const forceAll = flags.includes("--force");
    const hi = flags.indexOf("--harness");
    if (hi !== -1 && (!flags[hi + 1] || flags[hi + 1].startsWith("--"))) {
        console.log("[harness] init - --harness needs a name (harness init --harness claude)");
        return false;
    }
    const explicit = hi !== -1
        ? (flags[hi + 1] ?? "")
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        : [];
    const cwd = process.cwd();
    const manFile = path.join(cwd, ".harness", "config.json");
    const prior = readText(manFile);
    const adapters = listAdapters(root).filter((a) => a.json);
    const byName = new Map(adapters.map((a) => [a.name, a]));
    for (const c of listAdapters(process.cwd(), path.join(".harness", "adapters"))) {
        byName.set(c.name, c);
    }
    let priorState = {};
    if (prior !== null) {
        try {
            const parsed = JSON.parse(prior);
            if (parsed && typeof parsed === "object" && !Array.isArray(parsed))
                priorState = parsed;
        }
        catch {
            // A corrupt manifest is rebuilt from the checkout.
        }
    }
    const pending = priorState.pendingInit;
    if (prior !== null && !Array.isArray(pending) && !migrate && !dry && !forceAll) {
        console.log("[harness] init - already initialized here (use --migrate to fill gaps)");
        return false;
    }
    const priorHarness = Array.isArray(priorState.harness)
        ? priorState.harness.filter((name) => byName.has(name))
        : [];
    let names;
    if (explicit.length > 0) {
        const unknown = explicit.filter((n) => !byName.has(n));
        if (unknown.length > 0) {
            console.log(`[harness] init - unknown harness: ${unknown.join(", ")} (try: harness adapter list)`);
            return false;
        }
        names = explicit;
    }
    else if (Array.isArray(pending)) {
        if (pending.some((name) => !byName.has(name))) {
            console.log("[harness] init - pending adapter unavailable; select an adapter with --harness");
            return false;
        }
        names = pending;
    }
    else if (migrate && priorHarness.length > 0) {
        names = priorHarness;
    }
    else {
        names = adapters
            .map((a) => a.name)
            .filter((n) => {
            const m = AUTO_MARKERS[n] ?? "";
            return m !== "" && fs.existsSync(path.join(process.cwd(), m));
        });
    }
    for (const name of names) {
        const adapter = byName.get(name);
        if (!adapter.json) {
            console.log(`[harness] init - adapter ${name}: ${adapter.error}`);
            return false;
        }
    }
    const tracked = new Set();
    const priorFiles = [];
    if (Array.isArray(priorState.files)) {
        for (const file of priorState.files) {
            if (typeof file !== "string" && typeof file?.path !== "string")
                continue;
            priorFiles.push(file);
            tracked.add(typeof file === "string" ? file : file.path);
        }
    }
    const written = [];
    const skipped = [];
    const planned = [];
    const recorded = new Map();
    for (const f of priorFiles) {
        if (typeof f !== "string")
            recorded.set(f.path, f.sha);
    }
    let failed = false;
    const memoryPaths = new Set(["MEMORY.md"]);
    const put = (rel, content, exec = false, force = false) => {
        const abs = path.join(cwd, rel);
        const exists = fs.existsSync(abs);
        let overwriting = force && tracked.has(rel);
        if (exists && !force && forceAll && !memoryPaths.has(rel)) {
            const want = recorded.get(rel);
            const current = want === undefined ? null : readText(abs);
            overwriting = current !== null && sha256(current) === want;
            if (!dry && want !== undefined && !overwriting) {
                console.log(`[harness] init - ${rel} edited by you, keeping (delete it to force overwrite)`);
            }
        }
        if (dry) {
            const action = !exists ? "write" : overwriting ? "overwrite" : "skip";
            planned.push({ rel, action });
            if (action === "skip")
                skipped.push(rel);
            else
                written.push({ rel, sha: sha256(content) });
            return;
        }
        if (!overwriting && exists) {
            skipped.push(rel);
            return;
        }
        try {
            writeProjectFile(abs, content, exists, exec);
            written.push({ rel, sha: sha256(content) });
        }
        catch {
            failed = true;
            console.log(`[harness] init - could not write ${rel}`);
        }
    };
    const opts = readOptimizations(cwd);
    const agentsSrc = opts["slim-agents"] === false
        ? readText(path.join(root, "AGENTS.md"))
        : (readText(path.join(root, "templates", "AGENTS.project.md")) ??
            readText(path.join(root, "AGENTS.md")));
    const memSrc = readText(path.join(root, "templates", "MEMORY.project.md"));
    const dests = new Map();
    if (agentsSrc !== null)
        dests.set("AGENTS.md", agentsSrc);
    if (memSrc !== null)
        dests.set("MEMORY.md", memSrc);
    for (const n of names) {
        const j = byName.get(n).json;
        if (j.memoryPath && memSrc !== null) {
            memoryPaths.add(j.memoryPath);
            dests.set(j.memoryPath, memSrc);
        }
        if (j.agentsPath && agentsSrc !== null)
            dests.set(j.agentsPath, agentsSrc);
    }
    for (const [rel, content] of dests)
        put(rel, content);
    const bodies = new Map();
    for (const s of listSkills(root)) {
        const t = readText(s.file);
        if (t !== null)
            bodies.set(s.name, t);
    }
    const hooks = listHooks(root);
    for (const n of names) {
        const sp = byName.get(n).json.skillPath;
        if (!sp) {
            console.log(`[harness] init - ${n}: fill in skillPath in its adapter.json first`);
            continue;
        }
        if (n === "cursor") {
            // Cursor ignores plain .md here: .mdc + description/alwaysApply = agent-requested.
            for (const [name, body] of bodies) {
                const desc = (parseFrontmatter(body)?.desc ?? name).replace(/\s+/g, " ");
                put(`${sp}/${name}.mdc`, `---\ndescription: ${desc}\nalwaysApply: false\n---\n\n${stripFm(body)}\n`);
            }
        }
        else if (n === "kiro-desktop") {
            // flat steering files with inclusion:auto, verified against Kiro steering doc.
            for (const [name, body] of bodies) {
                const desc = (parseFrontmatter(body)?.desc ?? name).replace(/\s+/g, " ");
                put(`${sp}/${name}.md`, `---\ninclusion: auto\nname: ${name}\ndescription: ${desc}\n---\n\n${stripFm(body)}\n`);
            }
        }
        else if (n === "cline") {
            // .clinerules/ holds flat .md rules, no frontmatter = always active.
            for (const [name, body] of bodies) {
                put(`${sp}/${name}.md`, `# ${name}\n\n${stripFm(body)}\n`);
            }
            const lines = hooks.map((h) => `- \`.harness/hooks/${hookFilename(h)}\`: ${hookBlurb(root, h)}`);
            put(`${sp}/00-harness-instincts.md`, `# Harness instincts\n\nThis adapter installs instructions only. Review these project scripts before using them. Guard and plan checks read tool input on stdin.\n\n${lines.join("\n")}\n`);
        }
        else if (sp.endsWith(".md")) {
            const content = [...bodies.entries()]
                .map(([name, body]) => `# ${name}\n\n${body}`)
                .join("\n\n---\n\n") + "\n";
            put(sp, content);
        }
        else {
            for (const [name, body] of bodies)
                put(`${sp}/${name}/SKILL.md`, body);
        }
    }
    if (names.includes("aider")) {
        // verified shape: aider loads files listed under read:.
        if (!fs.existsSync(path.join(cwd, ".aider.conf.yml"))) {
            put(".aider.conf.yml", "# written by harness init\nread: CONVENTIONS.md\n");
        }
        else if (!tracked.has(".aider.conf.yml")) {
            console.log("[harness] init - .aider.conf.yml exists, add read: CONVENTIONS.md manually");
        }
    }
    const copied = [];
    const copyHook = (rel) => {
        const text = readText(path.join(root, rel));
        if (text === null)
            return;
        const base = hookFilename(rel);
        put(`.harness/hooks/${base}`, text, true);
        copied.push(base);
    };
    for (const h of hooks)
        copyHook(h);
    copyHook("security/audit.sh");
    if (names.includes("claude")) {
        const rel = ".claude/settings.json";
        if (!fs.existsSync(path.join(cwd, rel))) {
            const entry = (base, matcher, timeout) => ({
                matcher,
                hooks: [
                    { type: "command", command: `./.harness/hooks/${base}`, timeout },
                ],
            });
            const find = (sfx) => copied.find((c) => c.endsWith(sfx));
            const hj = {};
            const hyd = find("session-start--hydrate.sh");
            const grd = find("pre-tool--guard.sh");
            const chk = find("post-edit--check.sh");
            // seconds per the Claude Code hooks spec; the staged scan is served by
            // `harness security` (there is no pre-commit tool event to wire).
            if (hyd)
                hj.SessionStart = [entry(hyd, "*", 15)];
            if (grd)
                hj.PreToolUse = [entry(grd, "Bash|Edit|Write", 5)];
            if (chk)
                hj.PostToolUse = [entry(chk, "Edit|Write", 5)];
            put(rel, JSON.stringify({ hooks: hj }, null, 2) + "\n");
        }
        else if (!tracked.has(rel)) {
            console.log("[harness] init - .claude/settings.json exists, merge hooks manually (see docs/cli.md)");
        }
    }
    const findHook = (sfx) => copied.find((c) => c.endsWith(sfx));
    if (names.includes("cursor")) {
        // verified: .cursor/hooks.json v1, exit 2 blocks, seconds, project-root cwd.
        const rel = ".cursor/hooks.json";
        if (!fs.existsSync(path.join(cwd, rel))) {
            const entry = (base, timeout) => ({
                command: `.harness/hooks/${base}`,
                timeout,
            });
            const hj = {};
            const hyd = findHook("session-start--hydrate.sh");
            const grd = findHook("pre-tool--guard.sh");
            const chk = findHook("post-edit--check.sh");
            if (hyd)
                hj.sessionStart = [entry(hyd, 15)];
            if (grd)
                hj.preToolUse = [entry(grd, 5)];
            if (chk)
                hj.afterFileEdit = [entry(chk, 5)];
            put(rel, JSON.stringify({ version: 1, hooks: hj }, null, 2) + "\n");
        }
        else if (!tracked.has(rel)) {
            console.log("[harness] init - .cursor/hooks.json exists, merge hooks manually (see docs/cli.md)");
        }
    }
    if (names.includes("kiro-cli") || names.includes("kiro-desktop")) {
        // verified: .kiro/hooks/*.json v1 schema, seconds, project-root cwd.
        const kh = (nm, trigger, base, timeout) => ({
            name: nm,
            trigger,
            action: {
                type: "command",
                command: `./.harness/hooks/${base}`,
            },
            timeout,
        });
        const hyd = findHook("session-start--hydrate.sh");
        const grd = findHook("pre-tool--guard.sh");
        const chk = findHook("post-edit--check.sh");
        if (hyd) {
            put(".kiro/hooks/session-hydrate.json", JSON.stringify({
                version: "v1",
                hooks: [
                    kh("harness hydrate on session start", "SessionStart", hyd, 15),
                    kh("harness hydrate on agent spawn", "Agent Spawn", hyd, 15),
                ],
            }, null, 2) + "\n");
        }
        if (grd) {
            put(".kiro/hooks/pre-tool-guard.json", JSON.stringify({
                version: "v1",
                hooks: [kh("harness pre-tool guard", "Pre Tool Use", grd, 5)],
            }, null, 2) + "\n");
        }
        if (chk) {
            put(".kiro/hooks/post-tool-check.json", JSON.stringify({
                version: "v1",
                hooks: [kh("harness post-edit check", "Post Tool Use", chk, 5)],
            }, null, 2) + "\n");
        }
    }
    if (names.includes("opencode")) {
        // verified: local plugins in .opencode/plugins/*.js, throw-to-block.
        const rel = ".opencode/plugins/harness.js";
        if (!fs.existsSync(path.join(cwd, rel))) {
            put(rel, OPENCODE_PLUGIN);
        }
    }
    if (names.includes("codex")) {
        // verified: <repo>/.codex/hooks.json, exit 2 + stderr blocks, seconds.
        // commands resolve from the git root (codex may start in a subdirectory).
        const rel = ".codex/hooks.json";
        if (!fs.existsSync(path.join(cwd, rel))) {
            const root = '"$(git rev-parse --show-toplevel)"';
            const entry = (matcher, base, timeout) => ({
                matcher,
                hooks: [
                    {
                        type: "command",
                        command: `bash ${root}/.harness/hooks/${base}`,
                        timeout,
                    },
                ],
            });
            const hj = {};
            const hyd = findHook("session-start--hydrate.sh");
            const grd = findHook("pre-tool--guard.sh");
            const chk = findHook("post-edit--check.sh");
            if (hyd)
                hj.SessionStart = [entry("startup|resume", hyd, 15)];
            if (grd)
                hj.PreToolUse = [entry("Bash", grd, 5)];
            if (chk)
                hj.PostToolUse = [entry("Bash", chk, 5)];
            put(rel, JSON.stringify({ hooks: hj }, null, 2) + "\n");
        }
        else if (!tracked.has(rel)) {
            console.log("[harness] init - .codex/hooks.json exists, merge hooks manually (see docs/cli.md); review new hooks with /hooks on first run");
        }
    }
    if (opts["map-index"] !== false) {
        // generated index: always refreshed, even on --migrate.
        const m = buildMap(cwd);
        put(".harness/MAP.md", m.text, false, true);
        console.log(`[harness] init - map: ${m.files} files, ~${fmtTok(m.tokens)} tokens${m.omitted > 0 ? ` (${m.omitted} omitted, capped at ${MAP_MAX_FILES})` : ""}`);
    }
    const files = [
        ...priorFiles,
        ...written.map((w) => ({ path: w.rel, sha: w.sha })),
    ];
    // migrate re-records regenerated files (MAP.md): keep the latest entry per path.
    const seenPaths = new Set();
    const deduped = files
        .reverse()
        .filter((f) => {
        const p = typeof f === "string" ? f : f.path;
        if (seenPaths.has(p))
            return false;
        seenPaths.add(p);
        return true;
    })
        .reverse();
    const priorOpts = (priorState.optimizations ?? {});
    const optimizations = { ...defaultOptimizations() };
    for (const o of OPTIMIZATIONS) {
        if (typeof priorOpts[o.name] === "boolean")
            optimizations[o.name] = priorOpts[o.name];
    }
    const scope = names.length > 0 ? names.join(",") : "core only";
    if (dry) {
        const mark = (a) => a === "write" ? "+" : a === "overwrite" ? "!" : "=";
        console.log(`[harness] init ${scope} - dry run: nothing written`);
        for (const p of planned)
            console.log(`  ${mark(p.action)} ${p.rel}`);
        console.log(`[harness] init - would write .harness/config.json (${deduped.length} files tracked)`);
        return true;
    }
    try {
        writeProjectFile(manFile, JSON.stringify({
            ...priorState,
            version: VERSION,
            harness: failed ? priorHarness : names,
            pendingInit: failed ? names : undefined,
            files: deduped,
            optimizations,
            ts: new Date().toISOString(),
        }, null, 2), prior !== null);
    }
    catch {
        console.log("[harness] init - could not write .harness/config.json");
        return false;
    }
    if (failed) {
        console.log("[harness] init - installation incomplete; resolve the write errors and rerun harness init");
        return false;
    }
    console.log(`[harness] init ${scope} - ${written.length} written, ${skipped.length} skipped (run harness doctor to verify)`);
    return true;
}
function cmdBench(flags) {
    const root = selfRoot();
    if (!root) {
        console.log("[harness] bench - cannot locate install");
        return false;
    }
    const quick = flags.includes("--quick");
    const compare = flags.includes("--compare");
    const runs = quick ? 1 : 3;
    console.log(`[harness] bench - ${runs} run${runs > 1 ? "s" : ""} per hook (tokens are estimates, ~4 chars each)`);
    let ok = true;
    const self = fs.realpathSync(fileURLToPath(import.meta.url));
    let cold = 0;
    cold = timeMs(() => {
        spawnSync(process.execPath, [self, "--version"], { stdio: "ignore" });
    });
    const coldOk = cold < 1500;
    if (!coldOk)
        ok = false;
    console.log(`  cold-start ${Math.round(cold)}ms (want <1500ms) ${coldOk ? "ok" : "FAIL"}`);
    const hooks = listHooks(root);
    if (hooks.length === 0) {
        console.log("  hooks: none found FAIL");
        ok = false;
    }
    const hookMs = {};
    for (const h of hooks) {
        let total = 0;
        let status = 0;
        for (let i = 0; i < runs; i++) {
            const r = runHook(path.join(root, h), 10000);
            total += r.ms;
            if (r.status !== 0)
                status = r.status;
        }
        const mean = total / runs;
        hookMs[h] = Math.round(mean * 10) / 10;
        const good = status === 0;
        if (!good)
            ok = false;
        const mark = !good ? "FAIL" : mean > 2000 ? "slow" : "ok";
        console.log(`  hook ${path.basename(h)} mean ${mean.toFixed(0)}ms exit ${status} ${mark}`);
    }
    const skills = listSkills(root);
    const totalTok = skills.reduce((a, s) => a + s.tokens, 0);
    const skillsOk = skills.length > 0 && totalTok < 50000;
    if (!skillsOk)
        ok = false;
    for (const s of skills)
        console.log(`  skill ${s.name} ~${fmtTok(s.tokens)}`);
    console.log(`  skills ${skills.length} files ~${fmtTok(totalTok)} (want <50k) ${skillsOk ? "ok" : "FAIL"}`);
    let adapters = [];
    let valid = 0;
    const adapterMs = timeMs(() => {
        adapters = listAdapters(root);
        valid = adapters.filter((a) => a.json).length;
    });
    const adOk = adapters.length > 0 && valid === adapters.length;
    if (!adOk)
        ok = false;
    for (const a of adapters) {
        if (!a.json)
            console.log(`  adapter ${a.name}: ${a.error} FAIL`);
    }
    console.log(`  adapters ${valid}/${adapters.length} valid in ${adapterMs.toFixed(0)}ms ${adOk ? "ok" : "FAIL"}`);
    const r1 = (n) => Math.round(n * 10) / 10;
    const ol = ollamaState();
    const ollama = ol === null
        ? null
        : {
            runners: ol.runners.length,
            rssKb: ol.totalKb,
            models: ol.models.map((m) => m.name),
        };
    if (ol === null) {
        console.log("  ollama: no local server detected");
    }
    else {
        console.log(`  ollama ${ol.runners.length} resident ~${fmtMem(ol.totalKb)}${ol.models.length > 0 ? ` (${ol.models.map((m) => m.name).join(", ")})` : ""}`);
    }
    const baseline = {
        version: VERSION,
        ts: new Date().toISOString(),
        platform: process.platform,
        arch: process.arch,
        runtime: process.version,
        coldStartMs: r1(cold),
        hooks: hookMs,
        skillTokens: totalTok,
        adapterMs: r1(adapterMs),
        ollama,
    };
    const bFile = path.join(process.cwd(), ".harness", "bench.json");
    if (compare) {
        const prev = readText(bFile);
        if (prev === null) {
            console.log("  compare: no baseline yet, saving current");
        }
        else {
            try {
                const p = JSON.parse(prev);
                const measurement = (value) => typeof value === "number" && Number.isFinite(value) && value >= 0;
                const hooks = p?.hooks === undefined ? {} : p.hooks;
                if (!measurement(p?.coldStartMs) ||
                    (p.skillTokens !== undefined && !measurement(p.skillTokens)) ||
                    !hooks || typeof hooks !== "object" || Array.isArray(hooks) ||
                    !Object.values(hooks).every(measurement)) {
                    throw new Error("invalid benchmark measurements");
                }
                const d = (c, o) => {
                    const diff = r1(c - o);
                    return `${c} (was ${o}, ${diff > 0 ? "+" : ""}${diff})`;
                };
                console.log(`  compare cold-start ${d(baseline.coldStartMs, p.coldStartMs)}ms`);
                for (const h of Object.keys(hookMs)) {
                    if (p.hooks?.[h] !== undefined) {
                        console.log(`  compare hook ${path.basename(h)} ${d(hookMs[h], p.hooks[h])}ms`);
                    }
                }
                if (p.skillTokens !== undefined) {
                    console.log(`  compare skills ~${fmtTok(totalTok)} (was ~${fmtTok(p.skillTokens)})`);
                }
            }
            catch {
                console.log("  compare: baseline corrupt, overwriting");
            }
        }
    }
    try {
        writeProjectFile(bFile, JSON.stringify(baseline, null, 2), fs.existsSync(bFile));
        console.log("[harness] baseline saved to .harness/bench.json");
    }
    catch {
        console.log("[harness] FAIL - could not write .harness/bench.json");
        return false;
    }
    return ok;
}
const SECRET_PATTERNS = [
    /-----BEGIN [A-Z ]*PRIVATE KEY-----/,
    /AKIA[0-9A-Z]{16}/,
    /ghp_[A-Za-z0-9]{20,}/,
    /github_pat_[A-Za-z0-9_]+/,
    /xox[bap]-[A-Za-z0-9-]+/,
];
function scanStaged() {
    const hits = [];
    let out = "";
    try {
        const r = spawnSync("git", ["diff", "--cached", "--no-color"], {
            encoding: "utf8",
            stdio: ["ignore", "pipe", "ignore"],
        });
        out = typeof r.stdout === "string" ? r.stdout : "";
    }
    catch {
        return hits;
    }
    let file = "";
    let line = 0;
    let inHunk = false;
    for (const l of out.split("\n")) {
        const m = /^\+\+\+ b\/(.+)/.exec(l);
        if (m) {
            file = m[1];
            line = 0;
            inHunk = false;
            continue;
        }
        // hunk headers carry the real new-file line number; context lines
        // advance it too, or reported positions drift into wrong code.
        const hm = /^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(l);
        if (hm) {
            line = Number(hm[1]);
            inHunk = true;
            continue;
        }
        if (!inHunk)
            continue;
        if (l.startsWith("+") && !l.startsWith("+++")) {
            if (SECRET_PATTERNS.some((p) => p.test(l)))
                hits.push({ file, line });
            line += 1;
        }
        else if (l.startsWith(" ")) {
            line += 1;
        }
    }
    return hits;
}
function fmtAge(ts) {
    const ago = Date.now() - Date.parse(ts);
    if (!isFinite(ago) || ago < 0)
        return "unknown age";
    const min = Math.floor(ago / 60000);
    if (min < 1)
        return "just now";
    if (min < 60)
        return `${min}m ago`;
    const h = Math.floor(min / 60);
    if (h < 48)
        return `${h}h ago`;
    return `${Math.floor(h / 24)}d ago`;
}
// project snapshot: init state, memory, findings, baseline, install.
// reads only; never fails, missing pieces are reported as missing.
function guiProjectStats() {
    // Read-only, cheap snapshot for the gui overview page. Never throws.
    const cwd = process.cwd();
    const out = {};
    try {
        const hDir = path.join(cwd, ".harness");
        out.initialized = fs.existsSync(path.join(hDir, "config.json"))
            ? "yes"
            : fs.existsSync(hDir)
                ? "partial"
                : "no";
    }
    catch {
        out.initialized = "no";
    }
    try {
        const mem = readText(path.join(cwd, "MEMORY.md"));
        out.memTokens = mem === null ? null : Math.round(estTokens(mem));
    }
    catch {
        out.memTokens = null;
    }
    try {
        out.skills = fs
            .readdirSync(path.join(cwd, "skills"), { withFileTypes: true })
            .filter((e) => e.isDirectory() &&
            fs.existsSync(path.join(cwd, "skills", e.name, "SKILL.md"))).length;
    }
    catch {
        out.skills = 0;
    }
    try {
        out.findings = fs
            .readdirSync(path.join(cwd, "research", "findings"))
            .filter((f) => f.endsWith(".md")).length;
    }
    catch {
        out.findings = 0;
    }
    try {
        const b = JSON.parse(readText(path.join(cwd, ".harness", "bench.json")) ?? "");
        out.lastBench = typeof b.ts === "string" ? fmtAge(b.ts) : null;
    }
    catch {
        out.lastBench = null;
    }
    try {
        const opts = readOptimizations(cwd);
        out.optimizationsOn = OPTIMIZATIONS.filter((o) => opts[o.name]).length;
        out.optimizationsTotal = OPTIMIZATIONS.length;
    }
    catch {
        out.optimizationsOn = 0;
        out.optimizationsTotal = OPTIMIZATIONS.length;
    }
    try {
        const ol = ollamaState();
        out.localModels =
            ol === null
                ? null
                : { runners: ol.runners.length, mem: fmtMem(ol.totalKb) };
    }
    catch {
        out.localModels = null;
    }
    return out;
}
let mainShaCache = null;
const MAIN_SHA_TTL_MS = 60000;
async function cachedMainSha() {
    const now = Date.now();
    if (mainShaCache && now - mainShaCache.at < MAIN_SHA_TTL_MS) {
        return mainShaCache.sha;
    }
    const sha = await resolveMainSha();
    mainShaCache = { at: now, sha };
    return sha;
}
function gitOut(args) {
    try {
        const r = spawnSync("git", args, {
            cwd: process.cwd(),
            encoding: "utf8",
            timeout: 5000,
        });
        if (r.status !== 0 || typeof r.stdout !== "string")
            return null;
        const s = r.stdout.trim();
        return s ? s.slice(0, 500) : null;
    }
    catch {
        return null;
    }
}
async function guiUpdateInfo() {
    // Read-only version/build snapshot for the gui Update panel. Never throws.
    const out = {
        version: VERSION,
        node: process.version,
    };
    try {
        out.commit = gitOut(["rev-parse", "HEAD"]);
        out.short = gitOut(["rev-parse", "--short", "HEAD"]);
        out.branch = gitOut(["branch", "--show-current"]);
        out.committed = gitOut(["log", "-1", "--format=%ci"]);
        out.subject = gitOut(["log", "-1", "--format=%s"]);
        const dirty = gitOut(["status", "--porcelain"]);
        out.dirty = dirty === null ? null : dirty.length > 0;
        try {
            out.built = fs.statSync(process.argv[1] ?? "").mtime.toISOString();
        }
        catch {
            out.built = null;
        }
        // Live freshness: compare local checkout against main (git) when possible.
        // resolveMainSha is cached 60s: the pill + modal hit this endpoint
        // back-to-back, and must not stack 10s stalls when github is down.
        try {
            if (typeof out.commit === "string" && out.commit.length === 40) {
                const main = await cachedMainSha();
                if (main) {
                    out.latest = main.slice(0, 7);
                    out.behind =
                        typeof out.short === "string"
                            ? out.short !== main.slice(0, 7)
                            : null;
                }
                else {
                    out.latest = null;
                    out.behind = null;
                }
            }
            else {
                out.latest = null;
                out.behind = null;
            }
        }
        catch {
            out.latest = null;
            out.behind = null;
        }
        // System + license facts for the gui About page. Read-only, never throws.
        try {
            out.sys = {
                platform: os.platform(),
                arch: os.arch(),
                release: os.release(),
                totalGb: Math.round((os.totalmem() / 1024 ** 3) * 10) / 10,
                cpus: os.cpus().length,
            };
        }
        catch {
            out.sys = null;
        }
        try {
            const root = selfRoot();
            const licPath = root ? path.join(root, "LICENSE") : "";
            const text = licPath && fs.existsSync(licPath)
                ? fs.readFileSync(licPath, "utf8").slice(0, 4000)
                : "";
            let spdx = "";
            try {
                spdx = root
                    ? (JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8")).license ?? "")
                    : "";
            }
            catch {
                spdx = "";
            }
            out.license = { spdx, text };
        }
        catch {
            out.license = { spdx: "", text: "" };
        }
    }
    catch {
        // keep version + node
    }
    return out;
}
function cmdStatus() {
    const cwd = process.cwd();
    const hDir = path.join(cwd, ".harness");
    console.log("[harness] status");
    console.log("Project");
    const initState = fs.existsSync(path.join(hDir, "config.json"))
        ? "yes"
        : fs.existsSync(hDir)
            ? "partial (.harness/ without config.json)"
            : "no";
    console.log(`  initialized: ${initState}${initState === "no" ? " (run harness init)" : ""}`);
    const mem = readText(path.join(cwd, "MEMORY.md"));
    console.log(mem === null
        ? "  MEMORY.md: missing"
        : `  MEMORY.md: ~${fmtTok(estTokens(mem))} tokens`);
    let findings = 0;
    try {
        findings = fs
            .readdirSync(path.join(cwd, "research", "findings"))
            .filter((f) => f.endsWith(".md")).length;
    }
    catch {
        // no findings dir
    }
    console.log(`  research findings: ${findings}`);
    const bText = readText(path.join(hDir, "bench.json"));
    if (bText === null) {
        console.log("  last benchmark: none yet (run harness bench)");
    }
    else {
        try {
            const b = JSON.parse(bText);
            const cold = typeof b.coldStartMs === "number"
                ? `, cold-start ${b.coldStartMs}ms`
                : "";
            console.log(`  last benchmark: ${fmtAge(b.ts)}${cold}`);
        }
        catch {
            console.log("  last benchmark: baseline corrupt (run harness bench)");
        }
    }
    const opts = readOptimizations(cwd);
    const on = OPTIMIZATIONS.filter((o) => opts[o.name]).length;
    console.log(`  optimizations: ${on}/${OPTIMIZATIONS.length} on`);
    const ol = ollamaState();
    if (ol === null) {
        console.log("  local models: ollama not detected");
    }
    else {
        const names = ol.models.map((m) => m.name).join(", ");
        console.log(`  local models: ${ol.runners.length} resident ~${fmtMem(ol.totalKb)}${names ? ` (${names})` : ""}`);
    }
    const root = selfRoot();
    if (root === null) {
        console.log("[harness] status - cannot locate install");
        return true;
    }
    console.log("Install");
    console.log(`  version: ${VERSION}`);
    const skills = listSkills(root);
    console.log(`  skills: ${skills.length} (~${fmtTok(skills.reduce((t, s) => t + s.tokens, 0))} tokens)`);
    const hooks = listHooks(root);
    console.log(`  hooks: ${hooks.length} (${hooks.filter((h) => isExec(path.join(root, h))).length} executable)`);
    const adapters = listAdapters(root);
    console.log(`  adapters: ${adapters.filter((a) => a.json).length}/${adapters.length} valid`);
    return true;
}
function cmdDoctor(flags) {
    const root = selfRoot();
    if (!root) {
        const reason = "[harness] doctor - cannot locate install";
        if (flags.includes("--json")) {
            console.log(JSON.stringify({ ok: false, failures: [reason], warnings: [], version: VERSION }));
        }
        else {
            console.error(reason);
        }
        return false;
    }
    const fix = flags.includes("--fix");
    const strict = flags.includes("--strict");
    const json = flags.includes("--json");
    let ok = true;
    const jFails = [];
    const jWarns = [];
    const fail = (s) => {
        ok = false;
        if (json) {
            jFails.push(s);
            return;
        }
        console.log(s);
    };
    const warn = (s) => {
        if (json) {
            jWarns.push(s);
            if (strict)
                ok = false;
            return;
        }
        console.log(s);
        if (strict)
            ok = false;
    };
    // machine-readable mode: info lines would corrupt the JSON, so only
    // the final object reaches stdout (fail/warn already captured above).
    const realLog = console.log.bind(console);
    if (json)
        console.log = () => { };
    const skills = listSkills(root);
    const badFm = skills.filter((s) => !s.fmOk).map((s) => s.name);
    if (skills.length === 0)
        fail("[harness] FAIL - skills: none found");
    else if (badFm.length > 0) {
        fail(`[harness] FAIL - skills frontmatter missing name/description: ${badFm.join(", ")}`);
    }
    else {
        console.log(`[harness] ok - skills: ${skills.length} checked, frontmatter ok`);
    }
    const hooks = listHooks(root);
    const isRegularFile = (file) => {
        try {
            return fs.statSync(file).isFile();
        }
        catch {
            return false;
        }
    };
    const readRegularText = (file) => isRegularFile(file) ? readUtf8Text(file) : null;
    const manFile = path.join(process.cwd(), ".harness", "config.json");
    const manText = readRegularText(manFile);
    const perfOff = readDisabledByPerf(manText);
    const noexec = hooks.filter((h) => !isExec(path.join(root, h)));
    const skippedPerf = noexec.filter((h) => perfOff.has(h));
    const repairable = noexec.filter((h) => !perfOff.has(h));
    if (skippedPerf.length > 0) {
        console.log(`[harness] info - left disabled by optimize: ${skippedPerf.join(", ")}`);
    }
    if (repairable.length > 0) {
        if (fix) {
            let repaired = 0;
            for (const h of repairable) {
                try {
                    fs.chmodSync(path.join(root, h), 0o755);
                    if (isExec(path.join(root, h)))
                        repaired += 1;
                }
                catch {
                    // keep going
                }
            }
            const still = hooks.filter((h) => !isExec(path.join(root, h)) && !perfOff.has(h));
            if (still.length === 0) {
                console.log(`[harness] ok - hooks: repaired exec on ${repaired}, ${hooks.length - skippedPerf.length} executable`);
            }
            else {
                fail(`[harness] FAIL - hooks not executable: ${still.join(", ")}`);
            }
        }
        else {
            fail(`[harness] FAIL - hooks not executable (run --fix): ${repairable.join(", ")}`);
        }
    }
    else if (hooks.length === 0) {
        fail("[harness] FAIL - hooks: none found");
    }
    else {
        console.log(`[harness] ok - hooks: ${hooks.length - skippedPerf.length} executable${skippedPerf.length > 0 ? ` (${skippedPerf.length} disabled by optimize)` : ""}`);
    }
    const adapters = listAdapters(root);
    const bad = adapters.filter((a) => !a.json);
    if (adapters.length === 0)
        fail("[harness] FAIL - adapters: none found");
    else if (bad.length > 0) {
        fail(`[harness] FAIL - adapters invalid: ${bad.map((a) => `${a.name} (${a.error})`).join(", ")}`);
    }
    else {
        console.log(`[harness] ok - adapters: ${adapters.length}/${adapters.length} valid`);
    }
    const tplBad = [];
    for (const a of adapters) {
        if (!a.json || !a.json.transpile || !/^[a-z0-9-]+$/.test(a.name))
            continue;
        const f = path.join(root, "adapters", a.name, "transpile.sh");
        if (!fs.existsSync(f)) {
            tplBad.push(`${a.name} (missing transpile.sh)`);
            continue;
        }
        if (!isExec(f)) {
            if (fix) {
                try {
                    fs.chmodSync(f, 0o755);
                }
                catch {
                    // keep going
                }
            }
            if (!isExec(f))
                tplBad.push(`${a.name} (transpile.sh not executable)`);
        }
    }
    if (tplBad.length > 0) {
        fail(`[harness] FAIL - adapter transpilers: ${tplBad.join(", ")}`);
    }
    else if (adapters.some((a) => a.json && a.json.transpile)) {
        console.log("[harness] ok - adapter transpilers executable");
    }
    try {
        if (manText === null) {
            if (fs.lstatSync(manFile, { throwIfNoEntry: false })) {
                fail("[harness] FAIL - project: .harness/config.json unreadable");
            }
            else {
                console.log("[harness] info - project not initialized here (run harness init)");
            }
        }
        else {
            const manifest = JSON.parse(manText);
            if (Array.isArray(manifest.pendingInit)) {
                fail("[harness] FAIL - project installation incomplete; rerun harness init");
            }
            const { files = [] } = manifest;
            if (!Array.isArray(files))
                throw new Error("invalid project file list");
            const unavailable = [];
            const modified = [];
            for (const f of files) {
                const rel = typeof f === "string" ? f : f.path;
                const abs = path.join(process.cwd(), rel);
                if (!isRegularFile(abs)) {
                    unavailable.push(rel);
                    continue;
                }
                if (typeof f === "string")
                    continue;
                const text = readUtf8Text(abs);
                if (text === null)
                    unavailable.push(rel);
                else if (sha256(text) !== f.sha)
                    modified.push(rel);
            }
            if (unavailable.length > 0) {
                fail(`[harness] FAIL - project init files missing or unreadable: ${unavailable.join(", ")}`);
            }
            if (modified.length > 0) {
                fail(`[harness] FAIL - project files modified: ${modified.join(", ")} (delete + migrate to restore, or keep your edit)`);
            }
            if (unavailable.length === 0 && modified.length === 0) {
                console.log(`[harness] ok - project: ${files.length}/${files.length} init files present, hashes match`);
            }
            const added = skillPins(manifest);
            const addedBad = [];
            for (const a of added) {
                const reason = verifyAddedSkill(process.cwd(), a);
                if (reason)
                    addedBad.push(reason);
            }
            if (addedBad.length > 0) {
                fail(`[harness] FAIL - added skills: ${addedBad.join(", ")}`);
            }
            else if (added.length > 0) {
                console.log(`[harness] ok - added skills: ${added.length} verified`);
            }
        }
    }
    catch {
        fail("[harness] FAIL - project: .harness/config.json corrupt");
    }
    const mem = readRegularText(path.join(process.cwd(), "MEMORY.md"));
    const ag = readRegularText(path.join(process.cwd(), "AGENTS.md"));
    if (mem !== null || ag !== null) {
        const t = estTokens((mem ?? "") + (ag ?? ""));
        console.log(`[harness] info - project context ~${fmtTok(t)} tokens (AGENTS.md + MEMORY.md)`);
    }
    if (mem !== null) {
        const t = estTokens(mem);
        if (t > 4000)
            warn(`[harness] warn - MEMORY.md ~${fmtTok(t)} tokens (run harness optimize)`);
        else
            console.log(`[harness] ok - memory: MEMORY.md ~${fmtTok(t)} tokens`);
    }
    const ol = ollamaState();
    if (ol !== null) {
        const names = ol.models.map((m) => m.name).join(", ");
        console.log(`[harness] info - local models: ${ol.runners.length} resident ~${fmtMem(ol.totalKb)}${names ? ` (${names})` : ""}`);
        if (ol.runners.length > 1) {
            warn(`[harness] warn - ${ol.runners.length} local models resident (switching residue?) - harness optimize unloads them`);
        }
    }
    const inRepo = (() => {
        try {
            return (spawnSync("git", ["rev-parse", "--is-inside-work-tree"], {
                stdio: ["ignore", "pipe", "ignore"],
            }).status === 0);
        }
        catch {
            return false;
        }
    })();
    if (!inRepo) {
        console.log("[harness] info - security: not a git repo, staged scan skipped");
    }
    else {
        const hits = scanStaged();
        if (hits.length > 0) {
            fail(`[harness] FAIL - security: possible secrets in staged (${hits.length}): ${hits
                .slice(0, 5)
                .map((h) => `${h.file}:${h.line}`)
                .join(", ")} - unstage and remove them`);
        }
        else {
            console.log("[harness] ok - security: no secrets in staged");
        }
    }
    console.log = realLog;
    if (json) {
        console.log(JSON.stringify({ ok, failures: jFails, warnings: jWarns, version: VERSION }, null, 2));
    }
    return ok;
}
function readUtf8Text(file) {
    try {
        const bytes = fs.readFileSync(file);
        return isUtf8(bytes) ? bytes.toString("utf8") : null;
    }
    catch {
        return null;
    }
}
function planPrune(text, budget) {
    const before = estTokens(text);
    if (before <= budget)
        return { kept: text, rest: [] };
    const lines = text.split("\n");
    const kept = [];
    const maxCharacters = budget * CHARS_PER_TOKEN;
    let characters = 0;
    for (const line of lines) {
        characters += characterCount(line) + (kept.length ? 1 : 0);
        if (kept.length >= 10 && characters > maxCharacters)
            break;
        kept.push(line);
    }
    const rest = lines.slice(kept.length);
    if (rest.length === 0 || (rest.length === 1 && rest[0] === "")) {
        return { kept: text, rest: [] };
    }
    // Splitting on LF leaves a boundary CR and possibly a final empty field.
    if (rest.at(-1) === "")
        rest.pop();
    return { kept: kept.join("\n").replace(/\r$/, ""), rest };
}
function archiveEntry(rest) {
    const stamp = new Date().toISOString().slice(0, 10);
    return rest.length ? `\n## pruned ${stamp}\n\n${rest.join("\n")}\n` : "";
}
export function pruneFile(abs, budget) {
    const text = readUtf8Text(abs);
    if (text === null)
        return null;
    const { kept, rest } = planPrune(text, budget);
    if (rest.length) {
        const archive = abs.slice(0, -path.extname(abs).length) + ".archive.md";
        try {
            fs.appendFileSync(archive, archiveEntry(rest));
            fs.writeFileSync(abs, kept);
        }
        catch {
            return null;
        }
    }
    return { before: estTokens(text), after: estTokens(kept), moved: rest.length };
}
function previewPrune(mem) {
    const opts = readOptimizations(process.cwd());
    const text = readUtf8Text(mem);
    const archive = mem.slice(0, -path.extname(mem).length) + ".archive.md";
    const prior = fs.existsSync(archive) ? readUtf8Text(archive) : "";
    if (text === null || prior === null) {
        console.log("[harness] cannot preview unreadable memory or archive");
        return false;
    }
    const { kept, rest } = opts["prune-memory"] === false ? { kept: text, rest: [] } : planPrune(text, 2000);
    const projected = prior + archiveEntry(rest);
    const lines = projected.split("\n").length - Number(projected.endsWith("\n") || !projected);
    const dropped = opts["archive-rotate"] === false ? 0 : Math.max(0, lines - 500);
    console.log(`[harness] preview - ~${estTokens(text)} -> ~${estTokens(kept)} tokens, ${rest.length} line${rest.length === 1 ? "" : "s"} to archive, ${dropped} archive lines to drop`);
    return true;
}
// memory prune = prune MEMORY.md + rotate its archive, nothing else.
// optimize layers hook timing, exec repair, ollama unload and the skill
// report on top (both previously ran from `memory prune`).
function cmdMemoryPrune() {
    return withMemoryLock("prune", pruneProjectMemory);
}
function pruneProjectMemory(preview = false) {
    const cwd = process.cwd();
    const opts = readOptimizations(cwd);
    const mem = ["MEMORY.md", path.join(".kiro", "MEMORY.md")]
        .map((f) => path.join(cwd, f))
        .find((f) => fs.existsSync(f));
    if (!mem) {
        console.log("[harness] optimize - no MEMORY.md here (run harness init)");
        return true;
    }
    if (preview)
        return previewPrune(mem);
    if (opts["prune-memory"] === false) {
        const text = readUtf8Text(mem);
        if (text === null) {
            console.log("[harness] FAIL - cannot read MEMORY.md as UTF-8");
            return false;
        }
        console.log(`[harness] info - prune-memory off, MEMORY.md ~${fmtTok(estTokens(text))} (enable: harness optimizations enable prune-memory)`);
    }
    else {
        const r = pruneFile(mem, 2000);
        if (!r) {
            console.log("[harness] FAIL - optimize: could not prune MEMORY.md");
            return false;
        }
        if (r.moved === 0) {
            console.log(r.before <= 2000
                ? `[harness] ok - memory ~${fmtTok(r.before)} - under 2k budget, nothing to do`
                : `[harness] ok - memory ~${fmtTok(r.before)} - over budget but kept (first ten lines protected, archive manually)`);
        }
        else {
            console.log(`[harness] ok - memory ~${fmtTok(r.before)} -> ~${fmtTok(r.after)}, ${r.moved} lines archived`);
            refreshManifestSha(cwd, path.relative(cwd, mem));
        }
    }
    if (opts["archive-rotate"] !== false) {
        const base = mem.slice(0, -path.extname(mem).length);
        const archive = `${base}.archive.md`;
        const text = readUtf8Text(archive);
        if (text !== null) {
            const lines = text.split("\n");
            const lineCount = lines.at(-1) === "" ? lines.length - 1 : lines.length;
            if (lineCount > 500) {
                const trimmed = lines.slice(lineCount - 500);
                try {
                    fs.writeFileSync(archive, trimmed.join("\n"));
                    console.log(`[harness] ok - archive rotated: ${lineCount} -> 500 lines (oldest dropped)`);
                }
                catch {
                    console.log("[harness] warn - could not rotate archive");
                }
            }
        }
    }
    return true;
}
function cmdOptimize() {
    const root = selfRoot();
    if (!root) {
        console.log("[harness] optimize - cannot locate install");
        return false;
    }
    const cwd = process.cwd();
    if (!cmdMemoryPrune())
        return false;
    const opts = readOptimizations(cwd);
    const hooks = listHooks(root);
    let repaired = 0;
    for (const h of hooks) {
        const abs = path.join(root, h);
        if (!isExec(abs)) {
            try {
                fs.chmodSync(abs, 0o755);
                if (isExec(abs))
                    repaired += 1;
            }
            catch {
                // keep going
            }
        }
    }
    if (repaired > 0)
        console.log(`[harness] ok - repaired exec on ${repaired} hooks`);
    if (opts["fast-hooks"] !== false) {
        const times = {};
        for (const h of hooks) {
            let total = 0;
            for (let i = 0; i < 3; i++)
                total += runHook(path.join(root, h), 10000).ms;
            times[h] = Math.round((total / 3) * 10) / 10;
        }
        const slow = slowHooks(times, 2000);
        if (slow.length > 0) {
            const manFile = path.join(cwd, ".harness", "config.json");
            let man = {
                version: VERSION,
                harness: [],
                files: [],
            };
            const manText = readText(manFile);
            if (manText !== null) {
                try {
                    man = JSON.parse(manText);
                }
                catch {
                    // keep shell below
                }
            }
            const disabled = new Set(Array.isArray(man.disabledByPerf)
                ? man.disabledByPerf.filter((x) => typeof x === "string")
                : []);
            let dropped = 0;
            for (const h of slow) {
                try {
                    fs.chmodSync(path.join(root, h), 0o644);
                    disabled.add(h);
                    dropped += 1;
                }
                catch {
                    // keep going
                }
            }
            man.disabledByPerf = [...disabled];
            try {
                fs.mkdirSync(path.dirname(manFile), { recursive: true });
                fs.writeFileSync(manFile, JSON.stringify(man, null, 2));
            }
            catch {
                console.log("[harness] warn - could not record disabled hooks");
            }
            console.log(`[harness] ok - fast-hooks: disabled ${dropped} slow hook(s) over 2s mean: ${slow.join(", ")} (re-enable: harness instinct enable <name>)`);
        }
    }
    const skills = listSkills(root);
    const total = skills.reduce((a, s) => a + s.tokens, 0);
    const top = [...skills].sort((a, b) => b.tokens - a.tokens)[0];
    console.log(`[harness] ok - skills ${skills.length} files ~${fmtTok(total)} total${top ? `, largest ${top.name} ~${fmtTok(top.tokens)}` : ""}`);
    reportUnload(unloadOllamaRunners());
    return true;
}
export function slugify(s) {
    return (s
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+/, "")
        .replace(/-+$/, "")
        .slice(0, 40) || "note");
}
// the tool's own writes must keep the manifest hash fresh, or doctor
// reports the file as modified after every sync/prune
function refreshManifestSha(cwd, rel) {
    const file = path.join(cwd, ".harness", "config.json");
    if (!fs.existsSync(file))
        return true;
    try {
        const manifest = JSON.parse(fs.readFileSync(file, "utf8"));
        if (!Array.isArray(manifest?.files))
            return false;
        const sha = sha256(fs.readFileSync(path.join(cwd, rel), "utf8"));
        const index = manifest.files.findIndex((entry) => entry === rel || (typeof entry === "object" && entry?.path === rel));
        if (index === -1)
            manifest.files.push({ path: rel, sha });
        else
            manifest.files[index] = { path: rel, sha };
        writeProjectFile(file, JSON.stringify(manifest, null, 2), true);
        return true;
    }
    catch {
        return false;
    }
}
function cmdMemorySync(note) {
    const memFile = path.join(process.cwd(), "MEMORY.md");
    if (readUtf8Text(memFile) === null) {
        console.log(fs.existsSync(memFile)
            ? "[harness] FAIL - cannot read MEMORY.md as UTF-8"
            : "[harness] memory - no MEMORY.md here (run harness init)");
        return false;
    }
    return withMemoryLock("sync", () => appendMemoryNote(memFile, note));
}
function withMemoryLock(command, action) {
    const lock = path.join(process.cwd(), ".harness", "config.json.skill-add.lock");
    if (!fs.existsSync(path.dirname(lock)))
        return action();
    try {
        writeProjectFile(lock, "", false);
    }
    catch {
        console.log(`[harness] memory ${command} - could not reserve the manifest for writing`);
        return false;
    }
    try {
        return action();
    }
    finally {
        fs.rmSync(lock, { force: true });
    }
}
function appendMemoryNote(memFile, note) {
    const stamp = new Date().toISOString().slice(0, 10);
    try {
        fs.appendFileSync(memFile, `\n- (${stamp}) ${note}\n`);
    }
    catch {
        console.log("[harness] FAIL - memory: could not write MEMORY.md");
        return false;
    }
    refreshManifestSha(process.cwd(), "MEMORY.md");
    const opts = readOptimizations(process.cwd());
    if (opts["prune-memory"] === false) {
        const t = estTokens(readUtf8Text(memFile) ?? "");
        console.log(`[harness] ok - memory synced (~${fmtTok(t)}, pruning off)`);
        return true;
    }
    const r = pruneFile(memFile, 2000);
    if (!r) {
        console.log("[harness] FAIL - memory: could not prune MEMORY.md");
        return false;
    }
    refreshManifestSha(process.cwd(), "MEMORY.md");
    console.log(`[harness] ok - memory synced (~${fmtTok(r.after)}${r.moved > 0 ? `, ${r.moved} lines archived` : ""})`);
    return true;
}
function fetchTarball(url, maxBytes) {
    return new Promise((resolve) => {
        try {
            const req = https.get(url, { headers: { "User-Agent": "agent-harness" } }, (res) => {
                if (res.statusCode !== 200 ||
                    !res.headers["content-type"]?.includes("gzip")) {
                    res.resume();
                    resolve(null);
                    return;
                }
                const chunks = [];
                let size = 0;
                res.on("data", (c) => {
                    size += c.length;
                    if (size > maxBytes) {
                        req.destroy();
                        resolve(null);
                        return;
                    }
                    chunks.push(c);
                });
                res.on("end", () => resolve(Buffer.concat(chunks)));
            });
            req.setTimeout(15000, () => {
                req.destroy();
                resolve(null);
            });
            req.on("error", () => resolve(null));
        }
        catch {
            resolve(null);
        }
    });
}
function tarList(archive) {
    const r = spawnSync("tar", ["-tzf", archive], { encoding: "utf8" });
    if (r.status !== 0)
        return [];
    return r.stdout.split("\n").filter(Boolean);
}
function tarRead(archive, entry) {
    const r = spawnSync("tar", ["-xzOf", archive, entry], {
        encoding: "utf8",
        maxBuffer: 2 * 1024 * 1024,
    });
    if (r.status !== 0)
        return null;
    return r.stdout;
}
export function sanitizeSkillName(s) {
    return s
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+/, "")
        .replace(/-+$/, "")
        .slice(0, 64);
}
function fetchText(url, maxBytes) {
    return new Promise((resolve) => {
        try {
            const req = https.get(url, { headers: { "User-Agent": "agent-harness" } }, (res) => {
                if (res.statusCode !== 200) {
                    res.resume();
                    resolve(null);
                    return;
                }
                const chunks = [];
                let size = 0;
                res.on("data", (c) => {
                    size += c.length;
                    if (size > maxBytes) {
                        req.destroy();
                        resolve(null);
                        return;
                    }
                    chunks.push(c);
                });
                res.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
            });
            req.setTimeout(15000, () => {
                req.destroy();
                resolve(null);
            });
            req.on("error", () => resolve(null));
        }
        catch {
            resolve(null);
        }
    });
}
// first SKILL.md in a tarball: root SKILL.md preferred, then skills/*/SKILL.md.
function extractSkillBody(buf) {
    const tmp = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "harness-skill-")), "pkg.tgz");
    try {
        fs.mkdirSync(path.dirname(tmp), { recursive: true });
        fs.writeFileSync(tmp, buf);
        const entries = tarList(tmp);
        // shallowest SKILL.md wins: root SKILL.md and any skills/<n>/SKILL.md
        // independent of whether the tarball leads with a directory entry.
        const cands = entries
            .filter((e) => /(^|\/)SKILL\.md$/.test(e))
            .sort((a, b) => a.length - b.length);
        return cands.length > 0 ? tarRead(tmp, cands[0]) : null;
    }
    catch {
        return null;
    }
    finally {
        try {
            fs.rmSync(path.dirname(tmp), { recursive: true, force: true });
        }
        catch {
            // best effort cleanup
        }
    }
}
function finishSkillAdd(body, repoLabel, ref) {
    const cwd = process.cwd();
    const fm = parseFrontmatter(body);
    if (!fm) {
        console.log(`[harness] skill add - ${repoLabel} SKILL.md lacks name/description frontmatter`);
        return false;
    }
    const name = sanitizeSkillName(fm.name);
    if (!name) {
        console.log("[harness] skill add - unusable skill name in frontmatter");
        return false;
    }
    const rel = path.join(".harness", "skills", name, "SKILL.md");
    const target = path.join(cwd, rel);
    const manifest = path.join(cwd, ".harness", "config.json");
    const lock = manifest + ".skill-add.lock";
    let fd;
    try {
        fs.mkdirSync(path.dirname(manifest), { recursive: true });
        fd = fs.openSync(lock, "wx");
    }
    catch {
        console.log("[harness] skill add - could not reserve the manifest for writing");
        return false;
    }
    let published = false;
    try {
        try {
            if (fs.existsSync(target)) {
                console.log(`[harness] skill add - ${rel} exists already`);
                return false;
            }
            let state = { version: VERSION, harness: [], files: [] };
            if (fs.existsSync(manifest)) {
                state = JSON.parse(fs.readFileSync(manifest, "utf8"));
                fs.fchmodSync(fd, fs.statSync(manifest).mode & 0o777);
            }
            const pins = skillPins(state);
            state.addedSkills = [
                ...pins.filter((pin) => pin.name !== name),
                { name, repo: repoLabel, ref, sha256: sha256(body), ts: new Date().toISOString() },
            ];
            fs.writeFileSync(fd, JSON.stringify(state, null, 2));
        }
        catch {
            console.log("[harness] skill add - could not read or prepare .harness/config.json");
            return false;
        }
        finally {
            fs.closeSync(fd);
        }
        writeProjectFile(target, body, false);
        try {
            fs.renameSync(lock, manifest);
            published = true;
        }
        catch (error) {
            fs.unlinkSync(target);
            throw error;
        }
    }
    catch {
        console.log(`[harness] skill add - could not install and register ${rel}`);
        return false;
    }
    finally {
        if (!published)
            fs.rmSync(lock, { force: true });
    }
    console.log(`[harness] ok - skill ${name} from ${ref === "-" ? repoLabel : `${repoLabel}@${ref}`} pinned in manifest`);
    return true;
}
function addFromDir(dir) {
    const abs = path.resolve(dir.replace(/^~(?=\/|$)/, os.homedir()));
    let stat = null;
    try {
        stat = fs.statSync(abs);
    }
    catch {
        stat = null;
    }
    if (!stat || !stat.isDirectory()) {
        console.log(`[harness] skill add - not a directory: ${dir}`);
        return false;
    }
    const cands = [];
    const direct = path.join(abs, "SKILL.md");
    if (fs.existsSync(direct))
        cands.push(direct);
    const skillsDir = path.join(abs, "skills");
    try {
        for (const e of fs.readdirSync(skillsDir).sort()) {
            const f = path.join(skillsDir, e, "SKILL.md");
            if (fs.existsSync(f))
                cands.push(f);
        }
    }
    catch {
        // no skills/ dir is fine
    }
    if (cands.length === 0) {
        console.log(`[harness] skill add - no SKILL.md in ${dir} (want SKILL.md at root or skills/<name>/SKILL.md)`);
        return false;
    }
    const body = readUtf8Text(cands[0]);
    if (body === null) {
        console.log(`[harness] skill add - cannot read ${cands[0]}`);
        return false;
    }
    return finishSkillAdd(body, `local:${abs}`, "-");
}
async function addFromUrl(url) {
    // codeload URLs carry tar.gz as a path segment (.../tar.gz/<ref>).
    const pathPart = url.split(/[?#]/)[0].toLowerCase();
    const segs = new Set(pathPart.split("/"));
    const isMd = pathPart.endsWith(".md");
    const isTarball = !isMd &&
        (segs.has("tar.gz") ||
            segs.has("tgz") ||
            pathPart.endsWith(".tar.gz") ||
            pathPart.endsWith(".tgz"));
    if (!isMd && !isTarball) {
        console.log("[harness] skill add - want a .md file or .tar.gz archive URL (or owner/repo, or --path)");
        return false;
    }
    console.log(`[harness] skill add - fetching ${url}...`);
    if (isMd) {
        const body = await fetchText(url, 256 * 1024);
        if (!body) {
            console.log(`[harness] skill add - could not fetch ${url}`);
            return false;
        }
        return finishSkillAdd(body, url, "-");
    }
    const buf = await fetchTarball(url, 8 * 1024 * 1024);
    if (!buf) {
        console.log(`[harness] skill add - could not fetch ${url}`);
        return false;
    }
    const body = extractSkillBody(buf);
    if (!body) {
        console.log(`[harness] skill add - no SKILL.md in ${url} (want SKILL.md at root or skills/<name>/SKILL.md)`);
        return false;
    }
    return finishSkillAdd(body, url, "-");
}
async function cmdSkillAdd(args) {
    if (args[0] === "--path") {
        if (args.length !== 2 || !args[1].trim()) {
            console.log("[harness] skill add - usage: skill add --path <dir>");
            return false;
        }
        return addFromDir(args[1]);
    }
    if (args.length !== 1 || !args[0].trim()) {
        console.log("[harness] skill add - give one source (owner/repo[@ref], URL, or --path <dir>)");
        return false;
    }
    const spec = args[0].trim();
    if (/^https?:\/\//.test(spec)) {
        return addFromUrl(spec);
    }
    if (spec.startsWith(".") ||
        spec.startsWith("/") ||
        spec.startsWith("~") ||
        fs.existsSync(path.resolve(spec))) {
        return addFromDir(spec);
    }
    const m = /^([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)(?:@([A-Za-z0-9_.\-/]+))?$/.exec(spec);
    if (!m) {
        console.log("[harness] skill add - want owner/repo[@ref], an https URL, or --path <dir>");
        return false;
    }
    const [, repo] = m;
    const givenRef = m[2];
    for (const ref of givenRef ? [givenRef] : ["main", "master"]) {
        const url = `https://codeload.github.com/${repo}/tar.gz/${ref}`;
        console.log(`[harness] skill add - fetching ${repo}@${ref}...`);
        const buf = await fetchTarball(url, 8 * 1024 * 1024);
        if (!buf)
            continue;
        const body = extractSkillBody(buf);
        if (!body) {
            console.log(`[harness] skill add - no SKILL.md in ${repo}@${ref} (want SKILL.md at root or skills/<name>/SKILL.md)`);
            return false;
        }
        return finishSkillAdd(body, repo, ref);
    }
    console.log(`[harness] skill add - could not fetch ${repo} (tried main, master)`);
    return false;
}
function skillPins(manifest) {
    if (!manifest || typeof manifest !== "object" || Array.isArray(manifest)) {
        throw new Error("invalid manifest");
    }
    if (!("addedSkills" in manifest))
        return [];
    const pins = manifest.addedSkills;
    if (!Array.isArray(pins) || !pins.every((pin) => pin && typeof pin.name === "string")) {
        throw new Error("invalid skill pins");
    }
    return pins;
}
function readAddedSkills(cwd) {
    const manText = readText(path.join(cwd, ".harness", "config.json"));
    if (manText === null)
        return { added: [], corrupt: false };
    try {
        return { added: skillPins(JSON.parse(manText)), corrupt: false };
    }
    catch {
        return { added: [], corrupt: true };
    }
}
function removeAddedSkill(name) {
    const root = path.join(process.cwd(), ".harness");
    const manifest = path.join(root, "config.json");
    const dir = path.join(root, "skills", name);
    const lock = manifest + ".skill-add.lock";
    let fd;
    try {
        fd = fs.openSync(lock, "wx");
    }
    catch {
        console.log("[harness] skill remove - could not reserve the manifest for writing");
        return false;
    }
    let published = false;
    try {
        try {
            const text = readUtf8Text(manifest);
            if (text === null)
                throw new Error("unreadable manifest");
            const state = JSON.parse(text);
            const pins = skillPins(state);
            state.addedSkills = pins.filter((pin) => pin.name !== name);
            if (state.addedSkills.length === pins.length) {
                console.log(`[harness] skill remove - no added skill named "${name}"`);
                return false;
            }
            fs.fchmodSync(fd, fs.statSync(manifest).mode & 0o777);
            fs.writeFileSync(fd, JSON.stringify(state, null, 2));
        }
        finally {
            fs.closeSync(fd);
        }
        // Only SKILL.md belongs to the installation. The directory may predate it.
        if (fs.lstatSync(dir, { throwIfNoEntry: false })?.isSymbolicLink()) {
            throw new Error("linked skill directory");
        }
        fs.rmSync(path.join(dir, "SKILL.md"), { force: true });
        fs.renameSync(lock, manifest);
        published = true;
        try {
            fs.rmdirSync(dir);
        }
        catch {
            // Leave nonempty directories alone.
        }
    }
    catch {
        console.log(`[harness] skill remove - could not remove ${name}; check .harness/config.json`);
        return false;
    }
    finally {
        if (!published)
            fs.rmSync(lock, { force: true });
    }
    console.log(`[harness] ok - skill ${name} removed`);
    return true;
}
function installedSkillDigest(file) {
    try {
        return sha256(fs.readFileSync(file));
    }
    catch {
        return null;
    }
}
function verifyAddedSkill(cwd, a) {
    const p = path.join(cwd, ".harness", "skills", String(a.name ?? ""), "SKILL.md");
    const digest = installedSkillDigest(p);
    if (digest === null)
        return `${a.name} (missing)`;
    if (digest !== a.sha256)
        return `${a.name} (modified)`;
    return null;
}
// re-fetch one added skill from its recorded source (same sources skill
// add accepts: local: dir, http(s) .md/tarball, owner/repo[@ref]).
// validates before overwriting, updates the manifest pin on change.
async function cmdSkillUpdate(name) {
    const cwd = process.cwd();
    const { added, corrupt } = readAddedSkills(cwd);
    if (corrupt) {
        console.log("[harness] FAIL - .harness/config.json corrupt");
        return false;
    }
    const entry = added.find((a) => a.name === name);
    if (!entry) {
        console.log(`[harness] skill update - no added skill named "${name}"`);
        return false;
    }
    const repo = String(entry.repo ?? "");
    const recordedRef = String(entry.ref ?? "");
    if (!repo) {
        console.log(`[harness] skill update - ${name} has no recorded source (added before source pinning)`);
        return false;
    }
    let body = null;
    if (repo.startsWith("local:")) {
        const abs = repo.slice("local:".length);
        const cands = [path.join(abs, "SKILL.md")];
        try {
            for (const e of fs.readdirSync(path.join(abs, "skills")).sort()) {
                cands.push(path.join(abs, "skills", e, "SKILL.md"));
            }
        }
        catch {
            // no skills/ dir is fine
        }
        for (const c of cands) {
            const candidate = readUtf8Text(c);
            if (candidate === null)
                continue;
            const fm = parseFrontmatter(candidate);
            if (fm && sanitizeSkillName(fm.name) === name) {
                body = candidate;
                break;
            }
        }
    }
    else if (/^https?:\/\//.test(repo)) {
        const low = repo.split(/[?#]/)[0].toLowerCase();
        if (low.endsWith(".md")) {
            body = await fetchText(repo, 256 * 1024);
        }
        else {
            const buf = await fetchTarball(repo, 8 * 1024 * 1024);
            body = buf ? extractSkillBody(buf) : null;
        }
    }
    else {
        const refs = recordedRef && recordedRef !== "-" ? [recordedRef] : ["main", "master"];
        for (const ref of refs) {
            const buf = await fetchTarball(`https://codeload.github.com/${repo}/tar.gz/${ref}`, 8 * 1024 * 1024);
            if (!buf)
                continue;
            body = extractSkillBody(buf);
            if (body)
                break;
        }
    }
    if (!body) {
        console.log(`[harness] skill update - could not re-fetch ${name} from ${repo}`);
        return false;
    }
    const fm = parseFrontmatter(body);
    if (!fm || sanitizeSkillName(fm.name) !== name) {
        console.log(`[harness] skill update - fetched body fails validation (name must stay ${name})`);
        return false;
    }
    const file = path.join(cwd, ".harness", "skills", name, "SKILL.md");
    const digest = sha256(body);
    if (entry.sha256 === digest && installedSkillDigest(file) === digest) {
        console.log(`[harness] ok - skill ${name} already up to date`);
        return true;
    }
    // Fetch outside the lock, then recheck the registration before either write.
    const manifest = path.join(cwd, ".harness", "config.json");
    const lock = manifest + ".skill-add.lock";
    let fd;
    try {
        fd = fs.openSync(lock, "wx");
    }
    catch {
        console.log("[harness] skill update - could not reserve the manifest for writing");
        return false;
    }
    let published = false;
    try {
        try {
            const text = readUtf8Text(manifest);
            if (text === null)
                throw new Error("unreadable manifest");
            const state = JSON.parse(text);
            const pin = skillPins(state).find((item) => item.name === name);
            if (!pin || pin.repo !== entry.repo || pin.ref !== entry.ref || pin.sha256 !== entry.sha256) {
                throw new Error("registration changed");
            }
            pin.sha256 = digest;
            pin.ts = new Date().toISOString();
            fs.fchmodSync(fd, fs.statSync(manifest).mode & 0o777);
            fs.writeFileSync(fd, JSON.stringify(state, null, 2));
        }
        finally {
            fs.closeSync(fd);
        }
        const currentDigest = installedSkillDigest(file);
        if (currentDigest !== digest) {
            writeProjectFile(file, body, currentDigest !== null);
        }
        fs.renameSync(lock, manifest);
        published = true;
    }
    catch {
        console.log(`[harness] skill update - could not update ${name}; retry skill update`);
        return false;
    }
    finally {
        if (!published)
            fs.rmSync(lock, { force: true });
    }
    console.log(`[harness] ok - skill ${name} updated`);
    return true;
}
const MAP_EXTS = new Set([".ts", ".js", ".py", ".md", ".json", ".sh"]);
const MAP_SKIP_DIRS = new Set([
    "node_modules",
    "dist",
    ".git",
    ".harness",
    "coverage",
]);
// file rows cap: ~15 tokens each, so 200 files ≈ 3k tokens max.
export const MAP_MAX_FILES = 200;
export function mapSymbols(text) {
    const out = [];
    const push = (s) => {
        if (s && out.length < 12 && !out.includes(s))
            out.push(s);
    };
    for (const line of text.split("\n")) {
        let m;
        if ((m = /^\s*export\s+(?:async\s+)?function\s+([A-Za-z0-9_]+)/.exec(line))) {
            push(m[1] + "()");
        }
        else if ((m =
            /^\s*export\s+(?:const|let|var|class|interface|type|enum)\s+([A-Za-z0-9_]+)/.exec(line))) {
            push(m[1]);
        }
        else if (/^\s*export\s+default\b/.test(line)) {
            push("default");
        }
        else if ((m = /^(?:async\s+)?def\s+([A-Za-z0-9_]+)/.exec(line))) {
            push(m[1] + "()");
        }
        else if ((m = /^class\s+([A-Za-z0-9_]+)/.exec(line))) {
            push(m[1]);
        }
        else if ((m = /^# (.+)/.exec(line)) && out.length === 0) {
            push(m[1].slice(0, 60));
        }
    }
    return out;
}
export function buildMap(cwd) {
    const rows = [];
    const walk = (dir) => {
        let entries = [];
        try {
            entries = fs.readdirSync(dir).sort();
        }
        catch {
            return;
        }
        for (const e of entries) {
            if (e.startsWith("."))
                continue;
            const abs = path.join(dir, e);
            let st = null;
            try {
                // lstat, not stat: a symlink cycle would recurse forever, and a
                // symlinked file would index twice. linked content stays out.
                st = fs.lstatSync(abs);
            }
            catch {
                continue;
            }
            if (st.isSymbolicLink())
                continue;
            if (st.isDirectory()) {
                if (MAP_SKIP_DIRS.has(e))
                    continue;
                walk(abs);
            }
            else if (st.isFile() &&
                MAP_EXTS.has(path.extname(e)) &&
                st.size <= 200000) {
                const text = readText(abs);
                if (text !== null)
                    rows.push({ rel: path.relative(cwd, abs), syms: mapSymbols(text) });
            }
        }
    };
    walk(cwd);
    // the index must stay a snack, not a meal: directory layout stays
    // complete, file rows cap at MAP_MAX_FILES with a trailer pointing
    // at grep. without this a monorepo writes a 25k-token MAP.
    const omitted = Math.max(0, rows.length - MAP_MAX_FILES);
    const shown = rows.slice(0, MAP_MAX_FILES);
    const dirs = new Map();
    for (const r of rows) {
        const d = path.dirname(r.rel);
        dirs.set(d, (dirs.get(d) ?? 0) + 1);
    }
    const stamp = new Date().toISOString().slice(0, 10);
    const out = [
        "# Repo map",
        "",
        `Generated by \`harness map\` on ${stamp}. File -> exported symbols, one line each.`,
        "",
        "## Layout",
        ...[...dirs.entries()]
            .sort((a, b) => a[0].localeCompare(b[0]))
            .map(([d, n]) => `- ${d === "." || d === "" ? "." : d}/: ${n} files`),
        "",
        "## Files",
        ...shown.map((r) => `- ${r.rel}${r.syms.length > 0 ? ": " + r.syms.join(", ") : ""}`),
        ...(omitted > 0
            ? [`- ... +${omitted} more files omitted (grep the repo)`]
            : []),
        "",
    ];
    const text = out.join("\n");
    return {
        lines: out.length,
        files: shown.length,
        omitted,
        tokens: estTokens(text),
        text,
    };
}
function cmdMap() {
    const cwd = process.cwd();
    const r = buildMap(cwd);
    const lock = path.join(cwd, ".harness", "config.json.skill-add.lock");
    try {
        writeProjectFile(lock, "", false);
    }
    catch {
        console.log("[harness] map - could not reserve the manifest for writing");
        return false;
    }
    try {
        fs.writeFileSync(path.join(cwd, ".harness", "MAP.md"), r.text);
        if (!refreshManifestSha(cwd, ".harness/MAP.md")) {
            console.log("[harness] FAIL - map written, could not update .harness/config.json");
            return false;
        }
    }
    catch {
        console.log("[harness] FAIL - map: could not write .harness/MAP.md");
        return false;
    }
    finally {
        fs.rmSync(lock, { force: true });
    }
    console.log(`[harness] ok - map: ${r.files} files, ${r.lines} lines, ~${fmtTok(r.tokens)} tokens -> .harness/MAP.md${r.omitted > 0 ? ` (${r.omitted} omitted, capped at ${MAP_MAX_FILES})` : ""}`);
    return true;
}
// ---------- cost estimator ----------
// cost = would this fit where I want to load it? rows use the same
// 4-chars-per-token basis as bench and memory stats; budgets cited are
// the ones the tool itself enforces (2k memory, 50k skills).
export const COST_MAX_ROWS = 12;
const COST_MAX_BYTES = 512 * 1024;
export function costReport(root, target, all) {
    const abs = path.resolve(root, target);
    const files = [];
    let skippedBinary = 0;
    let skippedLarge = 0;
    const addFile = (abs) => {
        try {
            const bytes = fs.readFileSync(abs);
            if (bytes.subarray(0, 8192).includes(0) || !isUtf8(bytes)) {
                skippedBinary += 1;
                return;
            }
            files.push({ rel: path.relative(root, abs), tokens: estTokens(bytes.toString("utf8")) });
        }
        catch {
            skippedBinary += 1;
        }
    };
    const walk = (dir) => {
        let entries = [];
        try {
            entries = fs.readdirSync(dir).sort();
        }
        catch {
            return;
        }
        for (const e of entries) {
            if (e.startsWith("."))
                continue;
            const abs = path.join(dir, e);
            let st = null;
            try {
                // lstat, not stat: symlink cycles would recurse forever, and a
                // symlinked file would be counted twice. linked content stays out.
                st = fs.lstatSync(abs);
            }
            catch {
                continue;
            }
            if (st.isSymbolicLink())
                continue;
            if (st.isDirectory()) {
                if (MAP_SKIP_DIRS.has(e))
                    continue;
                walk(abs);
            }
            else if (!st.isFile()) {
                continue;
            }
            else if (st.size > COST_MAX_BYTES) {
                skippedLarge += 1;
            }
            else {
                addFile(abs);
            }
        }
    };
    let st = null;
    try {
        st = fs.lstatSync(abs);
    }
    catch {
        return { files: [], total: 0, shown: 0, skippedBinary, skippedLarge, targetUnavailable: true };
    }
    if (st.isFile()) {
        // Explicit files may be dot-named; size and binary checks still apply.
        if (st.size > COST_MAX_BYTES)
            skippedLarge += 1;
        else
            addFile(abs);
    }
    else if (st.isDirectory()) {
        walk(abs);
    }
    files.sort((a, b) => b.tokens - a.tokens || Buffer.compare(Buffer.from(a.rel), Buffer.from(b.rel)));
    const total = files.reduce((n, f) => n + f.tokens, 0);
    return {
        files,
        total,
        shown: all ? files.length : Math.min(files.length, COST_MAX_ROWS),
        skippedBinary,
        skippedLarge,
    };
}
function costBudgetLine(total) {
    const ratio = (base) => `${((total / base) * 100).toFixed(total / base < 0.1 ? 1 : 0)}%`;
    const times = (base) => `${(total / base).toFixed(1)}x`;
    return `  ~${fmtTok(total)} total - ${times(2000)} the 2k memory budget - ${ratio(50000)} of the 50k skills budget - ${ratio(200000)} of a 200k context`;
}
function cmdCost(flags) {
    flags = [...flags];
    const groupAt = flags.indexOf("--group");
    let group;
    if (groupAt >= 0) {
        group = flags[groupAt + 1];
        if (!["dir", "ext"].includes(group) || flags.lastIndexOf("--group") !== groupAt) {
            console.log(flags.includes("--json") ? JSON.stringify({ error: "invalid group" }) :
                "[harness] cost - --group needs dir or ext");
            return false;
        }
        flags.splice(groupAt, 2);
    }
    const at = flags.indexOf("--budget");
    let budget;
    if (at >= 0) {
        const value = flags[at + 1] ?? "";
        if (!/^[0-9]{1,12}$/.test(value) || flags.lastIndexOf("--budget") !== at) {
            console.log(flags.includes("--json") ? JSON.stringify({ error: "invalid budget" }) :
                "[harness] cost - --budget needs one nonnegative integer up to 12 digits");
            return false;
        }
        budget = Number(value);
        flags.splice(at, 2);
    }
    const bad = flags.find((f) => f.startsWith("--") && f !== "--all" && f !== "--json");
    if (bad) {
        console.log(flags.includes("--json") ? JSON.stringify({ error: "unknown flag" }) :
            `[harness] cost - unknown flag ${bad} (run harness --help)`);
        return false;
    }
    const paths = flags.filter((arg) => arg !== "--all" && arg !== "--json");
    if (paths.length > 1) {
        console.log(flags.includes("--json") ? JSON.stringify({ error: "too many paths" }) :
            "[harness] cost accepts at most one path (run harness --help)");
        return false;
    }
    const target = paths[0] ?? ".";
    const r = costReport(process.cwd(), target, flags.includes("--all"));
    const within = budget === undefined || r.total <= budget;
    const totals = new Map();
    if (group) {
        for (const file of r.files) {
            const name = group === "dir" ? path.dirname(file.rel) : path.extname(file.rel).toLowerCase() || "(none)";
            const row = totals.get(name) ?? { name, tokens: 0, count: 0 };
            row.tokens += file.tokens;
            row.count++;
            totals.set(name, row);
        }
    }
    const groups = [...totals.values()].sort((a, b) => b.tokens - a.tokens || Buffer.compare(Buffer.from(a.name), Buffer.from(b.name)));
    if (flags.includes("--json")) {
        const report = {
            target,
            ...(group ? { group, groups } : {}),
            ...(budget === undefined ? {} : { budget, withinBudget: within && !r.targetUnavailable }),
            total: r.total,
            files: r.files,
            skippedBinary: r.skippedBinary,
            skippedLarge: r.skippedLarge,
            ...(r.targetUnavailable ? { error: "cannot inspect target" } : {}),
        };
        console.log(JSON.stringify(report));
        return !r.targetUnavailable && within;
    }
    if (r.targetUnavailable) {
        console.log(`[harness] cost - cannot inspect ${target}`);
        return false;
    }
    if (r.files.length === 0) {
        console.log(`[harness] cost - ${target}: nothing text-readable here` +
            (r.skippedBinary + r.skippedLarge > 0
                ? ` (${r.skippedBinary} binary, ${r.skippedLarge} oversize skipped)`
                : ""));
        return true;
    }
    console.log(`[harness] cost - ${target} (${r.files.length} file${r.files.length === 1 ? "" : "s"})`);
    if (group) {
        for (const row of groups)
            console.log(`  ~${fmtTok(row.tokens)}  ${row.name} (${row.count})`);
    }
    else {
        for (const f of r.files.slice(0, r.shown)) {
            console.log(`  ~${fmtTok(f.tokens)}  ${f.rel}`);
        }
        const rest = r.files.length - r.shown;
        if (rest > 0) {
            const restTok = r.files.slice(r.shown).reduce((n, f) => n + f.tokens, 0);
            console.log(`  ... +${rest} more files, ~${fmtTok(restTok)} tokens (--all shows them)`);
        }
    }
    if (r.skippedBinary + r.skippedLarge > 0) {
        console.log(`  ... ${r.skippedBinary} binary, ${r.skippedLarge} oversize file${r.skippedLarge === 1 ? "" : "s"} skipped`);
    }
    console.log(costBudgetLine(r.total));
    if (budget !== undefined) {
        console.log(`  budget ${budget} - ${Math.abs(budget - r.total)} tokens ${within ? "remaining" : "over"}`);
    }
    return within;
}
const OPTIMIZATIONS = [
    {
        name: "slim-agents",
        scope: "ram",
        desc: "use the short AGENTS.md template on init",
    },
    {
        name: "prune-memory",
        scope: "ram",
        desc: "prune MEMORY.md toward a 2k-token target",
    },
    {
        name: "map-index",
        scope: "ram",
        desc: "write .harness/MAP.md file index on init",
    },
    {
        name: "fast-hooks",
        scope: "cpu",
        desc: "disable hooks averaging over 2s, measured in optimize",
    },
    {
        name: "archive-rotate",
        scope: "disk",
        desc: "keep the last 500 archive lines on prune or optimize",
    },
];
function defaultOptimizations() {
    const out = {};
    for (const o of OPTIMIZATIONS)
        out[o.name] = true;
    return out;
}
// manifest toggles merged over defaults (unknown names ignored).
function readOptimizations(cwd) {
    const out = defaultOptimizations();
    try {
        const text = readText(path.join(cwd, ".harness", "config.json"));
        if (text === null)
            return out;
        const saved = JSON.parse(text).optimizations ?? {};
        for (const o of OPTIMIZATIONS) {
            if (typeof saved[o.name] === "boolean")
                out[o.name] = saved[o.name];
        }
    }
    catch {
        // corrupt manifest: defaults stand
    }
    return out;
}
// Explicit settings commands must report invalid configs instead of showing defaults.
function loadOptimizationConfig(manFile) {
    let man = {
        version: VERSION,
        harness: [],
        files: [],
    };
    try {
        if (fs.lstatSync(manFile, { throwIfNoEntry: false })) {
            const text = fs.statSync(manFile).isFile() ? readUtf8Text(manFile) : null;
            if (text === null)
                throw new Error("unreadable manifest");
            man = JSON.parse(text);
            if (!man || typeof man !== "object" || Array.isArray(man)) {
                throw new Error("invalid manifest");
            }
        }
        const { optimizations = {} } = man;
        if (!optimizations || typeof optimizations !== "object" || Array.isArray(optimizations)) {
            throw new Error("invalid optimizations");
        }
        const merged = { ...defaultOptimizations(), ...optimizations };
        if (OPTIMIZATIONS.some(({ name }) => typeof merged[name] !== "boolean")) {
            throw new Error("invalid toggle");
        }
        return { ...man, optimizations: merged };
    }
    catch {
        console.log("[harness] FAIL - .harness/config.json corrupt or unreadable");
        return null;
    }
}
function writeOptimizations(cwd, patch) {
    const manFile = path.join(cwd, ".harness", "config.json");
    const lock = manFile + ".skill-add.lock";
    let fd;
    try {
        fs.mkdirSync(path.dirname(manFile), { recursive: true });
        fd = fs.openSync(lock, "wx");
    }
    catch {
        console.log("[harness] optimizations - could not reserve the manifest for writing");
        return false;
    }
    try {
        fs.closeSync(fd);
        const man = loadOptimizationConfig(manFile);
        if (!man)
            return false;
        Object.assign(man.optimizations, patch);
        fs.writeFileSync(manFile, JSON.stringify(man, null, 2));
    }
    catch {
        console.log("[harness] FAIL - could not write .harness/config.json");
        return false;
    }
    finally {
        fs.rmSync(lock, { force: true });
    }
    return true;
}
function readDisabledByPerf(text) {
    try {
        if (text === null)
            return new Set();
        const list = JSON.parse(text).disabledByPerf ?? [];
        return new Set(Array.isArray(list) ? list.filter((x) => typeof x === "string") : []);
    }
    catch {
        return new Set();
    }
}
// pure: which hooks exceed budget. unit-tested.
export function slowHooks(measurements, budgetMs) {
    return Object.entries(measurements)
        .filter(([, ms]) => ms > budgetMs)
        .map(([name]) => name)
        .sort();
}
function cmdOptimizations(args) {
    const cwd = process.cwd();
    const sub = args[0];
    if (args.length === 0 || (sub === "list" && args.length === 1)) {
        const man = loadOptimizationConfig(path.join(cwd, ".harness", "config.json"));
        if (!man)
            return false;
        const opts = man.optimizations;
        console.log("[harness] optimizations (all on by default):");
        for (const o of OPTIMIZATIONS) {
            console.log(`  ${o.name} [${o.scope}] ${opts[o.name] ? "on" : "off"} - ${o.desc}`);
        }
        return true;
    }
    if (args.length !== 2 || (sub !== "enable" && sub !== "disable")) {
        console.log("[harness] optimizations - use list or (enable|disable) <name|all>");
        return false;
    }
    const target = args[1];
    const names = target === "all"
        ? OPTIMIZATIONS.map((o) => o.name)
        : OPTIMIZATIONS.map((o) => o.name).filter((n) => n === target);
    if (names.length === 0) {
        console.log(`[harness] optimizations - unknown name "${target}" (try: ${OPTIMIZATIONS.map((o) => o.name).join(", ")})`);
        return false;
    }
    const patch = {};
    for (const n of names)
        patch[n] = sub === "enable";
    if (!writeOptimizations(cwd, patch))
        return false;
    console.log(`[harness] ok - optimizations ${sub}d: ${names.join(", ")}`);
    return true;
}
async function runCommand(cmd, flags) {
    if (cmd === "context") {
        if (guiMode) {
            console.log("[harness] context runs in the terminal only");
            return false;
        }
        const root = selfRoot();
        if (!root)
            return false;
        const helper = path.join(root, "src", "harness", "context_pack.py");
        const result = spawnSync("python3", ["-I", helper, ...flags], { stdio: "inherit" });
        if (result.error)
            console.error("[harness] context requires Python 3.9+");
        return result.status === 0;
    }
    const all = [cmd, ...flags];
    if (all.includes("-h") ||
        all.includes("--help") ||
        cmd === "help" ||
        cmd === "-h" ||
        cmd === "--help") {
        help();
        return true;
    }
    if (all.includes("-v") ||
        all.includes("--version") ||
        cmd === "version" ||
        cmd === "-v" ||
        cmd === "--version") {
        console.log(`harness ${VERSION}`);
        return true;
    }
    switch (cmd) {
        case "init": {
            return cmdInit(flags);
        }
        case "doctor": {
            return cmdDoctor(flags);
        }
        case "status": {
            return cmdStatus();
        }
        case "bench": {
            return cmdBench(flags);
        }
        case "map": {
            if (flags.length > 0) {
                console.log("[harness] map takes no arguments. Run harness map in the directory to index.");
                return false;
            }
            return cmdMap();
        }
        case "cost": {
            return cmdCost(flags);
        }
        case "optimize": {
            return cmdOptimize();
        }
        case "optimizations": {
            return cmdOptimizations(flags);
        }
        case "adapter": {
            if (flags[0] === "add" || flags[0] === "remove") {
                const raw = flags[1] ?? "";
                if (!/^[a-z0-9-]+$/.test(raw)) {
                    console.log(`[harness] adapter ${flags[0]} - want a lowercase-hyphen name`);
                    return false;
                }
                const dir = path.join(process.cwd(), ".harness", "adapters", raw);
                if (flags[0] === "remove") {
                    if (!fs.existsSync(dir) ||
                        !fs.existsSync(path.join(dir, "adapter.json"))) {
                        console.log(`[harness] adapter remove - no custom adapter named "${raw}"`);
                        return false;
                    }
                    try {
                        fs.rmSync(dir, { recursive: true });
                    }
                    catch {
                        console.log(`[harness] adapter remove - could not remove ${dir}`);
                        return false;
                    }
                    console.log(`[harness] ok - adapter ${raw} removed`);
                    return true;
                }
                if (fs.existsSync(dir)) {
                    console.log(`[harness] adapter add - ${dir} exists already`);
                    return false;
                }
                const adapterJson = JSON.stringify({
                    name: raw,
                    displayName: raw,
                    skillPath: "",
                    hookPath: "",
                    memoryPath: "MEMORY.md",
                    agentsPath: "AGENTS.md",
                    transpile: "./transpile.sh",
                    notes: `Fill in skillPath, then run: harness init --harness ${raw}`,
                }, null, 2) + "\n";
                const wrapper = `#!/usr/bin/env bash\n# install this adapter's files into the current project.\n# delegates to harness init so there is one real implementation.\nset -euo pipefail\nif ! command -v harness >/dev/null 2>&1; then\n  echo "[${raw}] harness not found - install it first" >&2\n  exit 1\nfi\nexec harness init --harness ${raw} --migrate\n`;
                try {
                    fs.mkdirSync(dir, { recursive: true });
                    fs.writeFileSync(path.join(dir, "adapter.json"), adapterJson);
                    fs.writeFileSync(path.join(dir, "transpile.sh"), wrapper);
                    fs.chmodSync(path.join(dir, "transpile.sh"), 0o755);
                }
                catch {
                    console.log(`[harness] adapter add - could not scaffold ${raw}`);
                    return false;
                }
                console.log(`[harness] ok - adapter ${raw} scaffolded (fill in skillPath, then: harness init --harness ${raw})`);
                return true;
            }
            if (flags[0] === "list" || flags.length === 0) {
                const root = selfRoot();
                if (!root) {
                    console.log("[harness] adapter - cannot locate install");
                    return false;
                }
                const packaged = listAdapters(root);
                const packagedNames = new Set(packaged.map((a) => a.name));
                for (const a of packaged) {
                    console.log(`  ${a.name}${a.json?.displayName ? ` - ${a.json.displayName}` : ""}${a.error ? ` (${a.error})` : ""}`);
                }
                for (const a of listAdapters(process.cwd(), path.join(".harness", "adapters"))) {
                    if (packagedNames.has(a.name)) {
                        console.log(`  ${a.name} (custom override)${a.error ? ` (${a.error})` : ""}`);
                        continue;
                    }
                    console.log(`  ${a.name} (custom)${a.error ? ` (${a.error})` : ""}`);
                }
                return true;
            }
            console.log(`[harness] adapter ${flags.join(" ")} - not implemented yet`);
            return true;
        }
        case "skill": {
            if (flags[0] === "add") {
                return cmdSkillAdd(flags.slice(1));
            }
            if (flags[0] === "remove") {
                if (flags.length !== 2 || flags[1].trimStart().startsWith("-")) {
                    console.log("[harness] skill remove - expected one skill name and no options");
                    return false;
                }
                const name = sanitizeSkillName(flags[1]);
                if (!name) {
                    console.log("[harness] skill remove - give an added skill name");
                    return false;
                }
                return removeAddedSkill(name);
            }
            if (flags[0] === "verify") {
                const { added, corrupt } = readAddedSkills(process.cwd());
                if (corrupt) {
                    console.log("[harness] FAIL - .harness/config.json corrupt");
                    return false;
                }
                const list = flags[1]
                    ? added.filter((a) => a.name === flags[1])
                    : added;
                if (flags[1] && list.length === 0) {
                    console.log(`[harness] skill verify - no added skill named "${flags[1]}"`);
                    return false;
                }
                if (list.length === 0) {
                    console.log("[harness] skill verify - no added skills (add one with: harness skill add owner/repo)");
                    return true;
                }
                const bad = list
                    .map((a) => verifyAddedSkill(process.cwd(), a))
                    .filter((x) => Boolean(x));
                if (bad.length > 0) {
                    console.log(`[harness] FAIL - skills: ${bad.join(", ")}`);
                    return false;
                }
                console.log(`[harness] ok - ${list.length} added skill(s) verified`);
                return true;
            }
            const root = selfRoot();
            if (!root) {
                console.log("[harness] skill - cannot locate install");
                return false;
            }
            const skills = listSkills(root);
            if (flags.length === 0 || flags[0] === "list") {
                for (const s of skills) {
                    console.log(`  ${s.name} - ${s.desc || "(no description)"} (~${fmtTok(s.tokens)})`);
                }
                return true;
            }
            if (flags[0] === "search") {
                const q = flags.slice(1).join(" ").toLowerCase().trim();
                if (!q) {
                    console.log("[harness] skill search - give a query");
                    return false;
                }
                const hits = skills.filter((s) => {
                    const body = (readText(s.file) ?? "").toLowerCase();
                    return (s.name.includes(q) ||
                        s.desc.toLowerCase().includes(q) ||
                        body.includes(q));
                });
                if (hits.length === 0) {
                    console.log(`[harness] skill search - no skills match "${q}"`);
                }
                for (const s of hits) {
                    console.log(`  ${s.name} - ${s.desc || "(no description)"}`);
                }
                return true;
            }
            if (flags[0] === "lint") {
                const only = flags[1] ?? "";
                const list = only ? skills.filter((s) => s.name === only) : skills;
                if (only && list.length === 0) {
                    console.log(`[harness] skill lint - unknown skill "${only}" (try: harness skill list)`);
                    return false;
                }
                let bad = 0;
                for (const s of list) {
                    const fm = parseFrontmatter(readText(s.file) ?? "");
                    const problems = [];
                    if (!fm)
                        problems.push("frontmatter missing name/description");
                    else if (!fm.desc)
                        problems.push("description missing");
                    if (problems.length > 0) {
                        console.log(`  ${s.name} FAIL - ${problems.join("; ")}`);
                        bad += 1;
                    }
                    else {
                        console.log(`  ${s.name} ok`);
                    }
                }
                return bad === 0;
            }
            if (flags[0] === "update") {
                const name = sanitizeSkillName(flags[1] ?? "");
                if (!name) {
                    console.log("[harness] skill update - give an added skill name");
                    return false;
                }
                return cmdSkillUpdate(name);
            }
            if (flags[0] === "info") {
                const s = skills.find((x) => x.name === flags[1]);
                if (!s) {
                    console.log("[harness] skill info - unknown skill (try: harness skill list)");
                    return false;
                }
                const body = readText(s.file);
                if (body === null) {
                    console.log(`[harness] skill info - cannot read ${s.name}`);
                    return false;
                }
                console.log(body);
                return true;
            }
            console.log(`[harness] skill ${flags.join(" ")} - not implemented yet`);
            return true;
        }
        case "memory": {
            if (flags[0] === "show") {
                const text = readText(path.join(process.cwd(), "MEMORY.md"));
                if (text === null) {
                    console.log("[harness] memory - no MEMORY.md here (run harness init)");
                }
                else {
                    console.log(text);
                }
                return true;
            }
            if (flags[0] === "prune") {
                if (flags.length === 2 && flags[1] === "--dry-run")
                    return pruneProjectMemory(true);
                if (flags.length > 1) {
                    console.log("usage: harness memory prune [--dry-run]");
                    return false;
                }
                return cmdMemoryPrune();
            }
            if (flags[0] === "sync") {
                const note = flags.slice(1).join(" ").trim();
                if (!note) {
                    console.log("[harness] memory sync - give a note to append");
                    return false;
                }
                return cmdMemorySync(note);
            }
            if (flags[0] === "stats") {
                const json = flags[1] === "--json";
                if (flags.length > (json ? 2 : 1)) {
                    console.log("usage: harness memory stats [--json]");
                    return false;
                }
                const active = readUtf8Text("MEMORY.md");
                const archive = readUtf8Text("MEMORY.archive.md");
                if (active === null || (archive === null && fs.existsSync("MEMORY.archive.md"))) {
                    const error = "missing or unreadable memory file";
                    console.log(json ? JSON.stringify({ error }) : `[harness] memory - ${error}`);
                    return false;
                }
                const metrics = (text) => ({
                    tokens: estTokens(text),
                    lines: text.split("\n").length - Number(!text || text.endsWith("\n")),
                    sections: text.split("\n").filter((line) => /^#{1,6}[ \t]/.test(line)).length,
                });
                const opts = readOptimizations(process.cwd());
                const report = { active: metrics(active), archive: archive === null ? null : metrics(archive),
                    prune: opts["prune-memory"] !== false, rotate: opts["archive-rotate"] !== false };
                if (json)
                    console.log(JSON.stringify(report));
                else {
                    const { tokens, lines, sections } = report.active;
                    console.log(`  MEMORY.md ~${fmtTok(tokens)} tokens, ${lines} lines, ${sections} sections`);
                    if (report.archive)
                        console.log(`  MEMORY.archive.md ~${fmtTok(report.archive.tokens)} tokens, ${report.archive.lines} lines`);
                }
                return true;
            }
            if (flags[0] === "search") {
                const term = flags.slice(1).join(" ").trim().toLowerCase();
                if (!term) {
                    console.log("[harness] memory search - give a term to find");
                    return false;
                }
                const files = ["MEMORY.md", "MEMORY.archive.md"];
                let hits = 0;
                for (const f of files) {
                    const text = readText(path.join(process.cwd(), f));
                    if (text === null)
                        continue;
                    text.split("\n").forEach((l, i) => {
                        if (hits < 20 && l.toLowerCase().includes(term)) {
                            console.log(`  ${f}:${i + 1}: ${l.trim().slice(0, 120)}`);
                            hits += 1;
                        }
                    });
                }
                if (hits === 0) {
                    console.log(`[harness] memory - no hits for "${flags.slice(1).join(" ").trim()}"`);
                }
                return true;
            }
            if (flags[0] === "backup") {
                if (flags.length > 1 && (flags.length !== 2 || flags[1] !== "--archive")) {
                    console.log("usage: harness memory backup [--archive]");
                    return false;
                }
                const source = flags[1] === "--archive" ? "MEMORY.archive" : "MEMORY";
                const memFile = path.join(process.cwd(), source + ".md");
                if (!fs.lstatSync(memFile, { throwIfNoEntry: false })?.isFile()) {
                    console.log(`[harness] memory - no regular ${source}.md here`);
                    return false;
                }
                const stamp = new Date().toISOString().slice(0, 10);
                for (let number = 1;; number++) {
                    const suffix = number === 1 ? "" : `-${number}`;
                    const name = `${source}.backup.${stamp}${suffix}.md`;
                    try {
                        fs.copyFileSync(memFile, path.join(process.cwd(), name), fs.constants.COPYFILE_EXCL);
                    }
                    catch (error) {
                        const code = error.code;
                        if (code === "EEXIST")
                            continue;
                        console.log(code === "ENOENT"
                            ? `[harness] memory - no ${source}.md here`
                            : "[harness] FAIL - memory: could not write backup");
                        return false;
                    }
                    console.log(`[harness] ok - memory backed up to ${name}`);
                    return true;
                }
            }
            if (flags[0] === "edit") {
                const memFile = path.join(process.cwd(), "MEMORY.md");
                if (!fs.existsSync(memFile)) {
                    console.log("[harness] memory - no MEMORY.md here (run harness init)");
                    return false;
                }
                if (!process.stdin.isTTY || !process.stdout.isTTY) {
                    console.log(`[harness] memory - no terminal, edit ${memFile} by hand`);
                    return false;
                }
                const editor = (process.env.EDITOR || process.env.VISUAL || "vi").split(" ")[0];
                const r = spawnSync(editor, [memFile], { stdio: "inherit" });
                return r.status === 0;
            }
            console.log(`[harness] memory ${flags.join(" ")} - not implemented yet`);
            return true;
        }
        case "instinct": {
            const root = selfRoot();
            if (!root) {
                console.log("[harness] instinct - cannot locate install");
                return false;
            }
            if (flags[0] === "list" || flags.length === 0) {
                for (const h of listHooks(root)) {
                    console.log(`  ${h} ${isExec(path.join(root, h)) ? "exec" : "noexec"}`);
                }
                return true;
            }
            if (flags[0] === "test") {
                const name = flags[1] ?? "";
                if (!name) {
                    console.log("[harness] instinct test - give a hook name");
                    return false;
                }
                const matched = listHooks(root).filter((h) => h.includes(name));
                if (matched.length === 0) {
                    console.log(`[harness] instinct - no hooks match "${name}"`);
                    return false;
                }
                let bad = 0;
                for (const h of matched) {
                    const r = runHook(path.join(root, h), 10000);
                    console.log(`  ${h} ${r.ms.toFixed(0)}ms exit ${r.status === null ? "timeout" : r.status} ${r.status === 0 ? "ok" : "FAIL"}`);
                    if (r.status !== 0)
                        bad += 1;
                }
                return bad === 0;
            }
            if (flags[0] === "enable" || flags[0] === "disable") {
                const name = flags[1] ?? "";
                if (!name) {
                    console.log(`[harness] instinct ${flags[0]} - give a hook name`);
                    return false;
                }
                const matched = listHooks(root).filter((h) => h.includes(name));
                if (matched.length === 0) {
                    console.log(`[harness] instinct - no hooks match "${name}"`);
                    return false;
                }
                // record intent in the manifest, or the next `doctor --fix` would
                // silently chmod the hooks back on (same list optimize maintains).
                const manFile = path.join(process.cwd(), ".harness", "config.json");
                let man = {
                    version: VERSION,
                    harness: [],
                    files: [],
                };
                const manText = readText(manFile);
                if (manText !== null) {
                    try {
                        man = JSON.parse(manText);
                    }
                    catch {
                        console.log("[harness] FAIL - .harness/config.json corrupt (fix it first)");
                        return false;
                    }
                }
                const disabled = new Set(Array.isArray(man.disabledByPerf)
                    ? man.disabledByPerf.filter((x) => typeof x === "string")
                    : []);
                let done = 0;
                for (const h of matched) {
                    try {
                        fs.chmodSync(path.join(root, h), flags[0] === "enable" ? 0o755 : 0o644);
                        if (flags[0] === "disable")
                            disabled.add(h);
                        else
                            disabled.delete(h);
                        done += 1;
                    }
                    catch {
                        // keep going
                    }
                }
                man.disabledByPerf = [...disabled];
                try {
                    fs.mkdirSync(path.dirname(manFile), { recursive: true });
                    fs.writeFileSync(manFile, JSON.stringify(man, null, 2));
                }
                catch {
                    console.log("[harness] warn - could not record disabled hooks");
                }
                console.log(`[harness] ok - instinct ${flags[0]}d ${done}/${matched.length}`);
                return done === matched.length;
            }
            console.log(`[harness] instinct ${flags.join(" ")} - not implemented yet`);
            return true;
        }
        case "research": {
            if (flags[0] === "search") {
                const term = flags.slice(1).join(" ").trim().toLowerCase();
                if (!term) {
                    console.log("[harness] research search - give a term to find");
                    return false;
                }
                let files = [];
                try {
                    files = fs
                        .readdirSync(path.join(process.cwd(), "research", "findings"))
                        .filter((f) => f.endsWith(".md"))
                        .sort();
                }
                catch {
                    files = [];
                }
                let hits = 0;
                for (const f of files) {
                    const text = readText(path.join(process.cwd(), "research", "findings", f));
                    if (text === null)
                        continue;
                    const line = text
                        .split("\n")
                        .find((l) => l.toLowerCase().includes(term));
                    if (line !== undefined && hits < 20) {
                        console.log(`  ${f} - ${line.trim().replace(/^# /, "").slice(0, 120)}`);
                        hits += 1;
                    }
                }
                if (hits === 0) {
                    console.log(`[harness] research - no findings mention "${flags.slice(1).join(" ").trim()}"`);
                }
                return true;
            }
            if (flags[0] === "remove") {
                const name = flags.slice(1).join(" ").trim();
                if (!name) {
                    console.log("[harness] research remove - give a finding name");
                    return false;
                }
                // A listed filename is already complete. Titles still use the capture slug.
                const file = name.endsWith(".md") && path.basename(name) === name && !name.includes("\\")
                    ? name
                    : `${slugify(name)}.md`;
                const abs = path.join(process.cwd(), "research", "findings", file);
                if (!fs.existsSync(abs)) {
                    console.log(`[harness] research remove - no finding named "${name}"`);
                    return false;
                }
                try {
                    fs.rmSync(abs);
                }
                catch {
                    console.log(`[harness] research remove - could not remove ${file}`);
                    return false;
                }
                console.log(`[harness] ok - research ${file} removed`);
                return true;
            }
            if (flags.length === 0) {
                let files = [];
                try {
                    files = fs
                        .readdirSync(path.join(process.cwd(), "research", "findings"))
                        .filter((f) => f.endsWith(".md"))
                        .sort();
                }
                catch {
                    files = [];
                }
                if (files.length === 0) {
                    console.log('[harness] research - no findings yet (capture one: harness research "query")');
                    return true;
                }
                for (const f of files) {
                    const text = readText(path.join(process.cwd(), "research", "findings", f));
                    const title = text?.split("\n").find((l) => l.startsWith("# ")) ?? f;
                    console.log(`  ${f} - ${title.replace(/^# /, "")}`);
                }
                return true;
            }
            const query = flags.join(" ").trim();
            if (!query) {
                console.log("[harness] research - give a query to capture");
                return false;
            }
            const rel = path.join("research", "findings", `${slugify(query)}.md`);
            const abs = path.join(process.cwd(), rel);
            if (fs.existsSync(abs)) {
                console.log(`[harness] research - ${rel} exists already`);
                return true;
            }
            const stamp = new Date().toISOString().slice(0, 10);
            try {
                fs.mkdirSync(path.dirname(abs), { recursive: true });
                fs.writeFileSync(abs, `# Findings: ${query}\n\nDate: ${stamp}\nStatus: draft\nSources:\n\n- \n\n## Verdict\n\n\n`);
            }
            catch {
                console.log("[harness] FAIL - research: could not write finding");
                return false;
            }
            console.log(`[harness] ok - research stub: ${rel} (fill it in, then plan)`);
            return true;
        }
        case "security": {
            const root = selfRoot();
            if (!root) {
                console.log("[harness] security - cannot locate install");
                return false;
            }
            // a --flag in first position is not the subcommand: without this,
            // `security --staged` reads "--staged" as the subcommand and fails.
            const sub = flags[0] && !flags[0].startsWith("--") ? flags[0] : "audit";
            if (sub !== "audit" && sub !== "scan") {
                console.log(`[harness] security ${flags.join(" ")} - not implemented yet`);
                return true;
            }
            const abs = path.join(root, "security", "audit.sh");
            if (!fs.existsSync(abs)) {
                console.log("[harness] security - audit.sh missing from install");
                return false;
            }
            const rest = sub === flags[0] ? flags.slice(1) : flags;
            const args = sub === "scan" && !rest.includes("--staged")
                ? ["--staged", ...rest]
                : rest;
            const r = spawnSync("bash", [abs, ...args], {
                stdio: "inherit",
                cwd: process.cwd(),
            });
            return r.status === 0;
        }
        case "upgrade":
            if (flags.includes("--check"))
                return cmdUpgradeCheck();
            return selfUpgrade();
        case "gui":
            return cmdGui(flags);
        default:
            console.error(`[harness] unknown command: ${cmd}\nRun harness --help to list commands.`);
            return false;
    }
}
// ---------- web gui (harness gui) ----------
function loadGuiPage() {
    const root = selfRoot();
    if (!root)
        return null;
    return readText(path.join(root, "templates", "gui", "index.html"));
}
function readBody(req, max = 1024 * 1024) {
    return new Promise((resolve, reject) => {
        let body = "";
        let size = 0;
        req.on("data", (c) => {
            size += c.length;
            if (size > max) {
                reject(new Error("too large"));
                req.destroy();
            }
            else {
                body += c.toString("utf8");
            }
        });
        req.on("end", () => resolve(body));
        req.on("error", reject);
    });
}
async function captureRun(cmd, args) {
    const lines = [];
    const realLog = console.log;
    const realErr = console.error;
    console.log = (...a) => {
        lines.push(a.map(String).join(" "));
    };
    console.error = (...a) => {
        lines.push(a.map(String).join(" "));
    };
    try {
        const ok = await runCommand(cmd, args);
        const output = lines.join("\n").trim();
        return { ok, output: output || "(no output)" };
    }
    finally {
        console.log = realLog;
        console.error = realErr;
    }
}
// one run at a time: captureRun installs global loggers, so overlapping
// requests would cross-contaminate each other's output.
let runBusy = false;
export function captureRunSingleton(cmd, args) {
    if (runBusy)
        return Promise.resolve({
            ok: false,
            output: "[harness] a run is already active - wait for it to finish",
        });
    runBusy = true;
    return captureRun(cmd, args).finally(() => {
        runBusy = false;
    });
}
async function handleGui(req, res, page) {
    const send = (code, body, type = "application/json") => {
        res.writeHead(code, { "Content-Type": type });
        res.end(body);
    };
    // loopback-only server, so every stranger at the socket is either a local
    // tool (curl, cron - fine) or a website driving the user's browser (not
    // fine: /api/run can mutate the project). Host must be a
    // loopback name (kills DNS rebinding), cross-site browser hints die, and
    // POST bodies must be real JSON (forms and no-preflight fetch cannot send
    // that content type, which is what makes this an actual CSRF wall).
    const host = String(req.headers.host ?? "").toLowerCase();
    const loopback = /^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/.test(host) && host !== "";
    const origin = String(req.headers.origin ?? "");
    const originOk = origin === "" ||
        /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/i.test(origin);
    const secSite = String(req.headers["sec-fetch-site"] ?? "").toLowerCase();
    if (!loopback || !originOk || secSite === "cross-site") {
        return send(403, JSON.stringify({ ok: false, output: "forbidden" }));
    }
    if (req.method === "POST") {
        const len = Number(req.headers["content-length"] ?? 0);
        const ct = String(req.headers["content-type"] ?? "").toLowerCase();
        if (len > 0 && !ct.startsWith("application/json")) {
            return send(415, JSON.stringify({ ok: false, output: "want application/json" }));
        }
    }
    try {
        const url = new URL(req.url ?? "/", "http://127.0.0.1");
        if (req.method === "GET" && url.pathname === "/") {
            if (page === null)
                return send(500, "gui page missing");
            return send(200, page, "text/html; charset=utf-8");
        }
        if (req.method === "GET" && url.pathname === "/api/status") {
            return send(200, JSON.stringify({
                version: VERSION,
                cwd: process.cwd(),
                agents: { opencode: haveBin("opencode"), claude: haveBin("claude") },
                project: guiProjectStats(),
            }));
        }
        if (req.method === "GET" && url.pathname === "/api/update-info") {
            return send(200, JSON.stringify(await guiUpdateInfo()));
        }
        if (req.method === "POST" && url.pathname === "/api/run") {
            let parsed;
            try {
                parsed = JSON.parse(await readBody(req));
            }
            catch {
                return send(400, JSON.stringify({ ok: false, output: "want {cmd, args}" }));
            }
            if (typeof parsed.cmd !== "string" || !parsed.cmd) {
                return send(400, JSON.stringify({ ok: false, output: "want {cmd, args}" }));
            }
            const argv = Array.isArray(parsed.args)
                ? parsed.args
                    .filter((a) => typeof a === "string")
                    .slice(0, 20)
                : [];
            if (parsed.cmd === "upgrade" &&
                !(argv.length === 1 && argv[0] === "--check")) {
                return send(200, JSON.stringify({
                    ok: false,
                    output: "[harness] upgrade runs only in the terminal (it reinstalls this binary); upgrade --check works here",
                }));
            }
            let timer;
            try {
                const r = await Promise.race([
                    captureRunSingleton(parsed.cmd, argv),
                    new Promise((resolve) => {
                        timer = setTimeout(() => resolve({
                            ok: false,
                            output: "[harness] timed out after 10 minutes",
                        }), 600000);
                    }),
                ]);
                return send(200, JSON.stringify(r));
            }
            finally {
                clearTimeout(timer);
            }
        }
        if (req.method === "POST" && url.pathname === "/api/quit") {
            // Let the active command finish before stopping the server.
            if (runBusy) {
                return send(409, JSON.stringify({
                    ok: false,
                    output: "[harness] a run is active - quit again when it finishes",
                }));
            }
            send(200, JSON.stringify({ ok: true }));
            setTimeout(() => process.exit(0), 100);
            return;
        }
        return send(404, JSON.stringify({ ok: false, output: "not found" }));
    }
    catch (e) {
        // unexpected handler crashes: remote clients get a generic line, the
        // real reason stays in the server log (info exposure discipline).
        console.error(`[harness] gui - ${String(e?.message ?? e)}`);
        try {
            send(500, JSON.stringify({ ok: false, output: "[harness] request failed" }));
        }
        catch {
            // response already gone
        }
    }
}
export function startGuiServer(port) {
    const page = loadGuiPage();
    const server = http.createServer((req, res) => {
        void handleGui(req, res, page);
    });
    return new Promise((resolve, reject) => {
        server.on("error", reject);
        server.listen(port, "127.0.0.1", () => {
            const addr = server.address();
            resolve({
                server,
                port: typeof addr === "object" && addr ? addr.port : port,
            });
        });
    });
}
function openBrowser(url) {
    try {
        if (process.platform === "win32")
            return;
        const cmd = process.platform === "darwin" ? "open" : "xdg-open";
        const child = spawn(cmd, [url], { stdio: "ignore", detached: true });
        child.unref();
    }
    catch {
        // printed URL suffices
    }
}
async function cmdGui(flags) {
    let want = 5000;
    const pi = flags.indexOf("--port");
    if (pi !== -1 && !flags[pi + 1]) {
        console.log("[harness] gui - --port needs a number (harness gui --port 5000)");
        return false;
    }
    if (pi !== -1) {
        const raw = flags[pi + 1] ?? "";
        const n = parseInt(raw, 10);
        if (!raw || !Number.isFinite(n) || n <= 0 || n >= 65536) {
            console.log("[harness] gui - --port needs a number (harness gui --port 5000)");
            return false;
        }
        want = n;
    }
    if (loadGuiPage() === null) {
        console.log("[harness] gui - cannot locate install");
        return false;
    }
    guiMode = true;
    let started = null;
    for (let p = want; p < want + 10; p++) {
        try {
            started = await startGuiServer(p);
            break;
        }
        catch {
            // busy, try next
        }
    }
    if (!started) {
        console.log(`[harness] gui - no free port near ${want}`);
        return false;
    }
    const url = `http://127.0.0.1:${started.port}/`;
    console.log(`[harness] gui - serving ${process.cwd()} at ${url} (Ctrl-C to stop)`);
    openBrowser(url);
    await new Promise(() => { });
    return true;
}
async function main() {
    if (process.argv.length === 3 &&
        ["--plain", "--reduced-motion"].includes(process.argv[2])) {
        plainMenu = process.argv[2] === "--plain";
        if (!plainMenu)
            process.env.HARNESS_REDUCED_MOTION = "1";
        await interactive();
        return;
    }
    if (process.argv.length <= 2) {
        // With piped stdio, HARNESS_INTERACTIVE opts into the line-mode menu.
        if (process.stdin.isTTY || process.env.HARNESS_INTERACTIVE === "1") {
            await interactive();
            return;
        }
        help();
        return;
    }
    const { cmd, flags } = parseArgs(process.argv);
    const ok = await runCommand(cmd, flags);
    if (!ok)
        process.exitCode = 1;
}
// only auto-run as a CLI, never on import (tests import this module).
// argv[1] can be a bin symlink, so compare realpaths, not strings.
const invokedAsCli = (() => {
    try {
        const a1 = process.argv[1];
        if (typeof a1 !== "string" || a1 === "")
            return false;
        if (/(^|[\\/])cli\.(ts|js)$/.test(a1))
            return true;
        return (fs.realpathSync(a1) === fs.realpathSync(fileURLToPath(import.meta.url)));
    }
    catch {
        return false;
    }
})();
if (invokedAsCli) {
    main().catch((e) => {
        console.error("[harness] error:", e);
        process.exit(1);
    });
}
