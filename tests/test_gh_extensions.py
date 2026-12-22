"""run_after_gh-extensions.sh installs gh extensions as the workspace organisation's App.

The token extension takes the installation owner from GH_REPO before GH_OWNER, so the GH_REPO the script
sets must be in the workspace's organisation: on a fork its Apps are installed only there. A fake gh stands
in for the shim and the extension: it resolves the owner the way the extension does and fails, as the
extension does, for an owner the App is not installed on. Nothing here reaches GitHub or OpenBao.
"""

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "run_after_gh-extensions.sh.tmpl"
EXTENSIONS = ("gh-download", "gh-poi", "gh-pr-artifact", "gh-pr-review", "gh-stack")

# Owner as gh-vault-agent-app-token 0.4.1 resolves it: GH_REPO's owner, then GH_OWNER (identity.ResolveTarget)
FAKE_GH = r"""#!/bin/sh
owner=""
case "${GH_REPO:-}" in */*) owner="${GH_REPO%%/*}" ;; esac
[ -n "$owner" ] || owner="${GH_OWNER:-}"
if [ "$owner" != "$FORK_ORG" ]; then
  echo "gh vault-agent-app-token: $GH_LOGIN is not installed on '$owner'" >&2
  exit 2
fi
dir="${XDG_DATA_HOME:-$HOME/.local/share}/gh/extensions"
flock --shared --nonblock --conflict-exit-code 42 "$dir" true
if [ "$?" != 42 ]; then
  echo "gh extensions directory is not exclusively locked" >&2
  exit 3
fi
printf '%s owner=%s\n' "$*" "$owner" >> "$FAKE_GH_LOG"
if [ "$1 $2" = "extension install" ]; then
  mkdir -p "$dir/${3#*/}"
fi
"""


@unittest.skipUnless(shutil.which("chezmoi"), "chezmoi is not installed")
class GhExtensionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gh-extensions-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        (self.home / ".local/bin").mkdir(parents=True)
        # Empty: a fresh workspace has none of the extensions
        (self.home / ".local/share/gh/extensions").mkdir(parents=True)
        gh = self.home / ".local/bin/gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.log = self.root / "log"
        self.workspace = self.root / "workspace.yml"

    def render(self, **env):
        data = {"gh_app_token": {"config": str(self.root / "none"), "workspace_config": str(self.workspace)}}
        base = {k: v for k, v in os.environ.items() if k != "ORG"}
        result = subprocess.run(
            ["chezmoi", "--source", str(REPO), "--override-data", json.dumps(data), "execute-template"],
            input=SCRIPT.read_text(), env={**base, "HOME": str(self.root), **env},
            text=True, capture_output=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        script = self.root / "gh-extensions.sh"
        script.write_text(result.stdout)
        return script

    def run_script(self, script, **extra):
        # As workspace-ansible's "Apply dotfiles" runs it on a fork: the automation App, the fork as owner
        base = {k: v for k, v in os.environ.items() if k not in ("GH_REPO", "GH_OWNER", "GH_LOGIN")}
        env = {**base, "HOME": str(self.home), "FAKE_GH_LOG": str(self.log), "FORK_ORG": "acme",
               "GH_LOGIN": "acme-automation[bot]", "GH_OWNER": "acme", **extra}
        return subprocess.run(["bash", str(script)], env=env, text=True, capture_output=True, timeout=60)

    def installs(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_a_fresh_fork_installs_every_extension_as_its_own_app(self):
        self.workspace.write_text("org: acme\nupstream_org: wyrd-company\n")
        result = self.run_script(self.render())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.installs(),
            [f"extension install {ext} owner=acme" for ext in
             ("yuler/gh-download", "seachicken/gh-poi", "github/gh-pr-artifact", "agynio/gh-pr-review", "github/gh-stack")],
        )

    def test_locks_the_extensions_directory_under_xdg_data_home(self):
        data_home = self.root / "custom data"
        result = self.run_script(self.render(ORG="acme"), XDG_DATA_HOME=str(data_home))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((data_home / "gh/extensions/gh-download").is_dir())
        self.assertEqual(len(self.installs()), len(EXTENSIONS))

    def test_an_inherited_GH_REPO_in_another_organisation_is_replaced(self):
        self.workspace.write_text("org: acme\nupstream_org: wyrd-company\n")
        result = self.run_script(self.render(), GH_REPO="wyrd-company/workspace-dotfiles")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installs()[0], "extension install yuler/gh-download owner=acme")
        self.assertEqual(len(self.installs()), len(EXTENSIONS))

    def test_without_the_workspace_options_org_comes_from_ORG(self):
        script = self.render(ORG="acme")
        self.assertIn('export GH_REPO="acme/workspace-dotfiles"', script.read_text())
        result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.installs()), len(EXTENSIONS))

    def test_without_any_organisation_it_names_no_repository(self):
        script = self.render()
        self.assertNotIn("export GH_REPO", script.read_text())
        self.assertNotIn("wyrd-company", script.read_text())
        result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.installs()), len(EXTENSIONS))


if __name__ == "__main__":
    unittest.main()
