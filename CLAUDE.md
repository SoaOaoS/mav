# CLAUDE.md

Read [AGENTS.md](AGENTS.md) first: it is the guide for any agent working on
this repository (map, rules, checks). The detailed guides are in
[docs/agents/](docs/agents/).

The five things most often missed:

1. Shared JSON files are written with `ocfs.write_json` / `mav_fs.write_json`,
   and `opencode.json` is edited inside `mav_fs.locked(...)`.
2. A new API route is owner-only unless it is added to `MEMBER_GET` /
   `MEMBER_POST`; a route about one chat goes in `SESSION_GET` / `SESSION_POST`.
3. After a change in `dashboard/`: `scripts/build-demo.sh`, commit `docs/demo/`.
4. After a change in `agents/`: commit, `scripts/agent-hashes.sh`, commit again.
5. Element ids in `dashboard/index.html` are used by the scripts and the
   browser tests: keep them.

Quick check: `ruff check --select F bot dashboard tests` then
`python3 -m unittest discover -s tests`.
