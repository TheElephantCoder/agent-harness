# Contributing

## Build from source

Use Node 20.19+ or 22.12+ for development tooling, npm, Bash, Git and Python 3.9+. CI uses Node 20 and Python 3.11. Use an isolated Python environment so the editable CLI stays separate from your normal installation.

```bash
git clone https://github.com/TheElephantCoder/agent-harness.git
cd agent-harness
npm ci
npm run build
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
```

Use `node dist/harness/cli.js` and `python src/harness/cli.py` to select a specific frontend. Rebuild after TypeScript changes and commit the generated distribution with the source. Keep `dist/harness/cli.js` executable.

## Check your change

```bash
npm run build
npm run lint
npm test
python -m pytest tests/ -q
npm audit
bash scripts/check-versions.sh
bash security/audit.sh
node dist/harness/cli.js doctor --strict
```

Run `node dist/harness/cli.js bench --quick` in a clean checkout. It runs actual hooks, and the formatter can rewrite unstaged files. To compare measurements, run the same benchmark with `--compare` after your change. Every run replaces its local baseline.

Oxlint checks TypeScript and Prettier formats it. The Python suite includes end-to-end tests against both frontends. Add a focused regression case for changed behavior.

## Extending the project

- Follow the [skill guide](skills/README.md) for frontmatter and validation.
- For a [hook](instincts/README.md), add an executable script and descriptor, then test registration in each relevant adapter.
- For a [new adapter](adapters/README.md), document the marker and outputs. Test both fresh installation and preservation of existing files.
- When changing CLI commands, update the [reference](docs/cli.md), README, Debian manual and interactive entry points.

Keep pull requests focused. Include reproduction steps, test results and any compatibility risks. Use [private reporting](SECURITY.md) for vulnerabilities.
