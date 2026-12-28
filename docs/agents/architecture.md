# Architecture

How Mav works inside, for agents changing it. Start with the map in
[AGENTS.md](../../AGENTS.md).

## A message, end to end

1. **The intent bar** (`dashboard/assets/js/desk.js`) guesses the form of
   what is typed (`detectIntent`): `ask`, `task`, `routine`, `watch`,
   `remember`. The chat form's submit handler (`chat.js`) calls
   `dispatchIntent(text)` first; only `ask` (or a slash command, or a message
   with files) goes on to `send()`.
   - `task` → `POST /api/actions/start` → `mav_routines.start_action`: a chat
     of its own, an `actions` row, `mav_stream.ask(...)` in a thread, a push
     when done.
   - `routine` → `editRoutine(draftRoutine(text))` (client-side parser in
     `routines.js`; the server's `ocroutine_nl.py` understands EN/FR/ES).
   - `watch` → the Keep an eye on form, prefilled.
   - `remember` → `POST /api/memory/fact/add`.
2. **`send()`** (`stream.js`) creates the chat if needed (`/api/session/new`),
   starts the answer with `POST /api/run/start` (the message in the body, so
   a pasted document is never too long), then reads it from
   `GET /api/stream?session=&from=0` (SSE). A message that cannot start
   stays in the thread, marked "Not sent", with Send again / Edit
   (`markUnsent`).
3. **`mav_api._run_start`** starts a `Run` (`mav_stream.start_run`): the
   answer runs in its own thread, detached from the browser. A client that
   comes back attaches with `?from=N` and gets the missed events replayed.
   (`GET /api/stream?prompt=…` still starts one too, for scripts.)
4. **`stream_answer`** (`mav_stream.py`) builds the prompt body: the parts
   (`mav_chat._parts`: images and PDFs as files, text files as text, the
   rest described), the agent (explicit > chat's > default), the model
   (chat's own > routed > default), memory as a hidden part at the start of
   a chat, the briefing context when there is one, and the **general
   prompt** (`dashboard/server/prompt_general.md`) as the engine's
   per-message `system` text: every helper first says back, in plain words,
   what is asked, before any tool call. It goes with a person's chats only
   (not Mav's own `raw_session` calls, not the routines). How the message
   came (`via`: typed, voice, dictation, share…) adds a hidden `[via: …]`
   part at the start of the message (a reloaded chat reads it back as
   `msg.via`) and that channel's section of `prompt_via.md` to `system`. On
   a call (`voice`), `prompt_voice.md` and `prompt_call_helpers.md` follow,
   the slow tools are turned off for the turn (`tools`), and the fast model
   speaks when routing is on. It checks the budget, then
   `POST /session/{id}/prompt_async`.
5. **Following the turn.** `ENGINE_EVENTS` keeps one connection to the
   engine's `/event` stream. Before the prompt is sent, the chat is
   `watch`ed: from then on the mirror applies `message.updated`,
   `message.part.updated` and `message.part.delta` to a local copy of the
   turn. The loop wakes on each event, reads the mirror (no HTTP), emits
   `delta`, `reset` (rare) and `tool` SSE events. It reads the engine's own
   copy (`GET /session/{id}/message?limit=30`) every 10 s, when the mirror is
   not trusted (a stream drop, a delta for an unknown part, an engine whose
   events carry no parts), and once more to confirm the end. It never takes
   back words already shown (the engine's copy of a text being written is
   empty until the part ends).
6. **The end** is the last assistant message's `finish` (anything but
   `tool-calls`), or an error with a completion time. Then: usage and speed
   are recorded (`ocusage`), `metrics` and `done` (with the engine's message
   ids, used by edit and fork) are sent, the exchange is remembered, and
   the title and learned facts are queued for when the engine is idle
   (`mav_chat.schedule_after_answer`, one call to the `quick` agent).

## Model routing

`mav_router.choose(prompt, files, turns)` returns `fast` or `main` with a
reason, from rules only (length, files, URLs, code, words that announce real
work in EN/FR/ES, conversation length). `mav_stream.route_for` applies it
when the owner turned routing on (`usage.json: routing = "auto"`) and set a
background model different from the main one. The route travels in the
`start` and `metrics` events and is shown under the answer. Never routed: a
chat with its own model, routines, Mav's internal calls.

## The engine and how Mav tunes it

- `run-opencode.sh` starts `opencode serve` with switches for an assistant:
  no `~/.claude` prompts or skills, no LSP downloads, no web UI, no file
  watcher, no sharing, no self-update (each can be overridden in
  `/etc/mav-server.env`).
- At start, the web app (`mav_api.main`) runs three idempotent steps, then
  restarts the engine once if one changed something:
  `mav_provider.tune` (fast thinking defaults for adaptive Claude models),
  `mav_engine.ensure_memory_tool` (the `memory` MCP server, which calls back
  into the web app with a token), `mav_engine.ensure_engine_defaults`
  (assistant as default agent, opencode's coding agents disabled, no share,
  no autoupdate — undone if the assistant helper is deleted).
- `agents/quick.md` is a hidden primary agent with no tools for titles,
  facts and summaries.
- Health is cached 2 s, the agent list 60 s, the systemd unit name once.

## The worker

`bot/mav_worker.py` runs three loops: the scheduler (`ocjobs.Scheduler`,
routines from `jobs.json`, with retries, conditions `occonditions.py`,
calendar triggers `occalendar.py`, events `ocevents.py`), the watch loop
(`ocwatch.py`: pages, prices, feeds, releases, news), and the interests
pass (`ocinterests.py`, `ocselfinit.py`, `ocpursuit.py`). A routine runs in
its chat `dash: Routine · <name>` through `prompt_async`, followed by the
event bus (`ocbus.py`) with a slow poll as backup, reading only the newest
100 messages. Results become notifications (`ocnotify.py`), ranked by
priority (`ocpriority.py`); below the person's level they wait for the
daily digest.

## The coding agents

`runner/agent_runner.py` is a separate service (its own Unix account, or its
own container and volume). The web app and the worker reach it through
`bot/occli.py` with a shared secret and the person's id (`X-Mav-User`); the
engine is never given that secret.

- **A chat turn**: `mav_stream.stream_answer` hands a turn over to
  `mav_agents.stream_chat` when the helper is `claude-code` or `codex`
  (`is_cli`). It starts a run, follows its events and sends the usual ones
  (`start`, `delta`, `tool`, `metrics`, `done`, `error`), plus `agent`
  (what it prepares, the branch it worked on). The engine does not have
  these turns: they are kept in `BOT_DIR/cli_turns/<chat>.json` and merged
  by time (`merge`); revert, fork, export and delete know about them. Whoever
  answers next is given what it missed (`context_for_engine`, `_transcript`).
- **A run** (`ar_runs.Run`): lock the workspace, update it from a clean
  mirror, new `agent/…` branch, start the program in the box, turn its JSON
  lines into events, kill the whole box at the end, on cancel or on time out.
- **Git tokens**: AES-256-GCM files, the key beside them, readable by the
  runner only. A *write* grant puts the token in the run's environment, with
  a credential helper that answers for the granted repositories only. A
  *read* grant, or a run in `read_only` mode, never gets a token that could
  write: the runner fetches for it. When the connection can give a token that
  only reads (`_can_only_read`), the agent gets that one.
- **Sign-in**: the program's own login runs in the box; the runner shows its
  link and passes the code on. Tests use pretend programs and a pretend
  GitHub (`tests/agents_support.py`).

## Storage

| Where | What |
| --- | --- |
| Postgres (`scripts/schema.sql`, applied by `mav_store.prepare_database`) | facts, conversations (exchanges), notifications, watch items, events, drafts, actions, documents |
| `BOT_DIR/*.json` | `jobs.json`, `jobs_state.json`, `auth.json`, `usage.json`, `dash_sessions.json` (chat metadata: owner, helper, model, pin, title lock), `push_subs.json`, channels, calendars, media index |
| `BOT_DIR/cli_turns/*.json` | the chat turns answered by a coding agent (private) |
| `/var/lib/mav-agents` (the runner's, or the `mav-agents` volume) | `state/agents.db` (connections, grants, runs), `secrets/`, `users/<id>/` (sign-ins, workspaces), `cli/` (the programs), `AGENTS.md`. Not in Mav's backup |
| `~/.config/opencode/` | `opencode.json` (model, providers, MCP, defaults), `AGENTS.md` (custom instructions), `agent/*.md` (helpers) |
| `~/.local/share/opencode/` | the engine's own database (`opencode.db`: chats) |
| `~/workspace/mav-files/` | files the helpers hand over (`[[file:…]]` cards) |

Every row and file that belongs to a person carries their id (`chat_id`,
`owner`, `user`); `mav_core.mine()` builds the SQL condition and
`mav_core.as_user()` sets who the current thread works for.

## The web app in the browser: staying up

- **Network** (`util.js`): `api.get` / `api.post` go through `apiFetch`:
  a time limit on every call (30 s / 120 s by default), reads tried again
  after a blip or a 502/503/504, actions never sent twice. `net` knows if
  Mav can be reached: a failed connection is checked on `/api/health`, the
  `#netBanner` shows while it fails, and `mav:back` tells the app to catch
  up (status, chats, running answers, the chat on screen).
- **Start** (`app.js: boot`): the demo only when the page says so
  (`<html data-demo>`, set by `scripts/build-demo.sh`) or when there is no
  Mav API at all (a static 404). A Mav that answers late is waited for,
  with a "Connecting" banner; a message sent meanwhile stays in the box.
- **Answers**: only the chat on screen keeps a connection (a browser has six
  per server). Leaving a chat mid-answer aborts it (`detachStream`); a
  light `/api/runs` check settles it (`watchDetached`); coming back replays
  it. A stream silent for a minute is picked up again (`consume`'s
  watchdog). Text is shown at a steady pace (`paintStream`), each step once
  the text before it is.
- **Rendering**: a markdown failure falls back to plain text (`safeMd`); an
  uncaught error shows one toast with Reload (`reportCrash`).
- **The little Mav** (`pebble.js`): the pebble on the message box of a new
  chat; on send it flies into the reply's avatar (`pebbleLaunch` /
  `pebbleLand`). Mav's own avatar is the same pebble (`agentAvatar`).
- **Talking out loud** (`voice.js`): a full-screen conversation. It hears
  with the browser's SpeechRecognition (or records for the voice server's
  transcription), sends with `send(text, {voice: turn})` so the run gets
  `voice: true` and `prompt_voice.md`, and speaks the answer a sentence at a
  time as `applyEvent` hands it over (`voiceHeard`), with Piper or a voice
  server (the browser's voice only when chosen, or when Piper cannot be set
  up), whose loudness drives the mouth and the ring of bars (`drawWave`).
  `turn` numbers make late events harmless. Like a phone call: the first
  words of a turn are said at once, a pre-made "hmm" fills a slow start
  (`armFiller`), talking over Mav cuts it off (`watchForBargeIn`, the cut
  sentence goes with the next words as `cut`), and the call checks in every
  2.5 s (`POST /api/voice/call`) to hear about its helpers.
  Browser tests simulate both sides with `tests/voice_stub.js`.
- **Helpers on a call** (`mav_helpers.py`): Mav's call turns write
  `[[task: …]]` for slow work; at the turn's end each one starts a helper in
  a chat of its own (`dash: helper: …`, left out of the list) with
  `prompt_helper.md`, the call so far and the person's memory. When it is
  done, the app takes its report as soon as nobody is talking (a run with
  `via: "task"` and its id, claimed once), and Mav tells it in a few words;
  with no call open, the server posts it into the chat itself.
- **Piper** (`mav_piper.py`): the server's own voice, offline, and the
  default one: `prepare(lang)` installs it and fetches the suggested man's
  voice for the app's language in the background (at start, and from
  `GET /api/voice?lang=`), unless `MAV_PIPER_AUTO=0`. Mav never
  imports Piper: it runs `piper_worker.py` with the Python that has it (its
  own `BOT_DIR/piper/venv`, `MAV_PIPER_PYTHON`, or a `pipx` install found
  through the `piper` script's first line), one JSON line per sentence, WAV
  back. The worker keeps the voice loaded and stops when idle. Voices are
  downloaded from Piper's list, checked by size and MD5. Tests fake Piper in
  a real virtualenv (`tests/piper_support.py`).
- **Fonts** are bundled (`assets/fonts`, OFL): no request to a font CDN.

## The web app's server

`mav_api.py` is the HTTP handler; every other name lives in exactly one
module and `mav_api.<name>` forwards to it (tests set `mav_api.JOBS_FILE`
and the like). Requests go through: `_guard` (session cookie), `_cross_site`
(Sec-Fetch-Site / Origin), `_permitted` (member lists, chat ownership), then
`_get` / `_post`. Static files are served from an allow-list of types with
ETags and gzip, under a strict Content-Security-Policy.
