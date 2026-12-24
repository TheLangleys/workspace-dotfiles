# Workspace services

`workspace-service` (`dot_local/bin/executable_workspace-service`) runs long-lived dev servers, preview apps and helper daemons under the workspace's `user-services` s6 supervisor (`/etc/services.d/user-services`, installed by `workspace-ansible`). Because `user-services` runs as a sibling of `t3code-server` under PID 1, processes started through `workspace-service` stay alive after a T3 Code turn or thread stops.

Static sites served directly from disk (`root *` and `file_server` in `/etc/caddy/conf.d/<name>.caddy`) do not need a backing process; Caddy already serves them under its own top-level s6 service. Use `workspace-service` for anything that runs a server process.

## How it works

The `user-services` supervisor runs `/command/s6-svscan` as `vscode` on `~/.local/state/user-services` (overrideable with `WORKSPACE_SERVICES_DIR`). Each service `<name>` gets:

- A supervised directory at `~/.local/state/user-services/<name>` with its own `run` script, `meta.json` metadata and `log/run` logger.
- Rotated logs under `~/.local/state/user-services/.logs/<name>/current` via `s6-log` (3 files, 1 MB each).
- Its own process group (`s6-supervise` runs each service in a new session), so `stop`, `restart` and `rm` terminate the entire process tree (including child workers spawned by `pnpm`, `vite` or shell wrappers) instead of leaving orphan listeners behind.
- Optional Caddy routing when `--caddy` or `--subdomain` is passed: writes `/etc/caddy/conf.d/<subdomain>.caddy` marked with `# managed-by: workspace-service <name>` and waits for local Caddy to serve the route. `workspace-service` refuses to overwrite or delete a Caddy fragment it did not create.
- Automatic `ledger` registration (`service:<name>`) with `workspace-service rm --missing-ok <name>` as cleanup and `workspace-service exists <name>` as verify, and automatic release on `rm`.

Services live under `~/.local/state/user-services`, so they survive T3 thread stops, T3 server restarts and container restarts, and clear on a container rebuild. Do not pass secrets in `--env`; read secrets on demand with `bao`.

## Commands

```sh
workspace-service up preview --cwd /workspace/app --port 45171 --caddy -- node server.mjs
workspace-service up api --cwd /workspace/app --port 8081 --subdomain preview-api -- uvicorn app:app --port 8081
workspace-service up worker --cwd /workspace/app -- python3 worker.py
workspace-service list [--json]
workspace-service status preview [--json]
workspace-service logs preview [-n 50] [-f]
workspace-service stop preview
workspace-service start preview
workspace-service restart preview
workspace-service rm [--missing-ok] [--keep-logs] preview
workspace-service exists preview
```

Exit codes: `0` for success (or service exists for `exists`), `1` for operational failure (or service missing for `exists`), and `2` for invalid usage.

## Tests

```sh
uv run --no-project --with-requirements tests/requirements.txt python3 -m unittest tests.test_workspace_service
```

The test suite exercises a real `s6-svscan` instance in a temporary directory, process-group cleanup, log capture, Caddy fragment safety and reload verification, failure rollback and `ledger` integration.
