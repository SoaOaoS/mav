# Recipes

Step-by-step changes that come up often. Each one ends with its checks.

## Add an API route

1. Put the logic in the module that owns the area (`mav_chat`, `mav_store`,
   `mav_routines`, `mav_engine`…), add the name to that module's `__all__`.
2. Wire it in `mav_api.py` (`_get` or `_post`). Return `{"ok": False,
   "error": "…"}` with a 400 for a refusal people can fix; never let an
   exception escape (the handler turns it into a 500).
3. Decide who may call it: owner-only by default; add it to `MEMBER_GET` /
   `MEMBER_POST` for family members; add it to `SESSION_GET` /
   `SESSION_POST` (with the name of the field that holds the chat id) if it
   acts on one chat.
4. Document it in the routes table of `dashboard/README.md` (and in
   `docs/content/api.md` if people would script it, then `scripts/build-docs.py`).
5. Test it: a unit test calling the module function, and for a route that a
   member can reach, a case in `tests/test_family.py`.

## Add a setting

- Stored per install: in `usage.json` (`bot/ocusage.py`) for model/cost
  settings, in an env file through `mav_provider.set_env` for engine
  switches (then `restart_engine()`), in `opencode.json` through
  `write_engine_config` inside `mav_fs.locked`.
- UI: a `.setting-row` in the right Settings panel of `index.html`, with a
  `.switch` (`role="switch"`, `aria-checked`) or a `.segmented`; the loader
  in `settings.js` (`openSettingsTab` → the panel's loader), guarded by
  `LIVE` for demo mode.

## Add a screen or a part of one

- Markup in `index.html` with stable ids; logic in the script that owns the
  area (or a new `assets/js/<area>.js` loaded before `app.js`, listed in
  `dashboard/README.md`).
- Style with the existing tokens and components (`.card`, `.list`, `.btn`,
  `.chip`, `.badge`, `.setting-row`…). Lists live in one rounded panel with
  hairline rows; no card walls.
- Demo mode: give it sample data in `app.js` (`DEMO_CHATS`) so the public
  demo shows it.
- `scripts/build-demo.sh`, commit `docs/demo/`. Add a browser test when it
  is interactive (`tests/test_e2e_*.py`, see `tests/e2e_support.py`).

## Add an intent (a new form in the intent bar)

`desk.js`: add it to `INTENTS` (label, icon, why), teach `detectIntent` its
pattern (keep the order: the most specific first), handle it in
`dispatchIntent`. Update the table in `docs/content/aujourdhui.md` (then `scripts/build-docs.py`) and
`tests/test_e2e_desk.py`.

## Add or change a helper

1. Edit or create `agents/<name>.md` (frontmatter: `description`, `mode`,
   `permission`). A closed list (`"*": deny` first) keeps the prompt small.
   It may write only in `mav-files/`, never run `bash`.
2. Commit, run `scripts/agent-hashes.sh`, commit `agents/shipped.sha256`.
3. If it is one of the everyday helpers, add it to `PRIMARY_AGENTS`
   (`mav_core.py`) and give it a colour in `agentColor()` (`util.js`).

## Add a connection to the catalog

`dashboard/mcp-catalog.json`: an item with `id`, `name`, `category`,
`description`, `type` (`local` with `command` and `runtime`, or `remote`
with `url`), `inputs` (each `key`, `label`, `required`, `secret`), `steps`
(how to get the key), `cost`, `docs`. Values are filled into `{{key}}`.
Run `python3 -m json.tool dashboard/mcp-catalog.json` and the catalog tests
(`tests/test_units.py: Catalog`).

## Add a kind of routine schedule

`bot/ocjobs.py` (validation and the next-run logic), the form in
`routines.js` (`editRoutine`, the `data-modes` segmented control, the
`when-row` fields), `mav_routines._schedule_from_payload`, and
`nextRunOf()` in `desk.js` if Today should show it under Coming up.
Tests: `tests/test_units.py` (`FlexibleSchedules`, `Routines`).

## Change the engine version

Bump `OPENCODE_VERSION` in both `Dockerfile` and `install.sh`
(`tests/test_units.py: EngineVersion` checks they match). Then run the
real-engine checks in [testing.md](testing.md): the event names
(`message.part.delta`, `message.part.updated`), `?limit=`, `revert`, `fork`,
`summarize`, hidden agents and `agent.<name>.disable` must still behave.
