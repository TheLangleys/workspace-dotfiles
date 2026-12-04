# Install scripts

Use the `script` mechanism in the [tool manifest](tools.md) for tools distributed through a vendor's `install.sh`.

```yaml
tools:
  - name: uv
    description: Manage Python projects and packages
    install:
      script:
        url: https://astral.sh/uv/install.sh
        bin: ~/.local/bin/uv
        env:
          UV_INSTALL_DIR: ~/.local/bin
          UV_NO_MODIFY_PATH: "1"
```

| Field | Required | Meaning |
| --- | --- | --- |
| `url` | Yes | HTTPS URL of the vendor's install script. |
| `bin` | Yes | Installed command on `PATH` or path to the executable, such as `~/.local/bin/uv`. The runner checks it before and after installation. |
| `shell` | No | Interpreter that runs the downloaded script. Defaults to `sh`. |
| `sha256` | No | SHA-256 checksum of the original download, before any `sed` edits. |
| `args` | No | Arguments passed to the vendor script in order. |
| `env` | No | Environment variables to set for the vendor script. |
| `sed` | No | Expressions applied in order to the downloaded script before running it. |

A value in `env`, or an argument, that starts with `~/` is passed as an absolute path under `$HOME`.

Read the script before adding it. Check that the unattended installer avoids each of these steps.

- Read from `/dev/tty`. The script gets no input, but it can still open the terminal. Dagu and Ansible run without a terminal. Remove the redirect as well as the command, since even `: < /dev/tty` fails there.
- Start a sign-in or onboarding flow. Remove the step with `sed`.
- Edit shell rc files. Most scripts read a switch or `$SHELL`; set it in `env`.
- Install outside `~/`. Prefer `~/.local/bin`, and set `bin` to a `~/` path when the install dir may not be on `PATH` while chezmoi runs.

## How it runs

`run_after_install-scripts.sh.tmpl` runs on every apply, after chezmoi has written the files and run the Brewfile, npm and pip scripts. It processes each entry in three steps.

1. Skips the entry, without a download, when `bin` exists and the entry is unchanged since its last successful install. The state is one file per tool under `~/.local/state/install-scripts/`, holding a hash of the entry.
2. Otherwise downloads the script to a temporary directory over HTTPS, refusing a redirect to any other protocol, checks `sha256` when one is set (against the download, before any edit), applies the `sed` expressions, and runs it there with `env` and `args`, with no input so a prompt cannot wait for an answer. An expression that changes nothing fails the entry before the script runs, since the vendor may have moved the step it used to remove.
3. Records the install only when the script exits 0 and `bin` then exists. A failure to write the record fails the entry, since the next apply would install it again.

Changing the tool name or a field under `install.script` reinstalls that tool. Deleting its binary does too. Upgrades of unchanged entries are left to the tool's own updater, such as `uv self update`. Removing an entry does not uninstall the tool.

The runner tries all entries, lists failures, and exits 1 if any failed. The next apply retries failed entries. Run `python3 -m unittest tests.test_install_scripts` to exercise it with a fake `curl`.
