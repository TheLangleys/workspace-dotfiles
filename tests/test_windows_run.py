"""Exercise windows-run with a fake bao and a fake modal package, without OpenBao or network access."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest


COMMAND = Path(__file__).resolve().parents[1] / "dot_local/bin/executable_windows-run"
FAKE_BAO = r'''#!/usr/bin/env python3
import os
import sys

if os.environ.get("TEST_DENY"):
    sys.exit(2)
sys.stdout.write({"-field=token_id": "ak-bao", "-field=token_secret": "as-bao"}[sys.argv[3]])
'''
# Records what windows-run asks Modal for, one JSON line per call.
FAKE_MODAL = r'''
import io
import json
import os
import time
import zipfile


def log(*event):
    with open(os.environ["TEST_CALLS"], "a") as calls:
        calls.write(json.dumps(event) + "\n")


class Process:
    def __init__(self, code, out="", err="", wait=0):
        self.code, self.wait_for, self.stdout, self.stderr = code, wait, out, io.StringIO(err)

    def wait(self):
        time.sleep(self.wait_for)
        return self.code


def late(text):
    time.sleep(float(os.environ.get("TEST_LATE_OUTPUT", "0")))
    yield text


class Filesystem:
    def make_directory(self, path):
        log("mkdir", path)

    def copy_from_local(self, source, target):
        log("copy", sorted(zipfile.ZipFile(source).namelist()), target)


class Machine:
    object_id = "sb-1"
    filesystem = Filesystem()

    def exec(self, *command, **options):
        log("exec", command, options)
        if command[0] == "tar":
            return Process(int(os.environ.get("TEST_TAR", "0")), err="bad archive")
        return Process(int(os.environ.get("TEST_CODE", "0")), late("out\n"), "err\n",
                       float(os.environ.get("TEST_WAIT", "0")))

    def terminate(self, wait):
        log("terminate", wait)


class App:
    lookup = staticmethod(lambda name, create_if_missing: name)


class Image:
    from_name = staticmethod(lambda name: name)


class Sandbox:
    @staticmethod
    def create(**options):
        log("create", options, os.environ["MODAL_TOKEN_ID"], os.environ["MODAL_TOKEN_SECRET"])
        return Machine()
'''


class WindowsRunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="windows-run-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "bin").mkdir()
        (self.root / "bin/bao").write_text(FAKE_BAO)
        (self.root / "bin/bao").chmod(0o755)
        (self.root / "modal.py").write_text(FAKE_MODAL)
        self.calls = self.root / "calls"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("MODAL_", "TEST_", "GIT_"))}
        self.env.update(PATH=f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}", PYTHONPATH=str(self.root),
                        TEST_CALLS=str(self.calls))

    def run_command(self, *args, **settings):
        self.calls.write_text("")
        result = subprocess.run([sys.executable, str(COMMAND), *args], env={**self.env, **settings},
                                text=True, capture_output=True, timeout=20)
        return result, self.events()

    def events(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_runs_the_command_and_deletes_the_machine(self):
        result, events = self.run_command("--timeout", "60", "--memory", "8192", "--", "app.exe", "--flag", "two words")
        self.assertEqual((result.returncode, result.stdout), (0, "out\n"), result.stderr)
        self.assertIn("err\n", result.stderr)
        self.assertEqual(events, [
            ["create", {"app": "windows-run", "image": "modal/base/windows-server:latest", "memory": 8192, "timeout": 360},
             "ak-bao", "as-bao"],
            ["mkdir", "C:/work"],
            ["exec", ["app.exe", "--flag", "two words"], {"workdir": "C:\\work", "timeout": 60}],
            ["terminate", True],
        ])

    def test_a_failure_is_never_reported_as_success(self):
        for code, expected in (("5", 5), ("256", 1), ("-1073741515", 1), ("-1", 1)):
            with self.subTest(code=code):
                result, events = self.run_command("--", "app.exe", TEST_CODE=code)
                self.assertEqual(result.returncode, expected)
                self.assertIn(f"exit code {code}\n", result.stderr)
                self.assertEqual(events[-1], ["terminate", True])

    def test_a_command_stopped_at_its_timeout_exits_124(self):
        result, _ = self.run_command("--timeout", "1", "--", "app.exe", TEST_CODE="-1", TEST_WAIT="1.1")
        self.assertEqual(result.returncode, 124)
        self.assertIn("did not finish within 1s", result.stderr)

    def test_an_exit_of_minus_one_is_not_a_timeout_when_output_arrives_late(self):
        result, _ = self.run_command("--timeout", "1", "--", "app.exe", TEST_CODE="-1", TEST_LATE_OUTPUT="1.2")
        self.assertEqual((result.returncode, result.stdout), (1, "out\n"))
        self.assertIn("exit code -1\n", result.stderr)

    def test_push_sends_what_git_tracks_or_does_not_ignore(self):
        source = self.root / "source"
        (source / "sub").mkdir(parents=True)
        for name in (".gitignore", "tracked", "sub/new", "secret"):
            (source / name).write_text("secret\n")
        result, events = self.run_command("--push", str(source), "--", "app.exe")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events[2], ["copy", [".gitignore", "secret", "sub/new", "tracked"], "C:/push.zip"])
        for command in (["init", "-q"], ["add", "tracked"]):
            subprocess.run(["git", "-C", str(source), *command], check=True, env=self.env)
        _, events = self.run_command("--push", str(source), "--", "app.exe")
        self.assertEqual(events[2], ["copy", [".gitignore", "sub/new", "tracked"], "C:/push.zip"])

    def test_push_leaves_out_a_link_to_a_file_outside_the_directory(self):
        source = self.root / "source"
        source.mkdir()
        (source / "real").write_text("in")
        (source / "inside").symlink_to("real")
        (source / "outside").symlink_to(self.root / "modal.py")
        _, events = self.run_command("--push", str(source), "--", "app.exe")
        self.assertEqual(events[2], ["copy", ["inside", "real"], "C:/push.zip"])

    def test_a_failed_push_stops_before_the_command_and_deletes_the_machine(self):
        result, events = self.run_command("--push", str(self.root / "bin"), "--", "app.exe", TEST_TAR="1")
        self.assertEqual(result.returncode, 2)
        self.assertIn("bad archive", result.stderr)
        self.assertEqual([event[0] for event in events], ["create", "mkdir", "copy", "exec", "terminate"])

    def test_no_key_or_no_command_creates_no_machine(self):
        for args, settings, message in ((["--", "app.exe"], {"TEST_DENY": "1"}, "cannot read token_id from kv/workspace/modal"),
                                        ([], {}, "no command given")):
            with self.subTest(message=message):
                result, events = self.run_command(*args, **settings)
                self.assertEqual((result.returncode, events), (2, []))
                self.assertIn(message, result.stderr)

    def test_sigterm_deletes_the_machine(self):
        self.calls.write_text("")
        process = subprocess.Popen([sys.executable, str(COMMAND), "--", "app.exe"], env={**self.env, "TEST_WAIT": "15"},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 10
        while not any(event[0] == "exec" for event in self.events()) and time.monotonic() < deadline:
            time.sleep(0.05)
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(10), 143)
        self.assertEqual(self.events()[-1], ["terminate", True])


if __name__ == "__main__":
    unittest.main()
