"""Exercise ledger against the real skate, in a temporary store."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


LEDGER = Path(__file__).resolve().parents[1] / "dot_local/bin/executable_ledger"


@unittest.skipUnless(shutil.which("skate") and shutil.which("jq") and shutil.which("flock"),
                     "needs skate, jq and flock")
class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ledger-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("LEDGER_", "T3CODE_"))}
        self.env.update(SKATE_STORE=str(self.root / "kv"), T3CODE_THREAD_ID="thr-1")

    def ledger(self, *args, check=True, **settings):
        result = subprocess.run(["bash", str(LEDGER), *args], env={**self.env, **settings},
                                text=True, capture_output=True, timeout=60)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def records(self, *args):
        return json.loads(self.ledger("list", "--json", *args).stdout)

    def test_acquire_records_the_resource_in_the_thread_ledger(self):
        self.ledger("acquire", "worktree:/w/Repo", "--cleanup", "git worktree remove /w/Repo", "--verify", "test -d /w")
        [record] = self.records()
        self.assertEqual(record["db"], "thr-1")
        self.assertEqual(record["key"], "worktree:/w/Repo")  # Skate lowercases keys; the record keeps the case
        self.assertEqual(record["kind"], "worktree")
        self.assertEqual(record["acquired_by"], "thr-1")
        self.assertEqual(record["cleanup"], "git worktree remove /w/Repo")
        self.assertNotIn("instructions", record)

    def test_acquire_refuses_bad_input_and_duplicates(self):
        for args, message in (
            (["acquire", "nokind", "--cleanup", "x"], "bad key"),
            (["acquire", "a:b c", "--cleanup", "x"], "bad key"),
            (["acquire", "a:b@c", "--cleanup", "x"], "bad key"),
            (["acquire", "a:b"], "needs --cleanup or --instructions"),
        ):
            with self.subTest(args=args):
                result = self.ledger(*args, check=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)
        self.ledger("acquire", "a:b", "--instructions", "one")
        result = self.ledger("acquire", "a:b", "--instructions", "two", check=False)
        self.assertIn("already in ledger thr-1", result.stderr)
        self.ledger("acquire", "a:b", "--instructions", "two", "--replace")
        self.assertEqual(self.records()[0]["instructions"], "two")

    def test_no_ledger_without_a_thread(self):
        result = self.ledger("list", check=False, T3CODE_THREAD_ID="")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no ledger", result.stderr)
        self.ledger("list", T3CODE_THREAD_ID="", LEDGER_DB="task-1")

    def test_handoff_moves_the_resource_and_keeps_its_history(self):
        self.ledger("acquire", "boat:sandbox/sbx_1", "--cleanup", "boat delete --yes sbx_1")
        self.assertEqual(self.ledger("handoff", "--to", "task-7", "boat:sandbox/sbx_1").stdout,
                         "boat:sandbox/sbx_1 -> task-7\n")
        self.assertEqual(self.records(), [])
        [record] = self.records("--all")
        self.assertEqual(record["db"], "task-7")
        self.assertEqual(record["acquired_in"], "thr-1")
        self.assertEqual([(h["from"], h["to"], h["by"]) for h in record["handoffs"]], [("thr-1", "task-7", "thr-1")])
        result = self.ledger("handoff", "--to", "task-8", "boat:sandbox/sbx_1", check=False)
        self.assertIn("not in ledger thr-1", result.stderr)

    def test_acquire_warns_when_another_ledger_holds_the_key(self):
        self.ledger("acquire", "a:b", "--instructions", "x", LEDGER_DB="other")
        self.assertIn("also in ledger other", self.ledger("acquire", "a:b", "--instructions", "x").stderr)

    def test_release(self):
        self.ledger("acquire", "a:b", "--instructions", "x")
        self.ledger("acquire", "a:c", "--instructions", "x", LEDGER_DB="other")
        self.ledger("release", "a:b")
        result = self.ledger("release", "a:b", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not in ledger thr-1", result.stderr)
        self.ledger("release", "--missing-ok", "a:b")
        self.ledger("release", "--all-dbs", "a:c")
        self.assertEqual(self.records("--all"), [])

    def test_clean_runs_cleanups_honours_verify_and_keeps_what_is_left(self):
        present = self.root / "present"
        present.mkdir()
        self.ledger("acquire", "dir:present", "--cleanup", f"rm -r '{present}'", "--verify", f"test -d '{present}'")
        self.ledger("acquire", "dir:gone", "--cleanup", "false", "--verify", "test -d /nonexistent-ledger-test")
        self.ledger("acquire", "dir:unknown", "--cleanup", "true", "--verify", "exit 7")  # unknown: clean up
        self.ledger("acquire", "dir:broken", "--cleanup", "false")
        self.ledger("acquire", "gh:branch/x", "--instructions", "delete branch x")
        dry = self.ledger("clean", "--dry-run")
        self.assertIn("gh:branch/x\tBY HAND: delete branch x", dry.stdout)
        self.assertTrue(present.exists())
        result = self.ledger("clean", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(present.exists())
        self.assertIn("dir:gone: already gone, released", result.stdout)
        self.assertIn("dir:present: cleaned up, released", result.stdout)
        self.assertIn("dir:unknown: cleaned up, released", result.stdout)
        self.assertIn("dir:broken: cleanup failed, kept", result.stderr)
        self.assertIn("gh:branch/x: by hand, kept: delete branch x", result.stdout)
        self.assertEqual(sorted(r["key"] for r in self.records()), ["dir:broken", "gh:branch/x"])

    def test_clean_named_keys_only(self):
        self.ledger("acquire", "a:one", "--cleanup", "true")
        self.ledger("acquire", "a:two", "--cleanup", "true")
        self.ledger("clean", "A:One")
        self.assertEqual([r["key"] for r in self.records()], ["a:two"])
        self.assertIn("not in ledger", self.ledger("clean", "a:none", check=False).stderr)

    def test_a_cleanup_that_calls_ledger_does_not_deadlock(self):
        self.ledger("acquire", "a:self", "--cleanup", f"bash '{LEDGER}' release --missing-ok --all-dbs a:self")
        self.assertIn("a:self: cleaned up, released", self.ledger("clean").stdout)

    def test_parallel_writers_to_one_ledger_all_land(self):
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda i: self.ledger("acquire", f"k:{i}", "--cleanup", "true", check=False),
                                    range(8)))
        self.assertEqual([r.returncode for r in results], [0] * 8, [r.stderr for r in results])
        self.assertEqual(len(self.records()), 8)

    def test_ledger_names_are_canonical(self):
        # A delegated task's thread id holds `%` and may hold `/`; skate lowercases names and cuts them at `/`.
        thread = "thread:delegated-task:command%3Amcp/X y"
        self.ledger("acquire", "a:b", "--instructions", "x", T3CODE_THREAD_ID=thread)
        self.assertEqual(self.ledger("dbs").stdout, "thread:delegated-task:command%3amcp%2fx%20y\t1\n")
        self.assertEqual(json.loads(self.ledger("list", "--json", T3CODE_THREAD_ID=thread).stdout)[0]["key"], "a:b")
        self.ledger("handoff", "--to", "Task-9", "a:b", T3CODE_THREAD_ID=thread)
        self.ledger("--db", "TASK-9", "show", "a:b")
        self.ledger("--db", "task-9", "release", "a:b")
        self.ledger("--db", "x@y", "acquire", "a:c", "--instructions", "x")
        self.assertEqual(self.ledger("dbs").stdout, "x%40y\t1\n")

    def test_an_emptied_ledger_is_deleted(self):
        self.ledger("acquire", "a:1", "--instructions", "x")
        self.ledger("acquire", "a:2", "--instructions", "x", LEDGER_DB="task-3")
        self.ledger("handoff", "--to", "task-4", "a:1")
        self.ledger("release", "--all-dbs", "a:2")
        self.assertEqual(self.ledger("dbs").stdout, "task-4\t1\n")

    def test_dbs_counts_entries(self):
        self.ledger("acquire", "a:1", "--instructions", "x")
        self.ledger("acquire", "a:2", "--instructions", "x")
        self.ledger("acquire", "a:1", "--instructions", "x", LEDGER_DB="task-2")
        self.assertEqual(self.ledger("dbs").stdout, "task-2\t1\nthr-1\t2\n")

    def test_scratch_creates_records_and_cleans_dir_and_file(self):
        parent = self.root / "scratch-parent"
        parent.mkdir()
        dir_path = Path(self.ledger("scratch", "--dir", str(parent)).stdout.strip())
        self.assertTrue(dir_path.is_dir())
        self.assertEqual(dir_path.parent, parent.resolve())
        self.assertTrue(dir_path.name.startswith("agent."))

        file_path = Path(self.ledger("scratch", "--file", f"--dir={parent}").stdout.strip())
        self.assertTrue(file_path.is_file())
        self.assertEqual(file_path.parent, parent.resolve())
        self.assertTrue(file_path.name.startswith("agent."))

        records = {r["key"]: r for r in self.records()}
        self.assertEqual(records[f"dir:{dir_path}"]["kind"], "dir")
        self.assertEqual(records[f"dir:{dir_path}"]["cleanup"], f"rm -rf -- {dir_path}")
        self.assertEqual(records[f"dir:{dir_path}"]["verify"], f"test -d {dir_path}")
        self.assertEqual(records[f"file:{file_path}"]["kind"], "file")
        self.assertEqual(records[f"file:{file_path}"]["cleanup"], f"rm -f -- {file_path}")
        self.assertEqual(records[f"file:{file_path}"]["verify"], f"test -e {file_path}")

        (dir_path / "nested.txt").write_text("hi")
        file_path.write_text("bye")
        clean = self.ledger("clean")
        self.assertIn(f"dir:{dir_path}: cleaned up, released", clean.stdout)
        self.assertIn(f"file:{file_path}: cleaned up, released", clean.stdout)
        self.assertFalse(dir_path.exists())
        self.assertFalse(file_path.exists())
        self.assertEqual(self.records(), [])

    def test_scratch_defaults_to_tmp_and_escapes_shell_metacharacters(self):
        default_dir = Path(self.ledger("scratch").stdout.strip())
        self.addCleanup(lambda: shutil.rmtree(default_dir, ignore_errors=True))
        self.assertTrue(default_dir.is_dir())
        self.assertEqual(default_dir.parent, Path("/tmp").resolve())
        self.ledger("clean", f"dir:{default_dir}")
        self.assertFalse(default_dir.exists())

        special = self.root / "dir$name'quoted"
        special.mkdir()
        escaped_dir = Path(self.ledger("scratch", "--dir", str(special)).stdout.strip())
        self.assertTrue(escaped_dir.is_dir())
        self.ledger("clean", f"dir:{escaped_dir}")
        self.assertFalse(escaped_dir.exists())

    def test_scratch_rejects_bad_arguments_and_missing_ledger(self):
        for args, message in (
            (["scratch", "--unknown"], "unknown argument"),
            (["scratch", "--dir"], "--dir requires a path"),
            (["scratch", "--dir", str(self.root / "missing")], "not a directory"),
        ):
            with self.subTest(args=args):
                result = self.ledger(*args, check=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)

        bad_parent = self.root / "has space"
        bad_parent.mkdir()
        result = self.ledger("scratch", "--dir", str(bad_parent), check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("bad key", result.stderr)
        self.assertEqual(list(bad_parent.iterdir()), [])

        no_db = self.ledger("scratch", "--dir", str(self.root), check=False, T3CODE_THREAD_ID="")
        self.assertEqual(no_db.returncode, 2)
        self.assertIn("no ledger", no_db.stderr)

        help_out = self.ledger("scratch", "--help", T3CODE_THREAD_ID="")
        self.assertIn("ledger [--db DB] scratch", help_out.stdout)

    def test_scratch_removes_created_path_when_acquire_fails(self):
        for tool in ("skate", "jq"):
            for extra in ([], ["--file"]):
                with self.subTest(tool=tool, extra=extra):
                    parent = self.root / f"fail-parent-{tool}-{'file' if extra else 'dir'}"
                    parent.mkdir()
                    fake_bin = self.root / f"fake-bin-{tool}-{'file' if extra else 'dir'}"
                    fake_bin.mkdir()
                    fake_tool = fake_bin / tool
                    fake_tool.write_text(f"#!/bin/sh\necho 'simulated {tool} failure' >&2\nexit 1\n")
                    fake_tool.chmod(0o755)
                    result = self.ledger("scratch", *extra, "--dir", str(parent), check=False,
                                         PATH=f"{fake_bin}:{self.env['PATH']}")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"simulated {tool} failure", result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(list(parent.iterdir()), [])

    def test_scratch_ignores_cdpath_and_rejects_trailing_newline_dir(self):
        cdpath_root = self.root / "cdpath-root"
        (cdpath_root / "scratch").mkdir(parents=True)
        work = self.root / "work"
        local_scratch = work / "scratch"
        local_scratch.mkdir(parents=True)
        result = subprocess.run(
            ["bash", str(LEDGER), "scratch", "--dir", "scratch"],
            cwd=work,
            env={**self.env, "CDPATH": str(cdpath_root)},
            text=True,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        created = Path(result.stdout.strip())
        self.assertEqual(created.parent, local_scratch.resolve())
        self.assertEqual(list((cdpath_root / "scratch").iterdir()), [])
        self.ledger("clean", f"dir:{created}")

        dash_dir = work / "-"
        dash_dir.mkdir()
        oldpwd = self.root / "oldpwd"
        oldpwd.mkdir()
        dash_result = subprocess.run(
            ["bash", str(LEDGER), "scratch", "--dir", "-"],
            cwd=work,
            env={**self.env, "OLDPWD": str(oldpwd)},
            text=True,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(dash_result.returncode, 0, dash_result.stderr)
        dash_created = Path(dash_result.stdout.strip())
        self.assertEqual(dash_created.parent, dash_dir.resolve())
        self.assertEqual(list(oldpwd.iterdir()), [])
        self.ledger("clean", f"dir:{dash_created}")

        newline_dir = work / "scratch\n"
        newline_dir.mkdir()
        bad = self.ledger("scratch", "--dir", str(newline_dir), check=False)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("bad key", bad.stderr)
        self.assertEqual(list(local_scratch.iterdir()), [])
        self.assertEqual(list(newline_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
