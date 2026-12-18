# Tool manifest

Add, update or remove workspace tools in [`.chezmoidata/tools.yml`](../.chezmoidata/tools.yml). Chezmoi renders package lists, installer inputs and workspace helpers from it. The [JSON Schema](../.chezmoitemplates/tools.schema.json) defines the accepted format and links to the manifest through its YAML language server directive.

Run `workspace-tools` to list the declared tools and their descriptions in alphabetical order. Chezmoi generates the command in `~/.local/bin` from the same manifest.

See [Weekly session quotas](session-quota.md) for `session-quota` and its local T3 Code pairing.

## Add a tool

1. Give the tool a unique `name` and a one-line `description`. Use the command name if it differs from the package name.
2. Choose the install mechanism. Each `install` map has exactly one key. Omit `install` for tools supplied by the devcontainer or workspace-ansible and for scripts shipped here as dotfiles.
3. Run the tests below, then run `chezmoi apply` in the workspace that should receive the tools.

```yaml
tools:
  - name: rg
    description: Search files for a regular expression
    install:
      brew:
        formula: ripgrep
```

| Install key | Required fields | Rendered target or action |
| --- | --- | --- |
| `brew` | `formula` | `~/.Brewfile`, consumed by `brew bundle`. Add any required tap to `brew_taps`. Optional `minimum_version` makes the post-apply upgrade script check the tool's command. |
| `npm` | `package` | `~/.npm-packages` and the options passed to `npm install -g`. See [npm packages](npm-packages.md) for executable links and `allow_scripts`. |
| `pip` | `requirement` | `~/.config/python/global-requirements.txt`, consumed by `uv tool install`. |
| `script` | `url`, `bin` | Installer calls in `run_after_install-scripts.sh.tmpl`. See [Install scripts](install-scripts.md) for download and rerun behavior. |
| `gh_extension` | `repository` | Extension repositories in `run_after_gh-extensions.sh.tmpl`, in `owner/repo` form. |
| `skills` | `owner`, `repository` | Default GitHub source used by `skills sync`. The workspace organisation takes precedence over the default owner. See [Skills](skills.md). |

Chezmoi preserves manifest order within each installer. For a wrapper or standalone script shipped here, list its home-relative destination under the tool's `files` and add its source under `dot_local/bin/`. The same mechanism declares the Claude launcher at `.claude/cc`. Package managers own package dependencies. If you maintain a fork, use the [fork overlay](fork-overlay.md) to replace the ordered tool or tap list.

## Add an installation mechanism

1. Add a property under `$defs.install.properties` in the schema. Define the allowed and required fields for that mechanism.
2. Add or update a chezmoi template that takes its installer inputs from entries with that key. Keep the installer and its run order next to the other chezmoi scripts. The current `.chezmoiexternal.toml` has no active downloads. Declare an external in a new mechanism if you add one.
3. Extend `tests/test_tools.py` with a valid example and an assertion of what the template renders or passes to the installer. Update the table above.

## Check your changes

With `chezmoi`, Python 3.11 or later, and `uv` available, run the repository's unittest suite with its test dependencies.

```bash
uv run --no-project --with-requirements tests/requirements.txt python3 -m unittest discover -s tests
```

The tests validate the manifest against the schema and render the targets in a disposable home. Invalid install keys or shapes fail the schema check. Chezmoi also rejects unknown mechanisms and missing or unknown install fields when it loads the source state.

The GitHub CLI extension and uv tool hooks also use `flock` on their installation directories. Applies that share a directory take turns running that hook, including when their manifests differ. If two manifests request different versions of the same tool in a shared directory, the last successful install determines the shared version.
