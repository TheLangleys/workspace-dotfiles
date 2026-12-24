"""Exercise npm-bootstrap in a terminal with an offline npm stub."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "dot_local/bin/executable_npm-bootstrap"
PACKAGE = "@example/widget"
REPOSITORY = "example/widget"
NPM_STUB = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import signal
import sys

args = sys.argv[1:]
command = args[0]
root = Path(os.environ["NPM_TEST_ROOT"])
with (root / "calls").open("a") as log:
    print(json.dumps(args), file=log)
if command == "--version":
    print(os.environ.get("NPM_TEST_VERSION", "11.21.3"))
    sys.exit(0)

config = Path(os.environ["NPM_CONFIG_USERCONFIG"])
assert config.parent.parent == root / "tmp", config
assert Path.cwd() == config.parent / "package"
assert os.environ["NPM_CONFIG_REGISTRY"] == "http://127.0.0.1:9/"
assert "npm_config_userconfig" not in os.environ
assert "npm_config_registry" not in os.environ

case = os.environ["NPM_TEST_CASE"]
manifest = root / "published.json"
if command == "login":
    config.write_text("test login only")
elif command == "whoami":
    print("test-user")
elif command == "view":
    if case == "lookup-error":
        sys.exit("npm error code E503")
    if case == "missing" or (case == "new" and not manifest.exists()):
        sys.exit("npm error code E404")
    print(args[1])
elif command == "publish":
    manifest.write_text(Path("package.json").read_text())
    (root / "published.md").write_text(Path("README.md").read_text())
elif command == "trust":
    if case == "existing-publisher":
        sys.exit("npm error: a trusted publisher already exists")
elif command == "logout":
    assert config.read_text() == "test login only"
    if case == "interrupted-logout":
        assert os.isatty(0)
        os.killpg(os.getpgrp(), signal.SIGINT)
else:
    sys.exit(f"Unexpected npm invocation: {args!r}")
"""


class NpmBootstrapTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="npm-bootstrap-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.npmrc = self.home / ".npmrc"
        self.npmrc.write_text("# shared user config\n")
        self.tmp = self.root / "tmp"
        self.tmp.mkdir()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        npm = bin_dir / "npm"
        npm.write_text(NPM_STUB)
        npm.chmod(0o755)
        sleep = bin_dir / "sleep"
        sleep.write_text("#!/bin/sh\nexit 0\n")
        sleep.chmod(0o755)
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "NPM_BOOTSTRAP_REGISTRY": "http://127.0.0.1:9/",
            "npm_config_userconfig": str(self.npmrc),
            "npm_config_registry": "http://127.0.0.1:8/",
            "NPM_TEST_ROOT": str(self.root),
        }

    def run_bootstrap(self, *args, terminal=True, case="new", **env):
        command = [str(SCRIPT), *args]
        if terminal:
            command = ["script", "-qec", shlex.join(command), "/dev/null"]
        return subprocess.run(
            command, env=self.env | {"NPM_TEST_CASE": case} | env, cwd=self.home,
            text=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20,
        )

    def calls(self):
        log = self.root / "calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def assert_clean(self):
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertEqual(self.npmrc.read_text(), "# shared user config\n")

    def test_new_package_is_published_and_trusted(self):
        result = self.run_bootstrap(PACKAGE, REPOSITORY, NPM_TEST_VERSION="11.15.0")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.calls(), [
            ["--version"], ["login"], ["whoami"],
            ["view", PACKAGE, "name", "--prefer-online"],
            ["publish", "--access", "public"],
            ["view", PACKAGE, "name", "--prefer-online"],
            ["trust", "github", PACKAGE, "--file=release.yml", f"--repository={REPOSITORY}", "--allow-publish", "--yes"],
            ["logout"],
        ])
        manifest = json.loads((self.root / "published.json").read_text())
        self.assertEqual(manifest["name"], PACKAGE)
        self.assertEqual(manifest["version"], "0.0.0")
        self.assertEqual(manifest["repository"]["url"], f"git+https://github.com/{REPOSITORY}.git")
        self.assertIn("empty placeholder", (self.root / "published.md").read_text())
        self.assertIn("expires in two days", result.stdout)
        self.assertNotIn("could not sign out", result.stdout)
        self.assert_clean()

    def test_existing_package_is_not_republished(self):
        for case, status in (("existing", 0), ("existing-publisher", 1)):
            with self.subTest(case=case):
                (self.root / "calls").unlink(missing_ok=True)
                result = self.run_bootstrap(PACKAGE, REPOSITORY, "publish.yaml", case=case)
                self.assertEqual(result.returncode, status, result.stdout)
                calls = self.calls()
                self.assertEqual([args[0] for args in calls], ["--version", "login", "whoami", "view", "trust", "logout"])
                self.assertIn("--file=publish.yaml", calls[-2])
                if status:
                    self.assertIn("could not add the trusted publisher", result.stdout)
                    self.assertNotIn("Done.", result.stdout)
                self.assertNotIn("could not sign out", result.stdout)
                self.assert_clean()

    def test_interrupted_sign_out_removes_credentials_and_warns(self):
        result = self.run_bootstrap(PACKAGE, REPOSITORY, case="interrupted-logout")
        self.assertEqual(self.calls()[-1], ["logout"], result.stdout)
        self.assert_clean()
        self.assertIn("could not sign out. The npm login session expires within two hours", result.stdout)

    def test_registry_error_does_not_publish_or_add_publisher(self):
        result = self.run_bootstrap(PACKAGE, REPOSITORY, case="lookup-error")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("E503", result.stdout)
        self.assertEqual([args[0] for args in self.calls()], ["--version", "login", "whoami", "view", "logout"])
        self.assert_clean()

    def test_missing_after_publish_times_out_without_trying_to_add_publisher(self):
        result = self.run_bootstrap(PACKAGE, REPOSITORY, case="missing")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Run this command again when it appears", result.stdout)
        commands = [args[0] for args in self.calls()]
        self.assertEqual(commands.count("publish"), 1)
        self.assertEqual(commands.count("view"), 61)
        self.assertNotIn("trust", commands)
        self.assertEqual(commands[-1], "logout")
        self.assert_clean()

    def test_old_npm_is_rejected_before_login(self):
        for version in ("10.9.0", "11.14.0"):
            with self.subTest(version=version):
                (self.root / "calls").unlink(missing_ok=True)
                result = self.run_bootstrap(PACKAGE, REPOSITORY, NPM_TEST_VERSION=version)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("install npm 11.15.0 or later", result.stdout)
                self.assertEqual(self.calls(), [["--version"]])
                self.assert_clean()

    def test_help_and_invalid_invocations_do_not_contact_npm(self):
        for args, status, message in (
            (("--help",), 0, "Usage: npm-bootstrap"),
            ((), 2, "Usage: npm-bootstrap"),
            ((PACKAGE + "@latest", REPOSITORY), 2, "without a version"),
            ((PACKAGE, f"https://github.com/{REPOSITORY}"), 2, "owner/repository"),
            ((PACKAGE, f"{REPOSITORY}.git"), 2, "owner/repository"),
            ((PACKAGE, REPOSITORY, ".github/workflows/release.yml"), 2, "workflow filename"),
            ((PACKAGE, REPOSITORY), 2, "run this in a terminal"),
        ):
            with self.subTest(args=args):
                result = self.run_bootstrap(*args, terminal=False)
                self.assertEqual(result.returncode, status, result.stdout)
                self.assertIn(message, result.stdout)
        self.assertEqual(self.calls(), [])
        self.assert_clean()
