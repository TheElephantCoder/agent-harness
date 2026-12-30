# Developing agent-harness

The repository contains a TypeScript CLI and a Python implementation. Keep project operations consistent in both. The web interface uses the Node build.

- Follow [contributor setup](../CONTRIBUTING.md) and run the Node and Python suites.
- Rebuild tracked `dist/` after TypeScript changes. Use Oxlint and Prettier for TypeScript.
- See [adapter mappings](../docs/adapters.md) for detection, generated paths and hook support.
- Keep private project notes out of distributed templates. The root `MEMORY.md` holds local working notes.
- Document performance measurements with their workload, model and hardware. Separate local CLI timings from agent task costs.
- Use `file:line` references and concise, factual summaries.
