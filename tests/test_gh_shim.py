"""The gh shim mints an App token for Grok and Antigravity, and leaves other calls alone.

A fake gh records the calls. Nothing here reaches GitHub or OpenBao. Which App each harness maps to is
workspace-ansible's GitHub App map (its tests/github-apps.sh); the link to it is in test_gh_identity.py.
"""

import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
SHIM = REPO / "dot_local/bin/executable_gh"
MARKERS = (
    "GH_LOGIN", "CLAUDECODE", "CODEX_THREAD_ID", "CURSOR_AGENT", "PI_CODING_AGENT",
    "COPILOT_CLI", "ANTIGRAVITY_AGENT", "GROK_AGENT",
)
TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
# The installed token extension, for the no-fallback test
EXTENSION = Path.home() / ".local/share/gh/extensions/gh-vault-agent-app-token/gh-vault-agent-app-token"

# Runs the real extension for `gh vault-agent-app-token`, and records every other call
REAL_EXTENSION_GH = r"""#!/bin/sh
if [ "${1:-}" = vault-agent-app-token ]; then
  shift
  exec "$EXTENSION" "$@"
fi
printf '%s\n' "$*" >> "$FAKE_GH_LOG"
"""

FAKE_GH = r"""#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_GH_LOG"
if [ "${1:-}" = vault-agent-app-token ]; then
  printf 'fake-token'
  exit 0
fi
if [ -n "${GH_TOKEN:-}" ]; then
  printf 'token-set\n' >> "$FAKE_GH_LOG"
else
  printf 'token-unset\n' >> "$FAKE_GH_LOG"
fi
exit 0
"""


class GhShimTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gh-shim-test-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        bindir = root / "bin"
        bindir.mkdir()
        fake = bindir / "gh"
        fake.write_text(FAKE_GH)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.log = root / "log"
        self.env = {key: value for key, value in os.environ.items() if key not in MARKERS + TOKEN_VARS}
        self.env.update(PATH=f"{bindir}:{os.environ['PATH']}", FAKE_GH_LOG=str(self.log))

    def run_shim(self, *args, **markers):
        env = dict(self.env)
        for name, value in markers.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        result = subprocess.run(["bash", str(SHIM), *args], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_grok_and_antigravity_mint_and_a_plain_call_does_not(self):
        for marker in ("GROK_AGENT", "ANTIGRAVITY_AGENT"):
            with self.subTest(marker=marker):
                self.log.unlink(missing_ok=True)
                lines = self.run_shim("api", "user", **{marker: "1"})
                self.assertEqual(lines, ["vault-agent-app-token", "api user", "token-set"])
        self.log.unlink(missing_ok=True)
        lines = self.run_shim("api", "user")
        self.assertEqual(lines, ["api user", "token-unset"])

    def test_an_empty_marker_does_not_mint(self):
        lines = self.run_shim("api", "user", GROK_AGENT="")
        self.assertEqual(lines, ["api user", "token-unset"])

    def test_github_url_argument_selects_repo_and_host_when_repo_flag_is_omitted(self):
        cases = (
            (
                ("pr-artifact", "view", "https://github.com/wyrd-company/skills/pull/199/artifacts/7"),
                "vault-agent-app-token --repo github.com/wyrd-company/skills",
            ),
            (
                ("pr", "view", "https://github.com/wyrd-company/skills/pull/199"),
                "vault-agent-app-token --repo github.com/wyrd-company/skills",
            ),
            (
                ("pr-artifact", "view", "https://acme.ghe.com/octo/project/pull/12/artifacts/7?version=2#top"),
                "vault-agent-app-token --repo acme.ghe.com/octo/project",
            ),
            (
                ("pr-artifact", "view", "--", "https://github.com/wyrd-company/skills/pull/199/artifacts/7"),
                "vault-agent-app-token --repo github.com/wyrd-company/skills",
            ),
        )
        for args, expected_mint in cases:
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                lines = self.run_shim(*args, ANTIGRAVITY_AGENT="1")
                self.assertEqual(lines[0], expected_mint)
                self.assertEqual(lines[-1], "token-set")

    def test_github_com_url_keeps_its_host_and_token_var_when_gh_host_is_set(self):
        self.log.unlink(missing_ok=True)
        lines = self.run_shim(
            "pr-artifact", "view", "https://github.com/wyrd-company/skills/pull/199/artifacts/7",
            ANTIGRAVITY_AGENT="1", GH_HOST="git.acme.test",
        )
        self.assertEqual(lines[0], "vault-agent-app-token --repo github.com/wyrd-company/skills")
        self.assertEqual(lines[-1], "token-set")

    def test_explicit_repo_wins_and_flag_values_are_not_treated_as_target_urls(self):
        self.log.unlink(missing_ok=True)
        lines = self.run_shim(
            "pr-artifact", "view", "-R", "wyrd-company/workspace-dotfiles",
            "https://github.com/other/repo/pull/1/artifacts/2",
            ANTIGRAVITY_AGENT="1",
        )
        self.assertEqual(lines[0], "vault-agent-app-token --repo wyrd-company/workspace-dotfiles")

        for args in (
            ("pr", "create", "--body", "https://github.com/other/repo/pull/1"),
            ("pr", "create", "--body", "See https://github.com/other/repo/pull/1 for details"),
            ("repo", "edit", "--homepage", "https://docs.example.org/projects/my-project"),
            ("repo", "edit", "-h", "https://docs.example.org/projects/my-project"),
            ("repo", "edit", "--description", "https://github.com/other/repo"),
            ("repo", "edit", "-d", "https://github.com/other/repo"),
        ):
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                lines = self.run_shim(*args, ANTIGRAVITY_AGENT="1")
                self.assertEqual(lines[0], "vault-agent-app-token")

        self.log.unlink(missing_ok=True)
        lines = self.run_shim("auth", "status", "-h", "acme.ghe.com", ANTIGRAVITY_AGENT="1")
        self.assertEqual(lines[0], "vault-agent-app-token --hostname acme.ghe.com")


    @unittest.skipUnless(EXTENSION.exists(), "gh-vault-agent-app-token is not installed")
    def test_a_harness_without_an_app_stops_before_any_gh_call(self):
        """The organisation's entry has no grok App: the real extension refuses, and the shim calls nothing."""
        root = Path(self.temp.name)
        fake = root / "bin/gh"
        fake.write_text(REAL_EXTENSION_GH)
        config = root / "config.yml"
        config.write_text("harnesses:\n  claude: forkorg-claude[bot]\napps:\n  forkorg-claude[bot]:\n"
                          "    app_id: 1\n    transit_key: k\n")
        env = dict(self.env, GROK_AGENT="1", EXTENSION=str(EXTENSION), GH_VAULT_APP_TOKEN_CONFIG=str(config),
                   GH_TOKEN="fixture-token-that-must-not-be-used", GH_OWNER="forkorg")
        result = subprocess.run(["bash", str(SHIM), "api", "user"], env=env, capture_output=True, text=True,
                                timeout=60)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("GROK_AGENT is set but no login is mapped for harness 'grok'", result.stderr)
        self.assertFalse(self.log.exists(), "the shim ran gh after the extension refused")


if __name__ == "__main__":
    unittest.main()
