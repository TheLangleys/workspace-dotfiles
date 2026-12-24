# windows-run

`windows-run` (`dot_local/bin/executable_windows-run`) runs one command on a new Windows Server 2025 machine, prints its output, deletes the machine and exits with the command's exit code. The machine is a [Modal Windows Sandbox](https://modal.com/docs/guide/sandbox-windows), which is in beta.

```bash
windows-run -- cmd /c ver
windows-run --push . -- powershell -NoProfile -ExecutionPolicy Bypass -File check.ps1
```

- **`--push DIR`** copies a directory to `C:\work`, where the command runs. In a Git checkout it copies the files Git tracks or does not ignore, without Git metadata. It leaves out a link to a file outside the directory.
- **`--timeout SECS`** limits the command, 600 by default. A command that runs out of time exits 124.
- **`--memory MIB`** sets the machine's memory, 4096 by default.
- **Exit code.** Windows exit codes are 32 bits and a shell keeps 8. A code outside 0 to 255 becomes 1, and the last line on standard error gives the original.

It exists because `modal shell`, Modal's own command for this, exits 0 when the Windows command fails and cannot copy files to a Windows machine.

The machine is deleted when the command ends, fails or is interrupted. If `windows-run` is killed outright, or whatever reads its output stops reading, Modal deletes the machine five minutes after `--timeout` would have passed. Nothing is left to clean up, so nothing is recorded in the [ledger](ledger.md).

`uv` installs the pinned `modal` package the first time the command runs.

## Token

The command reads the Modal token from OpenBao on each call. A `MODAL_TOKEN_ID` or `MODAL_TOKEN_SECRET` already in the environment is used as is.

Set the workspace budget in the Modal dashboard, under **Settings → Usage & Billing**, to the plan's free monthly credit, and leave the spend limit beside it at its default, which is the budget less the credit, so $0. Modal then stops work that the credit does not cover.

Create a service user in the Modal dashboard under **Settings → Service users**, and give it Contributor on the environment. Store its token on the OpenBao server, in the `wyrwood` namespace (see [vault.md](vault.md)):

```bash
read -rp 'Modal token ID: ' id
read -rsp 'Modal token secret: ' key; echo
printf %s "$key" | bao kv put -namespace=wyrwood kv/workspace/modal token_id="$id" token_secret=-
unset key id
```

Every workspace binding that uses Windows machines must select a Wyrwood policy with:

```hcl
path "kv/data/workspace/modal" {
  capabilities = ["read"]
}
```

Run `python3 -m unittest tests.test_windows_run` to exercise the command with a fake `bao` and a fake `modal`.
