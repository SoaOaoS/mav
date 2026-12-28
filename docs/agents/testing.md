# Testing

## The suites

| Command | What it covers |
| --- | --- |
| `python3 -m unittest discover -s tests` | everything below that is Python |
| `tests/test_units.py` | pure parts: schedules, parsing, catalog, provider, memory recall… |
| `tests/test_chat_stream.py` | answers against the fake engine: the event mirror, the polling fallback, tool steps, metrics |
| `tests/test_chat_power.py` | revert, fork, compact, a model per chat, export, metrics, web search switch |
| `tests/test_router.py` | model routing rules and their use |
| `tests/test_engine_tuning.py` | engine defaults, the quick helper, locked edits, caches, launcher switches |
| `tests/test_core_fixes.py` | atomic writes, private permissions, auth cache, input parsing |
| `tests/test_family.py`, `test_auth.py`, `test_security.py` | isolation, sign-in, the HTTP guards |
| `tests/test_agent_runner.py`, `test_agents_chat.py` | the coding agents: the runner alone, then through the web app, with pretend programs in the real sandbox (needs bubblewrap, git, `runner/requirements.txt`; skipped without) |
| `tests/test_e2e_*.py` | the real web app in Chromium (Playwright) against the fake engine |
| `tests/*.sh` | the CLI, the installer (dry), versioning, Postgres with Docker |

Database tests need `MAV_TEST_PG_DSN` pointing at an empty database; a
throwaway one:

```bash
initdb -D /tmp/pg -A trust -U postgres && pg_ctl -D /tmp/pg -o "-p 5432" start
psql -h 127.0.0.1 -U postgres -c "create user mavtest password 'mavtest' superuser" -c "create database mavtest owner mavtest"
export MAV_TEST_PG_DSN="host=127.0.0.1 port=5432 user=mavtest password=mavtest dbname=mavtest"
```

## The fake engine

`dashboard/tools/fake_engine.py` implements the opencode endpoints Mav uses,
with canned answers. It sends opencode 1.x events (texts as
`message.part.delta`, empty when read back until finished);
`--legacy-events` sends the older info-only events. A prompt with
"research" (or `--multi-step`) answers in two steps with tool calls.
`--word-delay` sets the streaming speed. It also knows `revert`, `fork`,
`summarize`, `/config/providers` and `?search=`.

Run the app on it, without any model:

```bash
python3 dashboard/tools/fake_engine.py --port 4096 &
cd dashboard/server && OPENCODE_URL=http://127.0.0.1:4096 MAV_STATIC="$PWD/.." \
  BOT_DIR=/tmp/mav MAV_API_PORT=8787 MAV_API_BIND=127.0.0.1 python3 mav_api.py
```

## The real engine, without a key

To check a change against opencode itself, give it a fake OpenAI-compatible
model. `dashboard/tools/fake_openai.py` answers "OK" and logs what the
engine sends (sizes, tools, system prompt):

```bash
npm install --prefix /tmp/oc opencode-ai@1.18.35
python3 dashboard/tools/fake_openai.py 4988 /tmp/requests.log &
mkdir -p /tmp/och/.config/opencode/agent && cp agents/*.md /tmp/och/.config/opencode/agent/
cat > /tmp/och/.config/opencode/opencode.json <<'EOF'
{"provider": {"fake": {"npm": "@ai-sdk/openai-compatible",
  "options": {"baseURL": "http://127.0.0.1:4988/v1", "apiKey": "x"},
  "models": {"m": {"name": "m"}}}}, "model": "fake/m"}
EOF
HOME=/tmp/och MAV_OPENCODE_PORT=4196 MAV_OPENCODE_BIN=/tmp/oc/node_modules/.bin/opencode ./run-opencode.sh &
```

Then point `OPENCODE_URL` at `http://127.0.0.1:4196`. To see word-by-word
streaming, make the fake model answer slowly (a few words with a sleep
between them).

## Browser tests

`tests/e2e_support.py` starts the fake engine and the real web app on a
temporary `BOT_DIR`, and Chromium through Playwright
(`MAV_E2E_CHROMIUM` or `/opt/pw-browsers/chromium` when present). The page's
CSP forbids `eval`, so contexts bypass it (`test_e2e_csp.py` checks the app
under the real policy). Use `wait_or_explain` for slow steps: on timeout it
says what the page and the server saw.

## Known environment failures

`test_family.FamilyIsolationTest.test_5…` resolves `example.org`: without
DNS it fails. Docker-only scripts (`tests/test_postgres.sh`) skip without
Docker.
