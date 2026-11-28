#!/usr/bin/env bash
# Mav — engine launcher.
#
# systemd executes this wrapper instead of the opencode binary directly, so the
# service never fails with 203 (EXEC) if opencode lives somewhere unexpected.
# It resolves the binary at runtime, then execs it.
set -euo pipefail

PORT="${MAV_OPENCODE_PORT:-4096}"
HOST="${MAV_OPENCODE_HOST:-127.0.0.1}"

# The engine is opencode, a coding agent: switch off what an everyday
# assistant never uses, so it starts faster, idles lighter and keeps its
# prompts short. Each one can still be overridden in /etc/mav-server.env.
#   AUTOUPDATE     the engine is pinned; Mav updates it on purpose
#   CLAUDE_CODE    never read ~/.claude (CLAUDE.md, skills) into Mav's prompts
#   EXTERNAL_SKILLS / LSP_DOWNLOAD   no skills from other tools, no language servers
#   EMBEDDED_WEB_UI   Mav is the interface; the engine serves no web page
#   FILEWATCHER    no watching of the workspace for code changes
#   SHARE          chats are never shared to a public link
export OPENCODE_DISABLE_AUTOUPDATE="${OPENCODE_DISABLE_AUTOUPDATE:-1}"
export OPENCODE_DISABLE_CLAUDE_CODE="${OPENCODE_DISABLE_CLAUDE_CODE:-1}"
export OPENCODE_DISABLE_EXTERNAL_SKILLS="${OPENCODE_DISABLE_EXTERNAL_SKILLS:-1}"
export OPENCODE_DISABLE_LSP_DOWNLOAD="${OPENCODE_DISABLE_LSP_DOWNLOAD:-1}"
export OPENCODE_DISABLE_EMBEDDED_WEB_UI="${OPENCODE_DISABLE_EMBEDDED_WEB_UI:-1}"
export OPENCODE_EXPERIMENTAL_DISABLE_FILEWATCHER="${OPENCODE_EXPERIMENTAL_DISABLE_FILEWATCHER:-1}"
export OPENCODE_DISABLE_SHARE="${OPENCODE_DISABLE_SHARE:-1}"

find_opencode() {
  # 1. Explicit override.
  if [[ -n "${MAV_OPENCODE_BIN:-}" && -x "${MAV_OPENCODE_BIN}" ]]; then
    echo "${MAV_OPENCODE_BIN}"; return
  fi
  # 2. The user's own install locations.
  local p
  for p in "$HOME/.opencode/bin/opencode" "$HOME/.local/bin/opencode"; do
    [[ -x "$p" ]] && { echo "$p"; return; }
  done
  # 3. On PATH.
  p="$(command -v opencode 2>/dev/null || true)"
  [[ -n "$p" && -x "$p" ]] && { echo "$p"; return; }
  # 4. Common system locations.
  for p in /usr/local/bin/opencode /usr/bin/opencode /opt/opencode/bin/opencode; do
    [[ -x "$p" ]] && { echo "$p"; return; }
  done
  echo ""
}

BIN="$(find_opencode)"
if [[ -z "$BIN" ]]; then
  echo "mav: opencode binary not found. Install it, then: systemctl restart mav-server" >&2
  # Exit code 78 (EX_CONFIG) so it is clear this is a configuration issue,
  # not a crash loop. Restart=on-failure will retry later.
  exit 78
fi

exec "$BIN" serve --hostname "$HOST" --port "$PORT"
