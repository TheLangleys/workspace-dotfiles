# Workspace services

`workspace-service` (`dot_local/bin/executable_workspace-service`) runs long-lived dev servers, preview apps and helper daemons under the workspace's `user-services` s6 supervisor (`/etc/services.d/user-services`, installed by `workspace-ansible`). Because `user-services` runs as a sibling of `t3code-server` under PID 1, processes started through `workspace-service` stay alive after a T3 Code turn or thread stops.

Static sites served directly from disk (`root *` and `file_server` in `/etc/caddy/conf.d/<name>.caddy`) do not need a backing process; Caddy already serves them under its own top-level s6 service. Use `workspace-service` for anything that runs a server process.

## How it works

The `user-services` supervisor runs `/command/s6-svscan` as `vscode` on `~/.local/state/user-services` (overrideable with `WORKSPACE_SERVICES_DIR`). Each service `<name>` gets:

- A supervised directory at `~/.local/state/user-services/<name>` with its own `run` script, `finish` cleanup script, `meta.json` metadata and `log/run` logger.
- Rotated logs under `~/.local/state/user-services/.logs/<name>/current` via `s6-log` (3 files, 1 MB each).
- Its own process group (`s6-supervise` runs each service in a new session) plus a `finish` hook that kills any remaining members of the exited process group, so `stop`, `restart`, `rm` and process exits terminate the entire process tree instead of leaving orphan listeners behind. `stop` writes s6's `down` marker so a stopped service stays down across supervisor or container restarts.
- Optional Caddy routing when `--caddy` or `--subdomain` is passed: writes `/etc/caddy/conf.d/<subdomain>.caddy` marked with `# managed-by: workspace-service <name>`, validates the full `/etc/caddy/Caddyfile` with `caddy adapt` so duplicate hosts in differently named fragments are rejected, and waits for local Caddy to serve the route. `workspace-service` refuses to overwrite or delete a Caddy fragment it did not create.
- Automatic `ledger` registration (`service:<name>`) before startup with `workspace-service rm --missing-ok <name>` as cleanup and `workspace-service exists <name>` as verify, and automatic release on `rm`.

Services live under `~/.local/state/user-services`, so they survive T3 thread stops, T3 server restarts and container restarts, while a container rebuild clears `~/.local/state/user-services` (host-mounted `/etc/caddy/conf.d` persists, and `workspace-service rm <name>` or `ledger clean service:<name>` still detects and deletes any leftover managed fragment). Do not pass secrets in `--env`; read secrets on demand with `bao`.

## Important runtime details

- **Bind `127.0.0.1:<port>` explicitly.** `--port` only tells `workspace-service` which free IPv4 loopback port to verify and proxy to; it is not passed to the command. Configure the server to bind `127.0.0.1` and that port (servers that bind only `::1` fail readiness).
- **Accept the workspace host header.** When using `--caddy` or `--subdomain`, configure the application to allow `<subdomain>.$HOSTNAME` (for example Vite's `allowedHosts`), and verify the served page returns HTTP `200` with the expected content.
- **Supervisor environment, not caller shell.** Services inherit the `user-services` supervisor's container environment and `PATH`, not variables exported only in the calling shell. Pass any extra variables explicitly with `--env KEY="$KEY"`.

## Commands

```sh
workspace-service up preview --cwd /workspace/app --port 45171 --caddy -- node server.mjs --host 127.0.0.1 --port 45171
workspace-service up api --cwd /workspace/app --port 8081 --subdomain preview-api -e NODE_ENV=development -- uvicorn app:app --host 127.0.0.1 --port 8081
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

Exit codes: `0` for success (or service/managed fragment exists for `exists`), `1` for operational failure (or absent for `exists`), and `2` for invalid usage.

## Tests

```sh
uv run --no-project --with-requirements tests/requirements.txt python3 -m unittest tests.test_workspace_service
```

The test suite exercises a real `s6-svscan` instance in a temporary directory, process-group and `finish` orphan cleanup, `down` persistence across supervisor restarts, occupied-port refusal, duplicate-host validation via `caddy adapt`, Caddy route readiness failure and slow-response tolerance, unmanaged fragment protection, post-rebuild orphaned fragment cleanup, failed `start`/`restart` log reporting, log capture, failure rollback and `ledger` integration.
