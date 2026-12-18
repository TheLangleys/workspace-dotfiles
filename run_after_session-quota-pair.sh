#!/bin/bash
# Pair after npm-bins links t3c. The local T3 service can start after dotfile apply.
quota_command="$HOME/.local/bin/session-quota"
if [[ -x "$quota_command" ]] && command -v t3 >/dev/null; then
  PATH="$HOME/.local/bin:$PATH" "$quota_command" --pair || true
fi
