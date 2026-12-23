# Antigravity

The [Antigravity CLI](https://antigravity.google/product/cli) (`agy`) is installed by the `antigravity-cli` devcontainer feature. It signs in with a personal Google subscription, once, and keeps the OAuth token in `~/.gemini`, a workspace mount (`state/antigravity`). T3 Code's managed policy pins `HTTPS_PROXY` and `NO_PROXY` on every Antigravity provider instance it runs, pointing at a loopback bridge to [Xolotl's HTTPS forward proxy](https://github.com/wyrd-company/workspace-ansible/blob/7a465de3e07372ab9524f8a77b7dfcdd4ffffbcd/README.md#L16), so those sessions' model requests reach Xolotl without changing Google subscription sign-in. The bridge is on when the workspace has a Xolotl key and upstream, and `xolotl_forward_proxy_enabled: false` turns it off. `agy` run from a terminal does not get that policy, so its traffic does not go through Xolotl unless `HTTPS_PROXY` is set for it.

## What the dotfiles set

| Path | Purpose |
| --- | --- |
| `~/.gemini/AGENTS.md` | Core instructions, with the `gh` identity of `harnesses.antigravity` in the GitHub App map (`docs/vault.md`). `agy` sets `ANTIGRAVITY_AGENT=1`, which the `gh` shim reads. |
| `~/.gemini/config/mcp_config.json` | The mnemonic MCP server (from the Wyrd marketplace checkout) and Xolotl's MCP gateway via the loopback Caddy proxy (`http://127.0.0.1:18317/mcp`, authenticated per request by `caddy-header-auth` running `/usr/local/bin/xolotl-mcp-headers`). |
| `~/.gemini/config/hooks.json` | A `SessionStart` hook, `~/.local/bin/agy-git-operator-hook`: it wraps the git-operator script, whose plain text Antigravity needs as `{"injectSteps": [{"userMessage": ...}]}`. |
| `~/.gemini/config/skills` | A link to the published skills at `~/.agents/skills`. |

`mcp_config.json` and `hooks.json` are modify templates, like `~/.claude.json`: chezmoi sets only its own `mnemonic` and `xolotl` servers and `wyrd` hook group and keeps everything else, such as servers added with `agy mcp add`.

The sign-in, `settings.json` and conversations are the client's own and chezmoi does not touch them.

## T3 Code's Antigravity provider

T3 runs its own copy of the same binary with a separate profile at `~/.t3/userdata/providers/antigravity/<hash>/`, a stand-in for `~/.gemini`, and its own sign-in. `run_after_link-antigravity-t3-profile.sh` links `AGENTS.md`, `config/mcp_config.json`, `config/hooks.json` and `config/skills` of each profile to the ones in `~/.gemini`, so both clients share one setup. T3's `config/config.json`, `config/projects` and sign-in stay its own. The script replaces an empty file the provider created and leaves any other real file where it is.

## Not covered

- Environment for the mnemonic server: the file passes the Vault socket, CA and SSH agent paths. Antigravity does not document whether a stdio server inherits the rest, such as `T3CODE_THREAD_ID`.
