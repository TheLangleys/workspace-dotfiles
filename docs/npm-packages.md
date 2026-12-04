# npm packages

Add or remove a tool with an `npm` install entry in the [tool manifest](tools.md), then run `chezmoi apply`. Chezmoi generates `~/.npm-packages` from those entries.

The devcontainer sets `NPM_CONFIG_PREFIX=~/.npm-global`, so `npm install -g` puts commands in `~/.npm-global/bin`. The dotfiles link those commands into `~/.local/bin`, which is on `PATH` for login shells, scripts and agents.

## How it runs

1. `run_onchange_dot_npm-packages.sh.tmpl` installs the packages when the generated list or installer changes. Set `install.npm.allow_scripts: true` on a package that needs its npm lifecycle scripts, such as `postinstall`. The runner adds its package name to npm 11's `--allow-scripts` option.
2. `run_after_npm-bins.sh` reads the `bin` field of each installed package's `package.json` and links each command into `~/.local/bin`. It removes links into the npm global bin for commands that left the list. It keeps any preexisting file or unrelated link, such as the `gh` or `git` shim. A missing package fails the run after the script links the rest.

The installer takes an exclusive lock on the effective npm global prefix. The link hook takes a shared lock while reading installed package metadata and reconciling local links. Concurrent applies wait for access to the prefix, then use their own package lists. The kernel releases the locks when their holders exit.

Removing a package only removes its links. `~/.npm-global` is a bind mount shared with other workspaces that may still use the package.

Run `python3 -m unittest tests.test_npm_bins` to check link creation and cleanup.
