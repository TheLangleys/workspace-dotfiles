"""T3 Code settings: chezmoi merges the workspace keys into ~/.t3/userdata/settings.json.

The modify template is rendered with chezmoi and fed example files on stdin. A second apply is
checked against a temporary destination, not the running home.
"""

import json
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / "dot_t3/private_userdata/modify_private_settings.json"

FAVORITES = [
    {"provider": "codex", "model": "gpt-6-luna"},
    {"provider": "claudeAgent", "model": "claude-opus-5-5"},
    {"provider": "cursor", "model": "grok-4.7"},
    {"provider": "opencode", "model": "opencode-go/glm-5.3-flash"},
    {"provider": "claudeAgent", "model": "claude-fable-5-2"},
    {"provider": "codex", "model": "gpt-6.1-terra"},
    {"provider": "codex", "model": "gpt-6.2-sol"},
    {"provider": "antigravity", "model": "gemini-4-neon"},
    {"provider": "codex", "model": "gpt-6.3-astra"},
]
PROVIDER_MODEL_PREFERENCES = {
    "claudeAgent": {
        "hiddenModels": [
            "claude-opus-4-5",
            "claude-opus-4-6",
            "claude-opus-4-7",
            "claude-sonnet-4-6",
            "claude-haiku-4-5",
            "claude-sonnet-5",
            "claude-opus-4-8",
            "claude-opus-5",
            "claude-fable-5",
            "claude-fable-5-1"
        ],
        "modelOrder": []
    },
    "codex": {
        "hiddenModels": [
            "gpt-5.3-codex-spark",
            "gpt-5.4",
            "gpt-5.3-codex",
            "gpt-5.2",
            "gpt-5.4-mini",
            "gpt-6-sol",
            "gpt-5.6-sol",
            "gpt-5.6-terra",
            "gpt-5.6-luna",
            "gpt-6.2-astra",
            "gpt-6-astra",
            "gpt-5.5",
            "gpt-6.1-sol"
        ],
        "modelOrder": []
    },
    "cursor": {
        "hiddenModels": [
            "default",
            "grok-4.6",
            "claude-opus-5-5",
            "claude-opus-5",
            "claude-opus-4-8",
            "gpt-5.6-sol",
            "gpt-5.5",
            "claude-fable-5-1",
            "claude-fable-5",
            "grok-4.5",
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "muse-spark-1.3",
            "gpt-5.6-terra",
            "claude-sonnet-5-5",
            "claude-sonnet-5",
            "claude-sonnet-4-6",
            "gpt-5.3-codex",
            "claude-opus-4-7",
            "gpt-5.4",
            "claude-opus-4-6",
            "claude-opus-4-5",
            "gpt-5.2",
            "gpt-5.6-luna",
            "gemini-3.6-flash",
            "gemini-3.1-pro",
            "gpt-5.4-mini",
            "gpt-5.4-nano",
            "claude-haiku-5-5",
            "claude-haiku-4-5",
            "claude-sonnet-4-5",
            "gpt-5.1",
            "gemini-3-flash",
            "gemini-3.5-flash",
            "claude-sonnet-4",
            "gpt-5-mini",
            "gemini-2.5-flash",
            "kimi-k3",
            "kimi-k2.7-code",
            "glm-5.2",
            "glm-5p3",
            "glm-5p3-flash",
            "gpt-6.2-sol",
            "gpt-6.1-sol",
            "gpt-6-sol",
            "gemini-4-neon",
            "gemini-4-carbon",
            "gemini-4-hydrogen",
            "gemini-4-argon",
            "claude-fable-5-2",
            "gpt-6.2-astra",
            "gpt-6-astra",
            "gpt-6.1-terra",
            "muse-wonder-1.0",
            "gpt-6-luna",
            "deepseek-v41-flash-1017",
            "gpt-6.3-astra",
            "muse-ember-1.1"
        ],
        "modelOrder": []
    },
    "opencode": {
        "hiddenModels": [
            "opencode/big-pickle",
            "opencode-go/claude-haiku-5-5",
            "opencode-go/deepseek-v4-flash",
            "opencode-go/deepseek-v4-flash-vision-exp",
            "opencode-go/deepseek-v4-pro",
            "opencode/exo-free",
            "opencode/fledge-alpha-free",
            "opencode-go/glm-5.2",
            "opencode-go/glm-5.3",
            "opencode-go/gpt-5.6-luna",
            "opencode-go/gpt-6-luna",
            "opencode-go/grok-4.6",
            "opencode-go/grok-4.7",
            "opencode-go/hy3",
            "opencode-go/hy4-preview",
            "opencode-go/kimi-k2.7-code",
            "opencode-go/kimi-k3",
            "opencode/ling-3.0-flash-fin-free",
            "opencode/ling-3.1-flash-free",
            "opencode-go/longcat-2.5-preview-free",
            "opencode/longcat-2.5-preview-free",
            "opencode-go/longcat-2.0",
            "opencode-go/mimo-v2.5",
            "opencode-go/mimo-v2.5-pro",
            "opencode-go/mimo-v2.6-flash",
            "opencode/mimo-v2.6-flash-free",
            "opencode-go/mimo-v2.6-pro",
            "opencode-go/minimax-m2.7",
            "opencode-go/minimax-m3",
            "meta/muse-spark-1.1",
            "meta/muse-spark-1.2",
            "meta/muse-spark-1.2-contributor",
            "opencode-go/muse-spark-1.2-contributor",
            "opencode-go/muse-spark-1.3-contributor",
            "opencode/muse-spark-1.3-contributor-free",
            "opencode/nemotron-3-ultra-free",
            "opencode/nemotron-3.5-lightning-free",
            "opencode-go/qwen3.7-plus",
            "opencode-go/qwen3.8-flash",
            "opencode-go/qwen3.8-max",
            "opencode-go/space-bunny",
            "opencode/space-bunny-free"
        ],
        "modelOrder": []
    },
    "antigravity": {
        "hiddenModels": [
            "gemini-4-carbon",
            "gemini-pro-orchestrator",
            "gemini-pro-orchestrator-argon",
            "claude-sonnet-5-5"
        ],
        "modelOrder": []
    }
}
DEFAULT_MODEL_SELECTION = {
    "instanceId": "codex",
    "model": "gpt-6.2-sol",
    "options": [
        {"id": "reasoningEffort", "value": "medium"},
        {"id": "serviceTier", "value": "default"},
    ],
}
FALLBACK_MODEL_SELECTION = {
    "instanceId": "antigravity",
    "model": "gemini-4-neon",
    "options": [
        {"id": "thought_level", "value": "medium"},
    ],
}
SNOOZE_PRESETS = [
    {"kind": "after", "minutes": 60},
    {"kind": "after", "minutes": 180},
    {"kind": "at", "day": "today", "time": "18:00"},
    {"kind": "at", "day": "tomorrow", "time": "09:00"},
    {"kind": "at", "day": "monday", "time": "09:00"},
    {"kind": "after", "minutes": 4320},
]
MANAGED = {
    "favorites": FAVORITES,
    "providerModelPreferences": PROVIDER_MODEL_PREFERENCES,
    "defaultModelSelection": DEFAULT_MODEL_SELECTION,
    "fallbackModelSelection": FALLBACK_MODEL_SELECTION,
    "defaultRuntimeMode": "full-access",
    "continueThreadsAfterServerUpdate": True,
    "promptSuggestionsEnabled": False,
    "snoozePresets": SNOOZE_PRESETS,
    "projectSettingsFolded": True,
    "compactIdleThreads": True,
    "idleCompaction": "beforeCacheExpires",
    "linkedEnvironmentsEnabled": True,
    "workflowsEnabled": True,
    "sidebarAutoSettleAfterDays": None,
    "sidebarAutoSettleOnMerge": False,
    "addProjectBaseDirectory": "/workspace",
}
INSTANCES = {
    "antigravity": {"driver": "antigravity", "displayName": "Antigravity", "enabled": True},
    "cursor": {"driver": "cursor", "displayName": "Grok Build", "enabled": True},
}


@unittest.skipUnless(shutil.which("chezmoi"), "chezmoi is not installed")
class SettingsTemplateTests(unittest.TestCase):
    def render(self, stdin_text):
        result = subprocess.run(
            ["chezmoi", "execute-template", "--with-stdin", "--file", str(TEMPLATE)],
            input=stdin_text,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout

    def assert_owned(self, data):
        for key, value in MANAGED.items():
            self.assertIn(key, data, key)
            self.assertEqual(data[key], value, key)
        for name, entry in INSTANCES.items():
            for key, value in entry.items():
                self.assertEqual(data["providerInstances"][name][key], value, f"{name}.{key}")

    def test_empty_stdin_writes_only_the_owned_keys(self):
        data = json.loads(self.render(""))
        self.assert_owned(data)
        self.assertEqual(set(data), {"providerInstances", *MANAGED})
        self.assertEqual(set(data["providerInstances"]), set(INSTANCES))
        for entry in data["providerInstances"].values():
            self.assertEqual(set(entry), {"driver", "displayName", "enabled"})

    def test_keeps_other_settings_instances_and_instance_keys(self):
        existing = {
            "favorites": FAVORITES[:2],
            "projectSettingsFolded": False,
            "sidebarAutoSettleAfterDays": 7,
            "providerModelPreferences": {"grok": {"hiddenModels": ["old"]}},
            "projectSettingsOverrides": {"proj-1": {"defaultAutoPull": True}},
            "providerInstances": {
                "codex": {"driver": "codex", "displayName": "Codex", "enabled": True},
                "antigravity": {"driver": "wrong", "displayName": "Old", "enabled": False, "account": "kept"},
                "cursor": {"driver": "cursor", "displayName": "Old", "enabled": False, "usageAccess": "allowed"},
            },
            "theme": "system",
        }
        rendered = self.render(json.dumps(existing))
        data = json.loads(rendered)
        self.assert_owned(data)
        self.assertNotIn("grok", data["providerModelPreferences"])
        self.assertEqual(data["projectSettingsOverrides"], existing["projectSettingsOverrides"])
        self.assertEqual(data["theme"], "system")
        self.assertEqual(data["providerInstances"]["codex"], existing["providerInstances"]["codex"])
        self.assertEqual(data["providerInstances"]["antigravity"]["account"], "kept")
        self.assertEqual(data["providerInstances"]["cursor"]["usageAccess"], "allowed")
        again = self.render(rendered)
        self.assertEqual(again, rendered)

    def test_matching_values_pass_through_byte_for_byte(self):
        matching = {
            **MANAGED,
            "note": "leave my spacing",
            "providerInstances": {
                "antigravity": {"displayName": "Antigravity", "driver": "antigravity", "enabled": True, "extra": 1},
                "cursor": {"driver": "cursor", "displayName": "Grok Build", "enabled": True, "usageAccess": "allowed"},
            },
        }
        # Custom 4-space indentation proves the template returned stdin untouched.
        content = json.dumps(matching, indent=4) + "\n"
        self.assertEqual(self.render(content), content)

    def test_favorites_and_model_preferences_are_replaced(self):
        existing = {
            "favorites": [
                {"provider": "codex", "model": "not-ours"},
                {"provider": "grok", "model": "grok-4.7"},
            ],
            "providerModelPreferences": {
                "grok": {"hiddenModels": ["grok-4.5"], "modelOrder": []},
                "codex": {"hiddenModels": ["only-one"], "modelOrder": []},
            },
            "theme": "system",
        }
        data = json.loads(self.render(json.dumps(existing)))
        self.assertEqual(data["favorites"], FAVORITES)
        self.assertEqual(data["providerModelPreferences"], PROVIDER_MODEL_PREFERENCES)
        self.assertNotIn("grok", data["providerModelPreferences"])
        self.assertEqual(data["theme"], "system")

    def test_sidebar_auto_settle_after_days_handles_missing_and_non_null(self):
        for initial in ({}, {"sidebarAutoSettleAfterDays": 7}):
            data = json.loads(self.render(json.dumps(initial)))
            self.assertIn("sidebarAutoSettleAfterDays", data)
            self.assertIsNone(data["sidebarAutoSettleAfterDays"])

    def test_upgrade_from_legacy_grok_removes_retired_instance(self):
        previous = {
            "favorites": [
                {"provider": "codex", "model": "gpt-6-luna"},
                {"provider": "grok", "model": "grok-4.7"},
                {"provider": "codex", "model": "gpt-6.2-astra"},
            ],
            "projectSettingsFolded": True,
            "compactIdleThreads": True,
            "idleCompaction": "beforeCacheExpires",
            "linkedEnvironmentsEnabled": True,
            "addProjectBaseDirectory": "/workspace",
            "providerInstances": {
                "antigravity": {"driver": "antigravity", "displayName": "Antigravity", "enabled": True, "usageAccess": "allowed"},
                "grok": {"driver": "grok", "displayName": "Grok", "enabled": True},
                "codex": {"driver": "codex", "usageAccess": "allowed"},
            },
            "theme": "system",
        }
        rendered = self.render(json.dumps(previous))
        data = json.loads(rendered)
        self.assert_owned(data)
        self.assertNotIn("grok", data["providerInstances"])
        self.assertEqual(data["providerInstances"]["codex"], previous["providerInstances"]["codex"])
        self.assertEqual(data["providerInstances"]["antigravity"]["usageAccess"], "allowed")
        self.assertEqual(data["theme"], "system")
        self.assertEqual(self.render(rendered), rendered)

    def test_whitespace_only_stdin_is_replaced(self):
        data = json.loads(self.render("\n\n"))
        self.assert_owned(data)


@unittest.skipUnless(shutil.which("chezmoi"), "chezmoi is not installed")
class SettingsApplyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="t3-settings-apply-")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.settings = self.home / ".t3/userdata/settings.json"
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text('{\n  "theme": "system"\n}\n')

    def apply(self):
        result = subprocess.run(
            ["chezmoi", "--source", str(REPO), "--destination", str(self.home),
             "--persistent-state", str(self.home / "chezmoi-state.boltdb"),
             "--no-tty", "apply", "--exclude=scripts", str(self.settings.parent)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_apply_merges_and_a_second_apply_changes_nothing(self):
        self.apply()
        first = self.settings.read_bytes()
        data = json.loads(first)
        self.assertEqual(data["theme"], "system")
        self.assertEqual(data["favorites"], FAVORITES)
        self.assertEqual(data["providerModelPreferences"], PROVIDER_MODEL_PREFERENCES)
        self.assertEqual(data["defaultModelSelection"], DEFAULT_MODEL_SELECTION)
        self.assertEqual(data["fallbackModelSelection"], FALLBACK_MODEL_SELECTION)
        self.assertEqual(data["defaultRuntimeMode"], "full-access")
        self.assertTrue(data["continueThreadsAfterServerUpdate"])
        self.assertFalse(data["promptSuggestionsEnabled"])
        self.assertEqual(data["snoozePresets"], SNOOZE_PRESETS)
        self.assertTrue(data["workflowsEnabled"])
        self.assertIsNone(data["sidebarAutoSettleAfterDays"])
        self.assertFalse(data["sidebarAutoSettleOnMerge"])
        self.assertEqual(data["providerInstances"]["cursor"], INSTANCES["cursor"])
        self.assertEqual(stat.S_IMODE(self.settings.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o600)
        self.apply()
        self.assertEqual(self.settings.read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
