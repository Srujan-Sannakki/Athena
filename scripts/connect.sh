#!/usr/bin/env bash
# Connect Claude Code or Codex to a running Athena Studio.
set -euo pipefail
cd "$(dirname "$0")/.."
server="$PWD/integrations/athena/server.py"
target="${1:-}"
[[ "$target" == claude || "$target" == codex || "$target" == both ]] || { echo "Usage: bash scripts/connect.sh claude|codex|both" >&2; exit 2; }
if [[ "$target" == both ]]; then tools=(claude codex); else tools=("$target"); fi
for tool in "${tools[@]}"; do
  command -v "$tool" >/dev/null || { echo "$tool is not installed or not on your PATH." >&2; exit 1; }
done
for tool in "${tools[@]}"; do
  if ! python3 "$server" check "$tool" 2>/dev/null; then
    echo "Create a separate connection key for $tool in Studio Integrations."
    python3 "$server" connect "$tool"
  fi
  if [[ "$tool" == claude ]]; then
    claude plugin marketplace add "$PWD"
    claude plugin install athena@athena-studio
    echo "Claude Code is ready. Start a new session, then try: /athena:plan"
  else
    codex mcp add athena -- python3 "$server" serve codex
    echo "Codex is ready. Reviews can take over a minute, so also add this line"
    echo "under [mcp_servers.athena] in ~/.codex/config.toml:"
    echo "    tool_timeout_sec = 400"
  fi
done
