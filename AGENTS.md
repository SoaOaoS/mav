# AGENTS.md — working on Mav

This file is for AI coding agents (and humans in a hurry). It says what Mav
is, where each thing lives, the rules the code follows, and how to check a
change before it ships. Read it before editing; the detailed guides are in
[`docs/agents/`](docs/agents/).

## What Mav is

A self-hosted, open-source everyday assistant. People **hand things over**
instead of chatting: the intent bar turns one sentence into an answer, a
delegated background task, a routine, a watch, or a remembered fact. Three
processes on the person's own machine:

| Process | Code | Role |
| --- | --- | --- |
| `mav-dashboard` (web) | `dashboard/server/` + `dashboard/assets/` | the web app and its HTTP API (Python stdlib server, plain JS, no bundler) |
| `mav-server` (engine) | `run-opencode.sh` | the [opencode](https://opencode.ai) agent engine, **pinned** (`OPENCODE_VERSION` in `Dockerfile` and `install.sh`) |
| `mav-worker` | `bot/` | routines, watches, digests, notifications (asyncio + httpx) |
| `mav-agent-runner` (optional) | `runner/` | Claude Code and Codex with each person's own subscription, their Git tokens, the sandbox (Python stdlib + cryptography, SQLite) |

Postgres holds memory, notifications, drafts, actions, events. JSON files in
`BOT_DIR` hold routines, accounts, usage, chat metadata. Install paths:
Docker (`docker-compose.yml`, `docker/entrypoint.sh`) or the installer
(`install.sh`, systemd units in `systemd/`). Both must keep working.

## Map

```
agents/                 the helpers' prompts (opencode agent files) + shipped.sha256
bot/                    worker; shared modules imported by the web app too
  mav_worker.py           entry point: scheduler, watch loop, digests
  ocbus.py ocprogress.py  engine event stream, run tracking
  ocjobs.py ocroutine_*   schedules, templates, natural-language routines
  ocmemory.py ocrag.py    memory and document search (Postgres)
  ocnotify.py occhannels.py  Web Push and other channels
  occli.py                the agent runner's client, and the chat turns its agents answered
  ocfs.py                 atomic writes + cross-process lock (use them)
runner/                 the agent runner: a service and an account of its own; imports nothing from Mav
  agent_runner.py         its HTTP API (local, one shared secret)
  ar_core.py              folders, database, encrypted secrets, what is hidden from logs
  ar_sandbox.py           the bubblewrap box: every command goes through it, or does not run
  ar_cli.py               the two programs: install, sign-in, arguments, what they print
  ar_git.py               GitHub and GitLab: connections, grants, workspaces, what a run is handed
  ar_runs.py              settings, the common AGENTS.md, one run from start to end
dashboard/
  index.html              the whole app shell (ids are contracts, see below)
  assets/js/*.js          classic scripts, one global scope, loaded in order
                          (util.js: apiFetch + net, the only way to call the API;
                          pebble.js: the little Mav of a new chat;
                          voice.js: talking with Mav out loud, the big Mav;
                          agents.js: Settings → Agents)
  assets/css/style.css    the only style sheet (tokens and bundled fonts at the top)
  assets/fonts/           the three typefaces (OFL), never a font CDN
  server/mav_api.py       HTTP entry point and routes (a facade over the modules)
  server/mav_core.py      config, Postgres pool, JSON helpers, per-request user
  server/mav_engine.py    the engine as a service: status, restart, MCP, provider, defaults
  server/mav_stream.py    answers: engine event mirror, run registry, SSE
  server/mav_chat.py      sessions, titles, facts, revert/fork/compact, export
  server/prompt_general.md  the general prompt sent with every chat message
                          (say back the request in plain words, then the tools)
  server/prompt_voice.md  added to it on a call (talk at once, like a phone call)
  server/prompt_call_helpers.md  on a call: hand slow work to a helper ([[task: …]])
  server/prompt_helper.md the brief of a helper working in the background
  server/prompt_via.md    how each channel is treated (dictated, shared…)
  server/mav_helpers.py   helpers that work while Mav talks on a call
  server/mav_voice.py     who speaks (Piper by default, a voice server, the browser)
  server/mav_piper.py     Piper on this computer: finding, installing, voices
  server/piper_worker.py  run with Piper's own Python; keeps the voice loaded
  server/mav_router.py    fast vs main model per message (pure rules)
  server/mav_routines.py  routines, briefing, onboarding, actions, watch
  server/mav_agents.py    the coding agents: /api/agents/cli routes, a chat answered by one
  server/mav_store.py     memory, drafts, mail, usage, channels, calendars, backups
  server/mav_auth.py      sign-in, family accounts
  server/mav_fs.py        same helpers as bot/ocfs.py, for the server and its CLIs
  tools/fake_engine.py    a stand-in for opencode, used by every test
  tools/mav_code.py mav_memory.py   stdio MCP servers Mav installs into the engine
docs/                   website (index.html, styles.css, site.js), demo copy, brand, roadmap
  assets/mav.css|js       what the website and the docs share: tokens, fonts, buttons,
                          the theme, copying, the living Mav (setMavState)
  assets/screens/         real captures of the app (its demo), light and dark
  content/*.md            the documentation's sources (French); nav.json orders them
  docs/                   the built documentation (scripts/build-docs.py), docs.css/js by hand
  SITE.md                 the website's design decisions
scripts/                mav CLI, schema.sql, release helpers, demo build
tests/                  unittest + Playwright browser tests (tests/test_e2e_*.py)
```

## Rules the code follows

**Behaviour**
- Never break a feature. Every route, setting and screen has users; when you
  change one, keep the old shape working or migrate it.
- The web app answers even when Postgres or the engine is down: optional
  modules are imported in `try` blocks (`mav_core`), errors become messages.
- Family accounts are isolated. A member may only call routes listed in
  `MEMBER_GET` / `MEMBER_POST` (`mav_api.py`); routes about one chat go in
  `SESSION_GET` / `SESSION_POST` so ownership is checked. A new route is
  owner-only unless you add it there on purpose.
- Secrets stay owner-readable: write them with mode `0o600`; `_chown_user`
  never loosens a private file. Never log a key, never put one in a URL.

**Files**
- Shared files are written with `ocfs.write_json` / `mav_fs.write_json`
  (atomic, unique temp file). Never `path.write_text(json.dumps(...))`.
- Read-change-write of `opencode.json` happens inside
  `mav_fs.locked(path)` (re-entrant per thread). The installer, the Docker
  entrypoint and the web app all edit it.

**Engine (opencode)**
- Talk to it only through `mav_core.http_json` (it carries the engine
  password). Endpoints in use: `/session…`, `/session/{id}/message`,
  `prompt_async`, `abort`, `revert`, `fork`, `summarize`, `/event`, `/agent`,
  `/mcp`, `/config/providers`, `/global/health`.
- Answers are read from `EngineEvents`' mirror of `message.part.delta` /
  `message.part.updated` events; the messages endpoint shows a text being
  written as empty. Keep the polling fallback (`--legacy-events` engines).
- Mav's own background calls use the hidden `quick` agent (no tools).
- Behaviour every helper shares in a person's chat (open by saying back the
  request, plain words) goes in `prompt_general.md`, sent as the message's
  `system`; not in each helper, and never in the owner's own `AGENTS.md`.
  What depends on how the message came (a call, dictation, a share) goes in
  `prompt_via.md`, one `## <via>` section each (`mav_chat.VIAS`).
- Engine defaults are applied once and never override the owner's settings
  (`ensure_engine_defaults`).

**Agent runner (`runner/`)**
- It alone holds people's sign-ins and Git tokens. Mav passes requests on and
  never reads, stores or logs them; what an account may do is decided there.
- An agent's sign-in is the official program's own, in its own folder: never
  read it, copy it, or use it as an API key.
- Every command runs through `ar_sandbox`; no sandbox, no run. A token
  reaches a run by its environment and the credential helper, never by the
  prompt; everything an agent prints goes through `Redactor`.

**Front-end**
- No framework, no bundler. Scripts share one global scope and are loaded
  in the order of `index.html`; a new script goes before `app.js`.
- Element ids and the classes the scripts generate are contracts with the
  scripts and the browser tests. Rename one only with every use.
- The app must work in **demo mode** (served without the server, sample data
  in `app.js`): guard live calls with `LIVE` / `needLive()`. A real install
  never falls into the demo: it waits for Mav and says so.
- Call the API with `api.get` / `api.post` only (time limits, retries, the
  reconnect banner). A message the person typed is never dropped: if it
  cannot go, it stays, marked, with a way to send it again.
- Motion respects `prefers-reduced-motion` (CSS caps it; JS checks
  `REDUCED_MOTION` before animating).
- After any change in `dashboard/`, run `scripts/build-demo.sh` and commit
  `docs/demo/` (CI fails otherwise).
- Style: tokens on `:root` (light, dark by system, forced dark), 8 px grid,
  soft shapes, ember to act, saffron to signal. See `docs/BRAND.md`.

**Helpers (`agents/*.md`)**
- After changing one, commit, then run `scripts/agent-hashes.sh` and commit
  `agents/shipped.sha256` (installs update only unedited copies). It needs
  the full history: on a shallow clone, `git fetch --unshallow` first.
- Every helper may write only in `mav-files/` and none may run shell
  commands (`tests/test_files.py` checks it).

**Text**
- App strings are English (tests match them). The website and the docs
  (`docs/index.html`, `docs/content/*.md`) are French: plain, precise, no hype.
- The docs are built: edit `docs/content/*.md`, run `scripts/build-docs.py`,
  commit `docs/` (CI runs `scripts/build-docs.py --check`). Never edit
  `docs/docs/*.html` by hand; `docs/docs/docs.css|js` are hand-written.
- The website never claims what Mav does not do: scenes are marked as
  examples, screens are real captures (`docs/SITE.md`).
- Comments say why, in full sentences, next to the code they explain.
- Commits are Conventional Commits; the type decides the version
  (`feat!` major, `feat` minor, anything else patch; see `CONTRIBUTING.md`).

## Check a change

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r bot/requirements.txt playwright ruff shellcheck-py
ruff check --select F bot dashboard tests            # must stay clean
shellcheck -S warning install.sh get.sh run-opencode.sh scripts/* docker/entrypoint.sh tests/*.sh
for f in dashboard/assets/js/*.js dashboard/sw.js docs/site.js docs/assets/*.js docs/docs/docs.js; do node --check "$f"; done
MAV_TEST_PG_DSN="host=127.0.0.1 user=… dbname=…" python3 -m unittest discover -s tests
bash tests/test_next_version.sh && bash tests/test_cli.sh && bash tests/test_install.sh
scripts/build-demo.sh && git diff --exit-code docs/demo
```

- Browser tests (`tests/test_e2e_*.py`) need Playwright and Chromium; they
  skip otherwise. `MAV_E2E_CHROMIUM` points at a Chromium binary.
- Tests that need a database skip without `MAV_TEST_PG_DSN`.
- `test_family…test_5` resolves `example.org`: it fails in a sandbox
  without DNS. That is the environment, not the code.
- To try a change against the real engine, see
  [docs/agents/testing.md](docs/agents/testing.md) (opencode + a fake
  OpenAI-compatible model, no key needed).

## Where to look next

- [docs/agents/architecture.md](docs/agents/architecture.md): how a message
  travels, the event mirror, routing, the worker, storage.
- [docs/agents/recipes.md](docs/agents/recipes.md): add a route, a setting,
  a screen, a helper, a catalog connection, a routine kind.
- [docs/agents/testing.md](docs/agents/testing.md): the fake engine, the
  browser tests, running opencode for real.
- [docs/FEATURES.md](docs/FEATURES.md): the backlog, with pointers into the code.
