# Revyl

[Revyl](https://revyl.com) starts disposable Macs. Each is a new copy of an image that already has Xcode, Node and many Homebrew packages, so a check there does not show that a program works without them. Its CLI is installed to `~/.revyl/bin/revyl` by the vendor script in the [tool manifest](tools.md). `REVYL_NO_MODIFY_PATH` keeps the script from editing rc files or linking the binary over the wrapper. The script checks the binary against Revyl's checksums, and changes with each release, so the entry sets no `sha256`. Upgrade with `revyl upgrade`.

## API key

`~/.local/bin/revyl` (`dot_local/bin/executable_revyl`) is a wrapper. It reads the API key from OpenBao on each call and runs the real binary with it as `REVYL_API_KEY`, so the key is never in a config file and a rotation applies to the next call. A `REVYL_API_KEY` already in the environment is used as is.

Create the key in the Revyl dashboard under **Settings → API Keys**. It must be a personal key of a member who is not a Viewer: Revyl refuses Macs to an organization key with `forbidden`. Macs also need the Pro plan, and are refused with `computer_not_enabled` without it. Pro has no monthly limit by default, so set one under **Settings → Billing & Usage**.

Store the key on the OpenBao server, in the `wyrwood` namespace (see [vault.md](vault.md)):

```bash
read -rsp 'Revyl API key: ' key; echo
printf %s "$key" | bao kv put -namespace=wyrwood kv/workspace/revyl api_key=-
unset key
```

Every workspace binding that uses Macs must select a Wyrwood policy with:

```hcl
path "kv/data/workspace/revyl" {
  capabilities = ["read"]
}
```

## Ledger

The wrapper keeps the thread's [ledger](ledger.md) (`LEDGER_DB`, else `T3CODE_THREAD_ID`) up to date:

- Before `revyl computer create`, it chooses the Mac's ID, unless `--id` gives one, and acquires `revyl:computer/<id>` with the cleanup `revyl computer stop <id>`. A create that is cut off still leaves a record. When create fails, it releases the record only if Revyl says that Mac does not exist.
- After a successful `revyl computer stop`, it releases the Mac from whichever ledger holds it.
- A persistent Mac (`--persistent`, `--from-snapshot`) keeps a disk after it stops, so the wrapper records nothing and says how to record it.
- Outside a thread, with no `LEDGER_DB`, it warns and records nothing. A ledger failure only warns: revyl's exit status is always its own.

Run `python3 -m unittest tests.test_revyl` to exercise the wrapper with a fake `bao`, `ledger` and `revyl`.
