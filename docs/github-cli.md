# GitHub CLI

## Select the GitHub App installation

The workspace `gh` shim uses GitHub App installation tokens for agent calls.

- `gh --as-user <command>` runs one command as a person instead. In a T3 thread that is the operator the thread works for, and elsewhere it is `gh`'s active account. See [Keyring](keyring.md).
- Outside a repository it stops with `can't determine target org`, on purpose: run it from a repository, pass a GitHub repository, issue, pull request, or artifact URL, or name one with `--repo <owner>/<repo>`. `gh api` has no `--repo`, so set `GH_REPO=<owner>/<repo>` instead. Do not set `GH_OWNER` or log in another way to get around it. `gh api /app` returns 401 because these are installation tokens, not App JWTs.
