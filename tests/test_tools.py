"""Validate the tools manifest and exercise its rendered targets in a scratch home."""

import ast
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest

from jsonschema import Draft202012Validator, ValidationError


REPO = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((REPO / ".chezmoitemplates/tools.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
TARGETS = (".Brewfile", ".npm-packages", ".config/python/global-requirements.txt")


class ToolsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="tools-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.config = self.root / "chezmoi.yaml"
        self.config.write_text("safe: false\n")
        self.log = self.root / "calls"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "TOOLS_TEST_LOG": str(self.log),
            "NPM_CONFIG_PREFIX": str(self.home / ".npm-global"),
            "UV_TOOL_DIR": str(self.home / ".local/share/uv/tools"),
        }
        self.command = [
            "chezmoi", "--source", str(REPO), "--destination", str(self.home), "--config", str(self.config),
            "--persistent-state", str(self.root / "state.boltdb"), "--cache", str(self.root / "cache"),
        ]

    def chezmoi(self, *args, manifest=None, check=True):
        command = self.command.copy()
        if manifest is not None:
            command += ["--override-data", json.dumps(manifest)]
        result = subprocess.run(command + list(args), text=True, capture_output=True, timeout=30, env=self.env)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def manifest(self):
        return json.loads(self.chezmoi(
            "execute-template", '{{ include ".chezmoidata/tools.yml" | fromYaml | toJson }}',
        ).stdout)

    def render(self, source, manifest=None):
        return self.chezmoi("execute-template", "--file", str(REPO / source), manifest=manifest).stdout

    def cat(self, target, manifest=None):
        return self.chezmoi("cat", str(self.home / target), manifest=manifest).stdout

    @staticmethod
    def installs(manifest, mechanism):
        return [
            (tool["name"], tool["install"][mechanism])
            for tool in manifest["tools"] if mechanism in tool.get("install", {})
        ]

    def assert_unique(self, values):
        self.assertEqual([value for value, count in Counter(values).items() if count > 1], [])

    def test_repository_manifest_validates_against_schema(self):
        Draft202012Validator.check_schema(SCHEMA)
        manifest = self.manifest()
        VALIDATOR.validate(manifest)
        self.assert_unique(tool["name"] for tool in manifest["tools"])
        self.assert_unique(tap["name"] for tap in manifest["brew_taps"])
        self.assert_unique(path for tool in manifest["tools"] for path in tool.get("files", []))
        for mechanism, field in (("brew", "formula"), ("npm", "package"), ("pip", "requirement"),
                                 ("script", "bin"), ("gh_extension", "repository")):
            with self.subTest(mechanism=mechanism):
                self.assert_unique(settings[field] for _, settings in self.installs(manifest, mechanism))

    def test_invalid_install_is_rejected(self):
        cases = (
            ({"npn": {"package": "example"}}, "Additional properties", "unknown install mechanism"),
            ({"brew": {"package": "example"}}, "'formula' is a required property", 'brew install requires "formula"'),
            ({"npm": "example"}, "is not of type 'object'", "npm install settings must be a map"),
            ({"brew": {"formula": "example"}, "pip": {"requirement": "example"}},
             "has too many properties", "must declare exactly one install mechanism"),
            ({"npm": {"package": "example", "allow_script": True}}, "Additional properties", "unknown npm install field"),
        )
        for install, validation_error, render_error in cases:
            with self.subTest(install=install):
                manifest = {
                    "brew_taps": [],
                    "tools": [{"name": "example", "description": "Test a rejected install", "install": install}],
                }
                with self.assertRaises(ValidationError) as raised:
                    VALIDATOR.validate(manifest)
                self.assertIn(validation_error, raised.exception.message)
                self.assertEqual(list(raised.exception.absolute_path)[:3], ["tools", 0, "install"])
                result = self.chezmoi("managed", manifest=manifest, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(render_error, result.stderr)

    def test_managed_package_files_match_manifest_in_order(self):
        manifest = self.manifest()
        taps = [
            f'tap "{tap["name"]}"' + (", trusted: true" if tap.get("trusted") else "")
            for tap in manifest["brew_taps"]
        ]
        formulas = [f'brew "{brew["formula"]}"' for _, brew in self.installs(manifest, "brew")]
        self.assertEqual(self.cat(".Brewfile").splitlines(), taps + [""] + formulas)
        self.assertEqual(self.cat(".npm-packages").splitlines(),
                         [npm["package"] for _, npm in self.installs(manifest, "npm")])
        self.assertEqual(
            [line for line in self.cat(".config/python/global-requirements.txt").splitlines() if not line.startswith("#")],
            [pip["requirement"] for _, pip in self.installs(manifest, "pip")],
        )

    def test_vendor_script_and_extension_calls_match_manifest(self):
        manifest = self.manifest()
        script = self.render("run_after_install-scripts.sh.tmpl")
        expected = []
        for name, installer in self.installs(manifest, "script"):
            entry = {"name": name, **installer}
            # Go's JSON encoder escapes HTML-sensitive characters before hashing.
            encoded = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            encoded = encoded.translate({ord(char): f"\\u{ord(char):04x}" for char in "<>&\u2028\u2029"})
            stamp = hashlib.sha256(encoded.encode()).hexdigest()
            env = [f"{key}={value}" for key, value in sorted(installer.get("env", {}).items())]
            expected += [
                ("entry_env", env),
                ("entry_sed", installer.get("sed", [])),
                ("entry_args", installer.get("args", [])),
                ("install_script", [name, installer["url"], installer["bin"], installer.get("shell", "sh"),
                                    installer.get("sha256", ""), stamp]),
            ]
        calls = []
        for line in script.splitlines():
            if line.startswith("entry_"):
                key, values = line.split("=", 1)
                calls.append((key, shlex.split(values[1:-1])))
            elif line.startswith("install_script "):
                calls.append(("install_script", shlex.split(line)[1:]))
        self.assertEqual(calls, expected)

        extensions = self.render("run_after_gh-extensions.sh.tmpl").split("extensions=(\n", 1)[1].split("\n)", 1)[0]
        self.assertEqual(shlex.split(extensions),
                         [gh["repository"] for _, gh in self.installs(manifest, "gh_extension")])

    def test_brew_upgrades_use_the_manifest_formula_and_minimum(self):
        manifest = self.manifest()
        script = self.render("run_onchange_after_brew-minimum-versions.sh.tmpl")
        self.assertEqual(
            [shlex.split(line)[1:] for line in script.splitlines() if line.startswith("ensure_minimum_version ")],
            [[name, brew["formula"], brew["minimum_version"]]
             for name, brew in self.installs(manifest, "brew") if "minimum_version" in brew],
        )

    def test_repo_provided_binaries_and_skills_clone_match_manifest(self):
        manifest = self.manifest()
        expected = {path for tool in manifest["tools"] for path in tool.get("files", [])}
        for _, skills in self.installs(manifest, "skills"):
            expected.add(".local/bin/skills")
            source = ast.parse(self.cat(".local/bin/skills"))
            settings = {node.targets[0].id: node.value.value for node in source.body
                        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                        and isinstance(node.value, ast.Constant)}
            self.assertEqual(settings["DEFAULT_ORG"], skills["owner"])
            self.assertEqual(settings["SKILLS_REPOSITORY"], skills["repository"])
        shipped = {".claude/cc"}
        shipped.update(
            f".local/bin/{source.name.removeprefix('executable_').removesuffix('.tmpl')}"
            for source in (REPO / "dot_local/bin").iterdir() if source.is_file()
        )
        self.assertEqual(shipped, expected, "declare each repo-provided binary in .chezmoidata/tools.yml")
        managed = self.chezmoi("managed", "--include", "files").stdout.splitlines()
        self.assertEqual({path for path in managed if path.startswith(".local/bin/") or path == ".claude/cc"}, expected)
        self.assertEqual(tomllib.loads((REPO / ".chezmoiexternal.toml").read_text()), {})

    def test_chezmoi_installs_npm_bootstrap_as_an_executable(self):
        command = self.home / ".local/bin/npm-bootstrap"
        self.chezmoi("apply", "--parent-dirs", str(command))
        result = subprocess.run([str(command), "--help"], text=True, capture_output=True, timeout=10, check=True, env=self.env)
        self.assertIn("Usage: npm-bootstrap", result.stdout)

    def test_workspace_tools_command_lists_the_manifest(self):
        command = self.home / ".local/bin/workspace-tools"
        self.chezmoi("apply", "--parent-dirs", str(command))
        result = subprocess.run([str(command)], text=True, capture_output=True, timeout=10, check=True, env=self.env)
        tools = sorted(self.manifest()["tools"], key=lambda tool: tool["name"])
        self.assertEqual(result.stdout.splitlines(), [f"{tool['name']}\t{tool['description']}" for tool in tools])
        core = (REPO / ".includes/CORE-INSTRUCTIONS.md").read_text()
        self.assertIn("Run `workspace-tools`", core)

    def test_concurrent_npm_install_proceeds_after_lock_holder_fails(self):
        shared = self.root / "shared"
        shared.mkdir()
        first_home = self.home
        second_home = self.root / "second"
        second_home.mkdir()
        for home, package in ((first_home, "first"), (second_home, "second")):
            (home / ".npm-global").symlink_to(shared, target_is_directory=True)
            (home / ".npm-packages").write_text(package + "\n")

        script = self.root / "install.sh"
        script.write_text(self.render("run_onchange_dot_npm-packages.sh.tmpl"))
        real_flock = shutil.which("flock")
        self.assertIsNotNone(real_flock)
        lock = self.bin / "flock"
        lock.write_text(
            "#!/bin/bash\n"
            'if [[ "$HOME" == "$SECOND_HOME" ]]; then\n'
            f"  {shlex.quote(real_flock)} --nonblock \"$@\"\n"
            '  [[ "$?" == 1 ]] || exit 98\n'
            '  touch "$SHARED/waiting"\n'
            "fi\n"
            f'exec {shlex.quote(real_flock)} "$@"\n'
        )
        lock.chmod(0o755)
        npm = self.bin / "npm"
        npm.write_text(
            "#!/bin/bash\n"
            'if [[ "$*" == "prefix -g" ]]; then\n'
            '  printf "%s\\n" "$NPM_CONFIG_PREFIX"\n'
            'elif [[ "${!#}" == first ]]; then\n'
            '  touch "$SHARED/installing"\n'
            '  for ((i = 0; i < 500; i++)); do\n'
            '    if [[ -e "$SHARED/waiting" ]]; then\n'
            '      echo failed >> "$TOOLS_TEST_LOG"\n'
            "      exit 23\n"
            "    fi\n"
            "    sleep 0.02\n"
            "  done\n"
            "  exit 99\n"
            "else\n"
            '  echo "${!#}" >> "$TOOLS_TEST_LOG"\n'
            "fi\n"
        )
        npm.chmod(0o755)

        def start(home):
            env = dict(self.env, HOME=str(home), NPM_CONFIG_PREFIX=str(home / ".npm-global"),
                       SHARED=str(shared), SECOND_HOME=str(second_home))
            process = subprocess.Popen(["bash", str(script)], env=env)
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            return process

        first = start(first_home)
        for _ in range(500):
            if (shared / "installing").exists():
                break
            if first.poll() is not None:
                self.fail(f"first installer exited early with {first.returncode}")
            time.sleep(0.02)
        self.assertTrue((shared / "installing").exists())
        second = start(second_home)
        self.assertEqual(first.wait(timeout=15), 23)
        self.assertEqual(second.wait(timeout=15), 0)
        self.assertEqual(self.log.read_text().splitlines(), ["failed", "second"])

    def test_apply_passes_rendered_lists_and_allow_scripts_to_installers(self):
        for name in ("brew", "npm", "uv"):
            stub = self.bin / name
            stub.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\n"
                'if sys.argv[1:] == ["prefix", "-g"]:\n'
                '    print(os.environ["NPM_CONFIG_PREFIX"])\n'
                "    sys.exit(0)\n"
                'if sys.argv[1:] == ["tool", "dir"]:\n'
                '    print(os.environ["UV_TOOL_DIR"])\n'
                "    sys.exit(0)\n"
                'if sys.argv[1:3] == ["tool", "install"]:\n'
                "    import fcntl\n"
                '    fd = os.open(os.environ["UV_TOOL_DIR"], os.O_RDONLY)\n'
                "    try:\n"
                "        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)\n"
                "    except BlockingIOError:\n"
                "        pass\n"
                "    else:\n"
                '        sys.exit("uv tool directory is not exclusively locked")\n'
                "    finally:\n"
                "        os.close(fd)\n"
                "with open(os.environ['TOOLS_TEST_LOG'], 'a') as log:\n"
                "    print(json.dumps([os.path.basename(sys.argv[0]), *sys.argv[1:]]), file=log)\n"
            )
            stub.chmod(0o755)
        manifest = {
            "brew_taps": [{"name": "example/tools", "trusted": True}],
            "tools": [
                {"name": "brew-tool", "description": "Homebrew test", "install": {"brew": {"formula": "example/tools/probe"}}},
                {"name": "npm-tool", "description": "npm test",
                 "install": {"npm": {"package": "@example/probe@1.2", "allow_scripts": True}}},
                {"name": "pip-tool", "description": "uv test", "install": {"pip": {"requirement": "probe>=2"}}},
            ],
        }
        VALIDATOR.validate(manifest)
        targets = (*TARGETS, ".Brewfile.sh", ".npm-packages.sh", ".pip-packages.sh")
        self.chezmoi("apply", "--parent-dirs", *(str(self.home / name) for name in targets), manifest=manifest)
        self.assertEqual((self.home / ".Brewfile").read_text(), 'tap "example/tools", trusted: true\n\nbrew "example/tools/probe"\n')
        self.assertEqual((self.home / ".npm-packages").read_text(), "@example/probe@1.2\n")
        self.assertTrue((self.home / ".config/python/global-requirements.txt").read_text().endswith("\nprobe>=2\n"))
        self.assertEqual([json.loads(line) for line in self.log.read_text().splitlines()], [
            ["brew", "bundle", "--file", str(self.home / ".Brewfile")],
            ["npm", "install", "-g", "--prefix", self.env["NPM_CONFIG_PREFIX"],
             "--allow-scripts=@example/probe", "@example/probe@1.2"],
            ["uv", "tool", "install", "--force", "probe>=2"],
        ])
        self.log.unlink()
        self.chezmoi("apply", "--parent-dirs", *(str(self.home / name) for name in targets), manifest=manifest)
        self.assertFalse(self.log.exists(), "unchanged lists must not rerun the installers")

        manifest["tools"] = [tool for tool in manifest["tools"] if tool["name"] != "npm-tool"]
        self.chezmoi("apply", "--parent-dirs", *(str(self.home / name) for name in targets), manifest=manifest)
        self.assertEqual((self.home / ".npm-packages").read_text(), "")
        self.assertFalse(self.log.exists(), "removing the last package must leave an empty list for npm-bins")

    def test_a_formula_newer_than_the_last_brew_update_is_installed(self):
        """A formula published today is unknown to brew until an update, which can fail part-way and still refresh the tap."""
        brew = self.bin / "brew"
        brew.write_text(f"""#!/bin/sh
echo "$1" >>{self.log}
case $1 in
  update) touch {self.root}/refreshed; exit 1 ;;
  bundle) test -e {self.root}/refreshed ;;
esac
""")
        brew.chmod(0o755)
        self.chezmoi("apply", "--parent-dirs", str(self.home / ".Brewfile"), str(self.home / ".Brewfile.sh"))
        self.assertEqual(self.log.read_text().split(), ["bundle", "update", "bundle"])


if __name__ == "__main__":
    unittest.main()
