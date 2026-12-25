"""Render the keyring's setup and run it with a fake OpenBao and a fake keyring. See docs/keyring.md."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
CONFIG = REPO / "dot_config/vault-keyring/config.yml.tmpl"
SETUP = REPO / "run_after_vault-keyring.sh.tmpl"
OPERATORS = [{"handle": "ada", "name": "Ada"}, {"handle": "grace", "name": "Grace", "github_login": "GraceH"}]

# Lists a store that holds a login, and answers "No value found" for a granted and empty one and 403 elsewhere
FAKE_BAO = """#!/bin/sh
for path in $SIGNED_IN; do [ "$4" = "keyrings/$path" ] && { echo Keys; exit 0; }; done
for path in $GRANTED; do [ "$4" = "keyrings/$path" ] && { echo "No value found at kv/metadata/$4" >&2; exit 2; }; done
echo "Code: 403. Errors: permission denied" >&2
exit 2
"""
FAKE_KEYRING = """#!/bin/sh
echo "$*" >>"$KEYRING_LOG"
echo "$DBUS_SESSION_BUS_ADDRESS" >"$KEYRING_LOG.bus"
exit "${KEYRING_EXIT:-0}"
"""


@unittest.skipUnless(shutil.which("chezmoi") and shutil.which("yq"), "chezmoi and yq are needed")
class KeyringTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="keyring-test-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.hosts = self.home / ".config/gh/hosts.yml"
        self.log = self.home / "keyring.log"
        bindir = self.home / "bin"
        bindir.mkdir()
        for name, text in (("bao", FAKE_BAO), ("vault-keyring", FAKE_KEYRING)):
            (bindir / name).write_text(text)
            (bindir / name).chmod(0o755)
        self.env = {key: value for key, value in os.environ.items() if key != "GH_CONFIG_DIR"}
        self.env.update(HOME=str(self.home), PATH=f"{bindir}:{os.environ['PATH']}", KEYRING_LOG=str(self.log))

    def render(self, template, name="sample"):
        """The template for a workspace with this name, whatever this machine is."""
        workspace = self.home / "workspace.yml"
        workspace.write_text(f"workspace: {name}\n")
        config = self.home / "chezmoi.json"
        config.write_text(json.dumps({"data": {"operators": OPERATORS}}))
        text = template.read_text()
        self.assertIn('"/etc/workspace/config.yml"', text)
        return subprocess.run(
            ["chezmoi", "--config", str(config), "--source", str(REPO), "execute-template"],
            input=text.replace("/etc/workspace/config.yml", str(workspace)),
            env=self.env, text=True, capture_output=True, check=True,
        ).stdout

    def apply(self, *granted, signed_in=(), **env):
        return subprocess.run(
            ["bash"], input=self.render(SETUP),
            env={**self.env, "GRANTED": " ".join(granted), "SIGNED_IN": " ".join(signed_in), **env},
            text=True, capture_output=True, check=True,
        )

    def accounts(self):
        return json.loads(subprocess.check_output(["yq", "-o=json", ".", str(self.hosts)], text=True))

    def test_the_configuration_names_the_workspace_and_each_operator_s_github_account(self):
        path = self.home / "config.yml"
        path.write_text(self.render(CONFIG))
        config = json.loads(subprocess.check_output(["yq", "-o=json", ".", str(path)], text=True))
        self.assertEqual(config["private"], {"mount": "kv", "path": "keyrings/machines/sample"})
        self.assertEqual(
            [(store["path"], store["match"]) for store in config["shared"]],
            [
                ("keyrings/people/ada", [{"service": "gh:_refreshable:*", "username": "ada"}]),
                ("keyrings/people/grace", [{"service": "gh:_refreshable:*", "username": "GraceH"}]),
            ],
        )

    def test_a_workspace_can_have_a_number_for_a_name(self):
        self.assertIn('"keyrings/machines/123"', self.render(CONFIG, name="123"))
        self.assertIn("granted machines/123", self.render(SETUP, name="123").replace("'", ""))

    def test_nothing_is_set_up_without_the_workspace_s_own_store(self):
        result = self.apply("people/ada")
        self.assertIn("403", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertFalse(self.hosts.exists())

    def test_the_workspace_s_bus_is_used_where_the_environment_names_none(self):
        """The automatic update gives an apply only the variables that its workflow lists."""
        bus = self.log.with_name("keyring.log.bus")
        self.env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        self.apply("machines/sample")
        self.assertEqual(bus.read_text(), "unix:path=/run/dbus-session/bus\n")
        self.apply("machines/sample", DBUS_SESSION_BUS_ADDRESS="unix:path=/other")
        self.assertEqual(bus.read_text(), "unix:path=/other\n")

    def test_an_operator_who_is_not_signed_in_is_not_made_the_active_account(self):
        """gh cannot switch away from an active account without a login."""
        self.apply("machines/sample", "people/ada")
        self.assertFalse(self.hosts.exists())
        self.apply("machines/sample", "people/ada", signed_in=["people/grace"])
        self.assertEqual(self.accounts(), {"github.com": {"users": {"GraceH": None}, "user": "GraceH"}})

    def test_only_the_operators_whose_store_is_granted_are_named(self):
        self.apply("machines/sample", signed_in=["people/grace"])
        self.assertEqual(self.log.read_text(), "register\n")
        self.assertEqual(self.accounts(), {"github.com": {"users": {"GraceH": None}, "user": "GraceH"}})
        self.assertEqual(self.hosts.stat().st_mode & 0o777, 0o600)

    def test_an_apply_keeps_the_accounts_and_the_active_one(self):
        self.hosts.parent.mkdir(parents=True)
        self.hosts.write_text("github.com:\n    user: other\n    users:\n        other:\n            oauth_token: kept\n        ada:\n            git_protocol: ssh\n")
        self.apply("machines/sample", signed_in=["people/ada", "people/grace"])
        once = self.hosts.read_text()
        self.assertEqual(
            self.accounts(),
            {"github.com": {"user": "other", "users": {"other": {"oauth_token": "kept"}, "ada": {"git_protocol": "ssh"}, "GraceH": None}}},
        )
        self.apply("machines/sample", signed_in=["people/ada", "people/grace"])
        self.assertEqual(self.hosts.read_text(), once)

    def test_a_keyring_that_cannot_register_does_not_fail_the_apply_and_is_tried_again(self):
        """`register` can fail after it wrote its service file, so that file does not show that it worked."""
        service = self.home / ".local/share/dbus-1/services/org.freedesktop.secrets.service"
        service.parent.mkdir(parents=True)
        service.touch()
        self.apply("machines/sample", signed_in=["people/ada"], KEYRING_EXIT="1")
        self.assertFalse(self.hosts.exists())
        self.apply("machines/sample", signed_in=["people/ada"])
        self.assertEqual(self.log.read_text(), "register\nregister\n")
        self.assertTrue(self.hosts.exists())


if __name__ == "__main__":
    unittest.main()
