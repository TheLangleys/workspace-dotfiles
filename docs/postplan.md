# Postplan

[Postplan](https://postplan.dev) uploads static HTML. npm installs the CLI from the [tool manifest](tools.md). See [npm-packages.md](npm-packages.md).

## API key

`run_after_postplan-credentials.sh` writes `~/.postplan/credentials.json` on every `chezmoi apply`, including the unattended `chezmoi update --init`. A successful run leaves the file at mode 0600 and the directory at mode 0700, including when the contents already match. It has one field, `apiKey`, read from OpenBao when the script runs:

| Path | Field |
| ---- | ----- |
| `kv/workspace/postplan` | `api_key` |

The path is namespace-relative, as in [vault.md](vault.md). The key is not in this repository, and it is not rendered into a chezmoi target. `chezmoi diff` and `chezmoi apply --dry-run --verbose` show the script text. They do not show the key, and a dry-run does not run the script or change the file.

Postplan reads `apiKey` from that file. A nonempty `POSTPLAN_API_KEY` is the key Postplan uses instead. Postplan 0.0.6 still reads `credentials.json` when that variable is set.

The script writes only `credentials.json`. Draft bindings under `~/.postplan/drafts/` stay as Postplan wrote them. `postplan auth login` and `postplan auth set` rewrite `credentials.json`. The next `chezmoi apply` replaces the file from the vault. The file is not a chezmoi target, so that apply does not ask whether to overwrite it. To replace the file without applying anything else:

```bash
chezmoi apply --source-path ~/.local/share/chezmoi/run_after_postplan-credentials.sh
```

A denied read, or a missing or empty `api_key`, makes the script exit non-zero and leaves the existing file unchanged. `chezmoi apply` then exits non-zero. A denied read of this path does that on the script, after chezmoi has applied its files. Every workspace binding needs this grant before the script reaches it:

```hcl
path "kv/data/workspace/postplan" {
  capabilities = ["read"]
}
```

KV v2 ACL paths include `data/`. The `bao kv` path does not.

Store or rotate the key on the OpenBao server, in the `wyrwood` namespace:

```bash
# Prompts without echo, so the key stays out of shell history; printf adds no newline (api_key=- keeps one)
read -rsp 'Postplan API key: ' key; echo
printf %s "$key" | bao kv put -namespace=wyrwood kv/workspace/postplan api_key=-
unset key
```

## Checking

```bash
chezmoi apply --source-path ~/.local/share/chezmoi/run_after_postplan-credentials.sh &&
  env -u POSTPLAN_API_KEY postplan whoami
```

`whoami` runs only when that apply exits zero. It prints the account and the key's name. It does not print the key. The command unsets `POSTPLAN_API_KEY` for `whoami`. When that variable is set, `whoami` checks the variable instead of the file. Before the grant above is on the binding, the apply fails with a permission error for `kv/workspace/postplan`, leaves the installed file as it was, and stops before `whoami`.

Tests: `python3 -m unittest tests.test_postplan`.
