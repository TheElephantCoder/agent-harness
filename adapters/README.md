# Adapter sources

Each built-in directory contains `adapter.json` and a `transpile.sh` wrapper. The wrapper runs `harness init --harness NAME --migrate` in the current project. The Node and Python CLIs implement file conversion and hook registration.

See the [adapter reference](../docs/adapters.md) for paths and detection. When adding a built-in adapter, update both CLIs, its descriptor, executable wrapper, reference table and installation tests. Use `harness adapter add` for a project-local scaffold.
