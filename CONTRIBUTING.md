# Contributing to Mav

Mav is an open-source, community project. Fixes, helpers, connections,
translations and features are all welcome. The backlog is
[docs/FEATURES.md](docs/FEATURES.md): pick an entry and say so in an issue.
How the code is organised and the rules it follows are in
[AGENTS.md](AGENTS.md) and [docs/agents/](docs/agents/) — written for AI
agents, useful to anyone.

## Commit messages decide the version

Every push to `main` is released automatically with a semantic version
computed from the commit messages since the last tag
(`scripts/next-version.sh`). Write them as
[Conventional Commits](https://www.conventionalcommits.org):

```
feat(routines): weekly routines on chosen days      → minor release
fix(memory): don't store the same fact twice         → patch release
docs: explain connections                            → patch release
feat!: change the backup format                      → major release
```

A `BREAKING CHANGE:` footer also makes a major release. Preview the next
version with `scripts/next-version.sh --explain`.

## Before opening a pull request

CI runs the same checks; run them locally first:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r bot/requirements.txt playwright ruff shellcheck-py
ruff check --select F bot dashboard tests
shellcheck -S warning install.sh get.sh run-opencode.sh scripts/mav scripts/*.sh docker/entrypoint.sh tests/*.sh
for f in dashboard/assets/js/*.js dashboard/sw.js docs/site.js docs/assets/*.js docs/docs/docs.js; do node --check "$f"; done
bash tests/test_next_version.sh && bash tests/test_cli.sh && bash tests/test_install.sh
python3 -m unittest discover -s tests
```

- Changed something in `dashboard/`? Run `scripts/build-demo.sh` and commit
  `docs/demo/`.
- Changed a helper in `agents/`? Commit, run `scripts/agent-hashes.sh`, commit
  `agents/shipped.sha256`.
- Changed the documentation? Edit `docs/content/*.md`, run
  `scripts/build-docs.py`, commit `docs/`.
- A new screen or interaction? Add a browser test (`tests/test_e2e_*.py`).

To work on the web app without a model, see
[docs/agents/testing.md](docs/agents/testing.md) (`dashboard/tools/fake_engine.py`).
