"""Exercise the installed quota command with T3 wire-shaped readings."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node") and shutil.which("npm"), "needs Node and npm")
class SessionQuotaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="session-quota-test-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        home = root / "home"
        home.mkdir()
        config = root / "chezmoi.yaml"
        config.write_text("safe: false\n")
        self.command = home / ".local/bin/session-quota"
        self.env = dict(os.environ, HOME=str(home), NPM_CONFIG_PREFIX=str(root / "npm"), T3CODE_PORT="3773")
        subprocess.run(
            ["chezmoi", "--source", str(REPO), "--destination", str(home), "--config", str(config),
             "--persistent-state", str(root / "state.boltdb"), "--cache", str(root / "cache"),
             "apply", "--parent-dirs", str(self.command)],
            check=True, env=self.env, capture_output=True, timeout=10,
        )
        npm_root = subprocess.check_output(["npm", "root", "-g"], env=self.env, text=True).strip()
        package = Path(npm_root) / "@wyrd-company/t3code-lib"
        package.mkdir(parents=True)
        (package / "package.json").write_text(json.dumps({
            "exports": {".": {"import": "./fixture.mjs"}, "./package.json": "./package.json"},
        }))
        (package / "fixture.mjs").write_text("""
const now = Date.now();
const hour = 3_600_000;
const date = offset => new Date(now + offset * hour).toISOString();
const weekly = (label, usedPercent, resetsAt = date(84), windowDurationMins = 10_080) =>
  ({ kind: "weekly", label, usedPercent, resetsAt, windowDurationMins });
const limits = (windows, checkedAt = date(0)) => ({ windows, checkedAt });
const account = (driver, usageLimits) => ({ driver, usageLimits, email: "private@example.test" });
const source = {
  kind: "cliproxy",
  accounts: [
    account("codex", limits([weekly("Weekly", 75), { kind: "session", label: "5-hour" }])),
    account("codex", limits([weekly("Weekly", 45)])),
    account("claudeAgent", limits([weekly("Weekly", 25), weekly("Opus", 55)])),
    account("claudeAgent", limits([weekly("Old check", 85)], date(-2))),
    account("claudeAgent", limits([weekly("Past reset", 95, date(-1))])),
    account("claudeAgent", limits([weekly("Unknown duration", 25, date(84), 0)])),
    account("claudeAgent", limits([weekly("Future start", 25, date(170))])),
  ],
};
export class ProfileManager {
  async list() { return [{ name: "local", url: "http://127.0.0.1:3773" }]; }
  async resolveProfile() { return {}; }
}
export const T3Client = {
  create() {
    return {
      auth: { sessionState: async () => ({ authenticated: true, scopes: ["orchestration:read"] }) },
      close: async () => {},
      server: {
        async *watchConfig(options) {
          if (!options.usageLimitSources) throw Error("missing required subscription flag");
          if (process.env.QUOTA_OUTAGE) throw Error("private-proxy-key");
          yield { type: "snapshot", config: {
            settings: { usageLimitSources: { proxy: { enabled: true, kind: "cliproxy" } } },
          }};
          yield { type: "usageLimitSourcesUpdated", payload: { sources: [] } };
          yield { type: "usageLimitSourcesUpdated", payload: { sources: [source, {
            kind: "cliproxy", error: "private-proxy-key",
          }] } };
        },
        async providerStatus(id) {
          if (id !== "antigravity" || process.env.QUOTA_OUTAGE) throw Error("private-provider-key");
          return [{ usageLimits: limits([
            weekly("Gemini Models\\u001b", 100),
            { kind: "weekly", label: "Claude and GPT models", usedPercent: 100, windowDurationMins: 10_080 },
          ]) }];
        },
      },
    };
  },
};
""")

    def report(self, **env):
        return subprocess.run([self.command], capture_output=True, text=True, timeout=10, env=self.env | env)

    def test_weekly_pools_pace_timing_and_privacy(self):
        result = self.report()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"Codex / .*account 1 / Weekly — 75\.0% used.*50\.0% elapsed, ahead of pace")
        self.assertRegex(result.stdout, r"Codex / .*account 2 / Weekly — 45\.0% used.*50\.0% elapsed, on pace")
        self.assertRegex(result.stdout, r"Claude / .*Weekly — 25\.0% used.*50\.0% elapsed, behind pace")
        self.assertRegex(result.stdout, r"Claude / .*Opus — 55\.0% used.*50\.0% elapsed, on pace")
        self.assertRegex(result.stdout, r"Old check .*pace unknown \(stale reading\)")
        self.assertRegex(result.stdout, r"Past reset .*pace unknown \(stale reading\)")
        self.assertRegex(result.stdout, r"Unknown duration .*pace unknown \(missing or inconsistent")
        self.assertRegex(result.stdout, r"Future start .*pace unknown \(missing or inconsistent")
        self.assertRegex(result.stdout, r"Antigravity / Gemini Models .*100\.0% used \(limit reached\).*ahead of pace")
        self.assertRegex(result.stdout, r"Antigravity / Claude and GPT models .*100\.0% used \(limit reached\).*resets unknown.*pace unknown")
        self.assertIn("source 2 — unavailable (source read failed)", result.stdout)
        self.assertNotIn("\x1b", result.stdout)
        self.assertNotIn("5-hour", result.stdout)
        self.assertNotIn("private", result.stdout + result.stderr)

    def test_missing_quota_is_explicit(self):
        result = self.report(QUOTA_OUTAGE="1")
        self.assertEqual(result.returncode, 1)
        for provider in ("Codex", "Claude", "Antigravity"):
            self.assertIn(f"{provider} — unavailable", result.stdout)
        self.assertNotIn("private", result.stdout + result.stderr)
