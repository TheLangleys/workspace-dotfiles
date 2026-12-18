#!/usr/bin/env python3
"""Configure the workspace Xolotl hub after chezmoi applies T3's settings."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


WORKSPACE_CONFIG = Path("/etc/workspace/config.yml")
KEY_PATH = "kv/xolotl/keys/t3code-management/t3code"
SOURCE_ID = "workspace-xolotl"


def read_command(*argv):
    return subprocess.run(
        argv, text=True, capture_output=True, check=True, timeout=10
    ).stdout.strip()


def write_settings(path, settings):
    # T3 watches settings.json and imports literal keys into its own secret store.
    # Keep the temporary file private and publish the complete JSON in one rename.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary_path = Path(output.name)
        try:
            json.dump(settings, output, indent=2, ensure_ascii=False)
            output.write("\n")
            output.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def main():
    if not WORKSPACE_CONFIG.is_file():
        return

    url = read_command("yq", "-r", '.xolotl_url // ""', str(WORKSPACE_CONFIG)).rstrip("/")
    if not url:
        return

    try:
        key = read_command("bao", "kv", "get", "-field=api_key", KEY_PATH)
    except (OSError, subprocess.SubprocessError):
        print(f"T3 Xolotl usage source: could not read {KEY_PATH} from OpenBao.", file=sys.stderr)
        return
    if not key:
        print(f"T3 Xolotl usage source: {KEY_PATH} has an empty api_key.", file=sys.stderr)
        return

    base = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
    path = (base / "userdata" / "settings.json").resolve()
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        settings = {}

    sources = settings.setdefault("usageLimitSources", {})
    # Adopt a hub an operator already added at this URL to avoid duplicate quota rows.
    source_id = SOURCE_ID
    if source_id not in sources:
        source_id = next(
            (
                name for name, source in sources.items()
                if source.get("kind") == "cliproxy" and source.get("url", "").rstrip("/") == url
            ),
            SOURCE_ID,
        )
    previous = sources.get(source_id, {})
    desired = {
        "label": "Xolotl",
        **previous,
        "kind": "cliproxy",
        "enabled": True,
        "url": url,
        "managementKey": key,
    }
    if previous != desired:
        sources[source_id] = desired
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_settings(path, settings)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        print("T3 Xolotl usage source: could not update T3 Code settings.", file=sys.stderr)
