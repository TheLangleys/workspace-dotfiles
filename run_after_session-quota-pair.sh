#!/bin/bash
# Pair after npm-bins links t3c. The local T3 service can start after dotfile apply.
quota_command="$HOME/.local/bin/session-quota"
export PATH="$HOME/.local/bin:$PATH"
if [[ -x "$quota_command" ]] && command -v t3 >/dev/null && command -v t3c >/dev/null; then
  "$quota_command" --pair || true
fi
