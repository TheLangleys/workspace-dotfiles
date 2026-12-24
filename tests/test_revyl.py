"""Exercise the revyl wrapper with a fake bao, ledger and revyl binary, without OpenBao or network access."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
WRAPPER = REPO / "dot_local/bin/executable_revyl"
MAC = "11111111-1111-4111-8111-111111111111"
FAKE_BAO = r'''#!/usr/bin/env python3
import os
import sys

if os.environ.get("REVYL_TEST_DENY"):
    sys.exit(2)
assert sys.argv[1:] == ["kv", "get", "-field=api_key", "kv/workspace/revyl"], sys.argv
sys.stdout.write(os.environ.get("REVYL_TEST_KEY", "key_from_bao"))
'''
# Prints what the real revyl would see. `computer get` answers as Revyl does for a Mac that does not exist.
FAKE_REVYL = r'''#!/usr/bin/env python3
import json
import os
import sys

if sys.argv[1:3] == ["computer", "get"]:
    if os.environ.get("REVYL_TEST_MAC_EXISTS"):
        print(json.dumps({"state": "starting"}))
        sys.exit(0)
    print('{"error":"computer request refused: inaccessible","error_code":"inaccessible"}')
    sys.exit(1)
print(json.dumps({"args": sys.argv[1:], "key": os.environ.get("REVYL_API_KEY")}))
sys.exit(int(os.environ.get("REVYL_TEST_RC", "0")))
'''
FAKE_LEDGER = r'''#!/usr/bin/env python3
import json
import os
import sys

with open(os.environ["LEDGER_TEST_CALLS"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
sys.exit(int(os.environ.get("LEDGER_TEST_RC", "0")))
'''


class RevylWrapperTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="revyl-wrapper-test-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.real = root / "home/.revyl/bin/revyl"
        self.ledger_calls = root / "ledger-calls"
        for path, text in ((self.real, FAKE_REVYL), (root / "bin/bao", FAKE_BAO), (root / "bin/ledger", FAKE_LEDGER)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755)
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("REVYL_", "LEDGER_", "T3CODE_"))}
        self.env.update(HOME=str(root / "home"), PATH=f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                        LEDGER_TEST_CALLS=str(self.ledger_calls))

    def run_wrapper(self, *args, **settings):
        self.ledger_calls.write_text("")
        result = subprocess.run(["bash", str(WRAPPER), *args], env={**self.env, **settings},
                                text=True, capture_output=True, timeout=10)
        return result, [json.loads(line) for line in self.ledger_calls.read_text().splitlines()]

    def test_passes_the_key_from_bao_and_the_arguments(self):
        result, ledger = self.run_wrapper("computer", "exec", MAC, "--", "echo", "two words", T3CODE_THREAD_ID="thr")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         {"args": ["computer", "exec", MAC, "--", "echo", "two words"], "key": "key_from_bao"})
        self.assertEqual(ledger, [])

    def test_a_key_already_set_is_used_without_bao(self):
        result, _ = self.run_wrapper("version", REVYL_API_KEY="key_from_caller", REVYL_TEST_DENY="1")
        self.assertEqual(json.loads(result.stdout)["key"], "key_from_caller")

    def test_denied_or_empty_key_or_missing_binary_fails_without_running_revyl(self):
        for settings, message in (({"REVYL_TEST_DENY": "1"}, "Cannot read api_key from kv/workspace/revyl"),
                                  ({"REVYL_TEST_KEY": ""}, "kv/workspace/revyl has an empty api_key")):
            with self.subTest(message=message):
                result, _ = self.run_wrapper("version", **settings)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertIn(message, result.stderr)
        self.real.unlink()
        result, _ = self.run_wrapper("version")
        self.assertEqual(result.returncode, 1)
        self.assertIn("is not installed; run chezmoi apply", result.stderr)

    def test_create_records_the_mac_under_the_id_it_passes_to_revyl(self):
        result, ledger = self.run_wrapper("computer", "create", "--wait", T3CODE_THREAD_ID="thr")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = json.loads(result.stdout)["args"]
        self.assertEqual(args[:-1], ["computer", "create", "--wait", "--id"])
        self.assertEqual(ledger, [["--db", "thr", "acquire", f"revyl:computer/{args[-1]}", "--replace",
                                   "--cleanup", f"revyl computer stop {args[-1]}"]])

    def test_create_keeps_the_callers_id_and_ledger(self):
        for given in (["--id", MAC], [f"--id={MAC}"]):
            with self.subTest(given=given):
                result, ledger = self.run_wrapper("computer", "create", *given, T3CODE_THREAD_ID="thr", LEDGER_DB="task-9")
                self.assertEqual(json.loads(result.stdout)["args"], ["computer", "create", *given])
                self.assertEqual(ledger[0][:4], ["--db", "task-9", "acquire", f"revyl:computer/{MAC}"])

    def test_a_failed_create_is_forgotten_only_when_no_mac_exists(self):
        for exists, released in (("", True), ("1", False)):
            with self.subTest(exists=exists):
                result, ledger = self.run_wrapper("computer", "create", "--id", MAC, T3CODE_THREAD_ID="thr",
                                                  REVYL_TEST_RC="124", REVYL_TEST_MAC_EXISTS=exists)
                self.assertEqual(result.returncode, 124)
                self.assertEqual(["--db", "thr", "release", f"revyl:computer/{MAC}"] in ledger, released)

    def test_create_without_a_ledger_or_for_a_persistent_mac_warns(self):
        for args, settings, message in (([], {}, "record the Mac yourself"),
                                        (["--persistent"], {"T3CODE_THREAD_ID": "thr"}, "revyl computer delete")):
            with self.subTest(args=args):
                result, ledger = self.run_wrapper("computer", "create", *args, **settings)
                self.assertEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(ledger, [])

    def test_a_ledger_failure_does_not_fail_revyl(self):
        result, _ = self.run_wrapper("computer", "create", T3CODE_THREAD_ID="thr", LEDGER_TEST_RC="2")
        self.assertEqual(result.returncode, 0)
        self.assertIn("could not record revyl:computer/", result.stderr)

    def test_stop_releases_the_mac_only_when_it_succeeds(self):
        result, ledger = self.run_wrapper("computer", "stop", MAC)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ledger, [["release", "--missing-ok", "--all-dbs", f"revyl:computer/{MAC}"]])
        result, ledger = self.run_wrapper("computer", "stop", MAC, REVYL_TEST_RC="3")
        self.assertEqual((result.returncode, ledger), (3, []))


if __name__ == "__main__":
    unittest.main()
