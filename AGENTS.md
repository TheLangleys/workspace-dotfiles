# Workspace dotfiles

This is the dotfiles I use for each devcontainer workspace account, targeting the `vscode` user.

Secrets come from OpenBao through the Wyrwood vault socket; the container holds no token. The one secret file chezmoi writes is Postplan's `~/.postplan/credentials.json`. See `docs/vault.md`.

The AWS CLI is configured for Cloudflare R2, one profile per bucket, with keys read from OpenBao on each call. See `docs/aws-cli.md`.

Declare workspace tools in `.chezmoidata/tools.yml`. See [Tool manifest](docs/tools.md) for the schema and how to add a tool or installer.

The approved agent model catalog lives in `models.yml`. See [Model catalog](docs/models.md) for how to fetch current Artificial Analysis numbers and recompute `pareto` when updating models.

Deck, the Discord conversation CLI, is configured from `.chezmoidata/deck.yml`. See `docs/deck.md`.

The `seek` CLI sends searches to the Seek server in `.chezmoidata/seek.yml`, with a client token read from OpenBao through the Wyrwood socket. See `docs/seek.md`.

vault-keyring is the workspace's keyring: `gh` and other programs keep their logins in OpenBao through it, and an operator signs in to `gh` once for all the workspaces they work in. See `docs/keyring.md`.

Postplan reads its API key from `~/.postplan/credentials.json`. On every apply, `run_after_postplan-credentials.sh` reads that key from OpenBao at `kv/workspace/postplan`, field `api_key`, and writes the file. See `docs/postplan.md`.

`ledger` records the resources a thread or task acquires and how to clean them up, in Skate databases; the boat wrapper records sandboxes itself. See `docs/ledger.md`.

chezmoi keeps one block in `~/.bashrc` and `~/.zshrc` that sources `~/.config/shell/rc.d/*.sh`; shell integration for a tool goes there. The rest of those files is left alone. See `docs/shell.md`.

Forks add data in `.chezmoidata/zz-fork/*.yml` and operator notes in `.includes/fork/*.md`; upstream never commits there. See `docs/fork-overlay.md`.

The GitHub Apps agents act as come from workspace-ansible's map keyed by organisation, rendered to `/etc/gh-vault-agent-app-token/config.yml`. `~/.config/gh-vault-agent-app-token/config.yml` links to it, and each harness's "Your `gh` identity" instruction is rendered from it. See `docs/vault.md`.

## Dependency updates release cooldown

Update what we maintain as soon as a release is published; the [dependency security standard](https://github.com/wyrd-company/skills/blob/main/standards/references/dependency-security.md) exempts it from the 3-day release cooldown:

- npm packages under `@wyrd-company`
- [mnemonic](https://github.com/danielmarbach/mnemonic) (`@danielmarbach/mnemonic-mcp`), where one of us is a maintainer
- Homebrew formulas for our own tools in the `wyrd-company/tools` tap, but not `envconsul`, which is HashiCorp's
- Releases taken directly from GitHub repositories owned by `wyrd-company`, `boblangley` or `TheLangleys`

Go by the name a package is published under, not the source repository it claims. Every other dependency still waits.

## Git identity (operators)

Devcontainers are shared by several humans. Agent commits and pushes name the operator who asked for the work, so that operators get credit for it. Work that no person started may carry the agent's bot instead, when an operator's Kynes token grants it. Operators are declared in `.chezmoidata/operators.yml` (a fork overrides them in `.chezmoidata/zz-fork/`); `run_onchange_after_git-operators.sh.tmpl` renders a `git-<handle>` wrapper, an operator env file and the GitHub .pub for each.

`~/.local/bin/git` is a shim in front of the real git. It is the one place that applies an identity (name, email chosen by the GitHub owner of `origin`, and the SSH key in the forwarded ssh-agent), and it picks the operator from:

1. `OPERATOR`: set it to a human handle, directly or through `git <handle> ...` (`git-as`). Set it to `automation` to run as the organisation's automation App outside T3. The shim accepts `GIT_OPERATOR` when `OPERATOR` is empty or unset while launchers migrate.
2. The T3 thread's registration: agent threads run `git operator set <handle>` once, with the handle the user gave, and plain `git` (including scripts and hooks) then runs as that operator. The registry is keyed by `T3CODE_THREAD_ID` under `~/.local/state/git-operators/`, with an append-only `log`. A thread started by another agent copies the starting thread's registration: `git operator set --from <thread-id>`.
3. The T3 thread's Kynes token, when no operator is registered: `git operator set --token` keeps a token whose `commit-as-bot=<GitHub owner>` grant the thread holds, with the name of the GitHub App its agent's `gh` acts as. The shim then runs `kynes verify` on every commit and push, so a revoked or expired token stops the next one, and gives Git that App's credentials for that owner's repositories only, whichever remote or push URL the push names. The token's directives, such as which branches to push, bind the agent; the shim does not check them. `git operator show` names an operator only, as its callers copy or compare what it prints; `git operator bot` prints the bot and what its token says.
4. None of these: commit creation and pushes stop in both terminals and T3 threads, even if a tool has added a global Git identity. A thread asks the user to register; a terminal asks for `git <handle> <command>`. T3 Code's server can use `commit-tree` to write snapshot objects for handoffs and checkpoints. The shim requires an unset `OPERATOR` and `T3CODE_THREAD_ID`, T3 Code's fixed author and committer identity, and a direct parent running `serve` or `__process-launcher` from `~/.t3/runtime/versions/<version>/t3`.

Inside a T3 thread, the shim refuses `OPERATOR=automation` and requires an explicit human handle to match the thread registration. The requirement includes indirect commit creation (`merge`, `pull`, `rebase`, `cherry-pick`, `revert`, `am`, stash creation, notes writes, history rewriting and commit-writing plumbing), and pushes over SSH, HTTPS and local transports. Aliases are expanded before classification, and shell aliases and repository iterators route nested Git calls through the shim. Selected operators supply the committer and SSH key even if stale environment variables or command-line config name someone else; original authors can still be preserved.

Everything else needs no operator: fetch, clone, ls-remote, tags, branches, worktree management, inspection, stash application/removal and explicit recovery modes. `merge --ff-only`, `pull --ff-only`, `merge --no-commit`, `cherry-pick/revert --no-commit` and `commit --dry-run` are also allowed when no option reenables commit creation. `pull --no-commit` still needs an operator because configuration may select a rebase. `core.sshCommand = ~/.local/bin/git-ssh-guard` permits SSH reads through the forwarded agent and rejects anonymous receive-pack calls. Private repository access still depends on the available credentials. No git hooks are involved, so repo hooks (lefthook) keep working. The private keys come from the forwarded ssh-agent (wyrwood), which holds every operator's key. Automation (workspace-ansible, Dagu, project-template hooks) commits as the organisation's automation App through `git automation`; it is not for interactive use.

This is a policy for the workspace's Git entry points, not a security sandbox against arbitrary executable code or explicitly invoking a different Git binary. Test it with `python3 -m unittest discover -s tests`; the Git tests use isolated homes, local repositories and fake SSH, without real credentials or network access.

## Harness config the harness also writes

Root-owned configuration belongs to workspace-ansible; user-owned configuration belongs here. Prefer `/etc` for common settings when the application supports it; otherwise use dotfiles.

Codex rewrites `~/.codex/config.toml` itself (hook trust, plugins, the model, `/statusline`), so chezmoi never owns it. `dot_codex/modify_private_config.toml` is a modify template: it sets only its listed keys (`notice`, `tui`), only when one is missing or differs, and otherwise passes the file through unchanged. The model is the user's. System-wide Codex and Claude Code settings (the Xolotl provider, the plugin marketplace, the git-operator hook) are in `/etc`, rendered by workspace-ansible.

Claude Code's `~/.claude.json` is also written by the client. `modify_private_dot_claude.json` sets only the required Xolotl MCP connection keys, preserving other settings and passing an unchanged file through byte for byte. It reads the URL from `/etc/workspace/config.yml`; the shared header helper is installed by workspace-ansible.

T3 Code writes `~/.t3/userdata/settings.json` itself. `dot_t3/private_userdata/modify_private_settings.json` merges the workspace favorites, model preferences (`providerModelPreferences`), default and fallback model selections, runtime, snooze, workflow, sidebar, idle and project-list preferences, and the Antigravity provider instance. The `private_userdata` source directory matches the owner-only permissions T3 Code sets on `~/.t3/userdata`. Top-level managed keys (including `favorites`, `providerModelPreferences`, `snoozePresets`, `defaultModelSelection` and `fallbackModelSelection`) are replaced as a whole, including explicit `null` values such as `sidebarAutoSettleAfterDays`. Each provider instance sets only `driver`, `displayName` and `enabled`, so other instances and any extra keys stay; the merge removes the retired Grok instance (`grok` with driver `grok`). It sets an explicit disabled `cursor` instance when that entry is absent or is the retired Grok Build instance (`cursor` driver with display name `Grok Build`), since T3 Code enables the default provider when the entry is absent. Other settings, such as `projectSettingsOverrides` and `theme`, are preserved, and an unchanged file passes through byte for byte.

## Skills

`skills sync` manages the clean main clone at `~/.local/share/skills/base`, calls its build with workspace and project overlays, and publishes a real copy for Codex and Pi, with Claude Code links into that view. Chezmoi's post-apply hook runs the same command and reports failures without failing apply. See [Skills](docs/skills.md), including the safe migration of the old `~/.agents/skills` clone and its linked worktrees.
