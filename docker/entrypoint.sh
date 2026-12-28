#!/usr/bin/env bash
# Mav — container entrypoint. One image, one role per container:
#
#   engine   the opencode agent engine (restarted when the web app asks)
#   worker   routines, watching, memory, notifications (restarted with it)
#   web      the web app and its API (applies the database schema first)
#   agents   the agent runner, optional (its own volume, /agents, not /data)
#
# Everything Mav keeps lives in /data (one volume shared by the three):
#   /data/home      the engine's $HOME: ~/.config/opencode (model, helpers,
#                   connections) and ~/workspace (with mav-files/)
#   /data/bot       routines, auth, usage, media, push keys
#   /data/config    server.env (API keys) and mav.env (model), 0600
#   /data/run       restart requests and start times
set -euo pipefail

role="${1:-web}"
shift || true

DATA="${MAV_DATA:-/data}"
APP="${MAV_APP:-/app}"
RUN_UID="${MAV_UID:-1000}"
RUN_GID="${MAV_GID:-1000}"

# The agent runner shares nothing with the three others.
if [[ "$role" == agents ]]; then
  export MAV_AGENTS_DIR="${MAV_AGENTS_DIR:-/agents}"
  if [[ "$(id -u)" == 0 ]]; then
    install -d -m 700 -o "$RUN_UID" -g "$RUN_GID" "$MAV_AGENTS_DIR"
    exec setpriv --reuid="$RUN_UID" --regid="$RUN_GID" --clear-groups --bounding-set=-all "$0" agents
  fi
  export HOME="$MAV_AGENTS_DIR" MAV_RUNNER_BIND=0.0.0.0 MAV_RUNNER_PORT=4100
  if [[ -z "${MAV_RUNNER_TOKEN:-}" ]]; then
    echo "[mav agents] set MAV_RUNNER_TOKEN in .env first (openssl rand -hex 32)" >&2
    exit 2
  fi
  cd "$APP/runner"
  exec python3 agent_runner.py
fi

export HOME="$DATA/home" MAV_USER_HOME="$DATA/home"
export BOT_DIR="$DATA/bot"
export MAV_ENV_SERVER="$DATA/config/server.env"
export MAV_ENV_BOT="$DATA/config/mav.env" MAV_ENV_DASH="$DATA/config/mav.env"
export MAV_RUNTIME=docker
export MAV_RESTART_FLAG="$DATA/run/engine.restart"
export MAV_ENGINE_STARTED="$DATA/run/engine.started"
export MAV_FILES="$HOME/workspace/mav-files"
CONF_DIR="$HOME/.config/opencode"

log() { printf '[mav %s] %s\n' "$role" "$*"; }

# --------------------------------------------------------------- as root
# Create the layout once, owned by the unprivileged user, then drop to it.
if [[ "$(id -u)" == 0 ]]; then
  mkdir -p "$CONF_DIR/agent" "$MAV_FILES" "$BOT_DIR" "$DATA/config" "$DATA/run"
  # Created once: touching them on every start would look like a key change
  # ("restart needed") to the web app.
  for f in "$MAV_ENV_SERVER" "$MAV_ENV_BOT"; do [[ -f "$f" ]] || install -m 600 /dev/null "$f"; done
  # The engine's password, shared by the three roles: only they can talk to
  # it (not the assistant's own web fetch). Created once; first one wins.
  if [[ ! -s "$DATA/config/engine.secret" ]]; then
    tmp="$(mktemp "$DATA/config/.engine.XXXXXX")"
    python3 -c 'import secrets; print(secrets.token_urlsafe(30), end="")' >"$tmp"
    ln "$tmp" "$DATA/config/engine.secret" 2>/dev/null || true
    rm -f "$tmp"
  fi
  chown -R "$RUN_UID:$RUN_GID" "$DATA" 2>/dev/null || chown -R "$RUN_UID:$RUN_GID" "$HOME" "$BOT_DIR" "$DATA/config" "$DATA/run"
  exec setpriv --reuid="$RUN_UID" --regid="$RUN_GID" --init-groups "$0" "$role" "$@"
fi

# Read KEY=value files without executing them (values may hold any character).
load_env() {
  local f line
  OPENCODE_SERVER_PASSWORD="$(cat "$DATA/config/engine.secret" 2>/dev/null || true)"
  export OPENCODE_SERVER_PASSWORD
  for f in "$MAV_ENV_BOT" "$MAV_ENV_SERVER"; do
    [[ -f "$f" ]] || continue
    while IFS= read -r line || [[ -n "$line" ]]; do
      [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue
      export "${line%%=*}=${line#*=}"
    done <"$f"
  done
}

# Everyday helpers: added when missing, updated when the copy is one we
# shipped (never edited), left alone when customised. Same rule as install.sh.
install_helpers() {
  local tpl dest sum
  for tpl in "$APP"/agents/*.md; do
    [[ -e "$tpl" ]] || continue
    dest="$CONF_DIR/agent/$(basename "$tpl")"
    if [[ ! -f "$dest" ]]; then
      cp "$tpl" "$dest"
    elif ! cmp -s "$tpl" "$dest"; then
      sum="$(sha256sum <"$dest" | cut -d' ' -f1)"
      if grep -qx "$sum  $(basename "$tpl")" "$APP/agents/shipped.sha256" 2>/dev/null; then
        cp "$tpl" "$dest"
      fi
    fi
  done
}

# A model given in .env (MAV_PROVIDER + MAV_MODEL) is applied once, on the
# first start; afterwards the web app (Settings → Model) is the place.
seed_provider() {
  [[ -n "${MAV_PROVIDER:-}" && -n "${MAV_MODEL:-}" ]] || return 0
  if [[ -f "$CONF_DIR/opencode.json" ]] && grep -q '"model"' "$CONF_DIR/opencode.json"; then
    return 0
  fi
  log "configuring the model from .env: $MAV_PROVIDER/$MAV_MODEL"
  python3 "$APP/dashboard/server/mav_provider.py" apply \
    --config-dir "$CONF_DIR" --env-server "$MAV_ENV_SERVER" --env-file "$MAV_ENV_BOT" \
    --provider "$MAV_PROVIDER" --model "$MAV_MODEL" --base-url "${MAV_BASE_URL:-}" \
    || log "could not apply the model from .env — set it in the web app"
}

# Run "$@", restart it when the web app asks (the flag file changes) or when
# it exits; re-read the env files on every start (new model, new keys).
child=0
# Stop the child: ask (TERM), and if it is still there after a few seconds,
# insist (KILL). The engine waits for its open event streams on the way out;
# on a slow or emulated CPU (arm64 under QEMU) that took over a minute, and a
# restart asked from the web app never came: it must never wait for that.
end_child() {
  [[ "$child" != 0 ]] || return 0
  kill "$child" 2>/dev/null || true
  local grace="${MAV_STOP_GRACE:-10}" i
  for ((i = 0; i < grace * 2; i++)); do
    kill -0 "$child" 2>/dev/null || break
    sleep 0.5
  done
  if kill -0 "$child" 2>/dev/null; then
    log "still running ${grace} s after the stop request: stopping it now"
    kill -KILL "$child" 2>/dev/null || true
  fi
  wait "$child" 2>/dev/null || true
}
stop() { end_child; exit 0; }
trap stop TERM INT
supervise() {
  local seen now
  while true; do
    load_env
    "$@" &
    child=$!
    date +%s >"$DATA/run/$role.started"
    [[ "$role" == engine ]] && date +%s >"$MAV_ENGINE_STARTED"
    seen="$(stat -c %Y "$MAV_RESTART_FLAG" 2>/dev/null || echo 0)"
    while kill -0 "$child" 2>/dev/null; do
      sleep 2 &
      wait $! || true
      now="$(stat -c %Y "$MAV_RESTART_FLAG" 2>/dev/null || echo 0)"
      if [[ "$now" != "$seen" ]]; then
        log "restart requested"
        break
      fi
    done
    end_child
    child=0
    sleep 1
  done
}

case "$role" in
  engine)
    install_helpers
    seed_provider
    cd "$HOME/workspace"
    export MAV_OPENCODE_HOST=0.0.0.0 MAV_OPENCODE_PORT="${MAV_OPENCODE_PORT:-4096}"
    log "starting the engine on :$MAV_OPENCODE_PORT"
    supervise "$APP/run-opencode.sh"
    ;;
  worker)
    cd "$APP/bot"
    log "starting the worker"
    supervise python3 mav_worker.py
    ;;
  web)
    # The database schema is applied by the web app itself, beside it
    # (mav_store.prepare_database): it listens without waiting for Postgres.
    load_env
    cd "$APP/dashboard/server"
    export MAV_STATIC="$APP/dashboard" MAV_API_BIND=0.0.0.0 MAV_API_PORT="${MAV_API_PORT:-8787}"
    log "web app on :$MAV_API_PORT"
    exec python3 mav_api.py
    ;;
  *)
    exec "$role" "$@"
    ;;
esac
