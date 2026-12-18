import contextlib
import importlib.util
import io
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch


HOOK = Path(__file__).resolve().parents[1] / "run_after_t3-xolotl-usage-source.py"
SPEC = importlib.util.spec_from_file_location("t3_xolotl_usage_source", HOOK)
hook = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hook)


class XolotlUsageSourceTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        workspace = Path(folder) / "config.yml"
        workspace.touch()
        self.settings = Path(folder) / "userdata" / "settings.json"
        self.enterContext(patch.object(hook, "WORKSPACE_CONFIG", workspace))
        self.enterContext(patch.dict(hook.os.environ, {"T3CODE_HOME": folder}))

    def apply(self, key):
        with patch.object(hook, "read_command", side_effect=["https://xolotl.test/", key]):
            hook.main()

    def test_bootstrap_and_repeat(self):
        self.apply("fake-key")
        initial = self.settings.stat()
        saved = json.loads(self.settings.read_text())
        self.assertEqual(saved["usageLimitSources"], {
            hook.SOURCE_ID: {
                "kind": "cliproxy", "label": "Xolotl", "enabled": True,
                "url": "https://xolotl.test", "managementKey": "fake-key",
            },
        })
        self.assertEqual(stat.S_IMODE(initial.st_mode), 0o600)
        self.apply("fake-key")
        self.assertEqual(self.settings.stat().st_ino, initial.st_ino)

    def test_adopt_existing_source_and_rotate_only_its_key(self):
        self.settings.parent.mkdir()
        unrelated = {"kind": "http", "url": "https://other.test/quota", "enabled": True}
        sources = {
            "other": unrelated,
            "manual": {
                "kind": "cliproxy", "label": "My hub", "url": "https://xolotl.test/",
                "enabled": True, "managementKey": "<redacted>",
            },
        }
        self.settings.write_text(json.dumps({"theme": "custom", "usageLimitSources": sources}))
        self.apply("rotated-key")
        saved = json.loads(self.settings.read_text())
        self.assertEqual(saved["theme"], "custom")
        self.assertEqual(set(saved["usageLimitSources"]), {"other", "manual"})
        self.assertEqual(saved["usageLimitSources"]["other"], unrelated)
        self.assertEqual(saved["usageLimitSources"]["manual"]["label"], "My hub")
        self.assertEqual(saved["usageLimitSources"]["manual"]["managementKey"], "rotated-key")

    def test_denied_key_read_preserves_settings(self):
        self.apply("existing-key")
        baseline = self.settings.read_bytes()
        denied = hook.subprocess.CalledProcessError(1, ["bao"], stderr="secret diagnostic")
        with (
            patch.object(hook, "read_command", side_effect=["https://xolotl.test", denied]),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
        ):
            hook.main()
        self.assertIn("could not read", stderr.getvalue())
        self.assertNotIn("secret diagnostic", stderr.getvalue())
        self.assertEqual(self.settings.read_bytes(), baseline)
