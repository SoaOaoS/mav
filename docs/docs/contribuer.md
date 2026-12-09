---
title: Contribuer
nav: Contribuer
description: Mav est un projet libre. Préparer une machine de développement, travailler sans modèle grâce au faux moteur, lancer les tests et proposer une modification.
---

Python sans framework côté serveur, JavaScript sans outil de construction côté navigateur, un faux moteur pour travailler sans modèle, des tests pour chaque fonction. La liste des idées en attente est dans [`docs/FEATURES.md`](https://github.com/SoaOaoS/mav/blob/main/docs/FEATURES.md) : prenez-en une, et dites-le dans une issue.

## Préparer la machine

```bash
git clone https://github.com/SoaOaoS/mav.git && cd mav
python3 -m venv .venv && . .venv/bin/activate
pip install -r bot/requirements.txt playwright ruff shellcheck-py
```

## Lancer l'application sans modèle

Le faux moteur, `dashboard/tools/fake_engine.py`, imite les routes d'opencode dont Mav se sert, avec des réponses toutes faites et un vrai flux d'événements.

```bash
python3 dashboard/tools/fake_engine.py --port 4096 &
cd dashboard/server && OPENCODE_URL=http://127.0.0.1:4096 MAV_STATIC="$PWD/.." \
  BOT_DIR=/tmp/mav MAV_API_PORT=8787 MAV_API_BIND=127.0.0.1 python3 mav_api.py
```

Ouvrez `http://127.0.0.1:8787`. Un message contenant « research » répond en plusieurs étapes, avec des outils ; `--word-delay` règle la vitesse.

## Les vérifications

La CI lance les mêmes ; lancez-les avant d'ouvrir une pull request :

```bash
ruff check --select F bot dashboard tests
for f in dashboard/assets/js/*.js dashboard/sw.js docs/site.js docs/assets/*.js docs/docs/docs.js; do node --check "$f"; done
python3 -m unittest discover -s tests          # dont les tests navigateur (Playwright)
scripts/build-docs.py --check                  # la documentation est à jour
```

- Une modification dans `dashboard/` ? `scripts/build-demo.sh`, et commitez `docs/demo/`.
- Une aide modifiée dans `agents/` ? Commitez, lancez `scripts/agent-hashes.sh`, commitez `agents/shipped.sha256`.
- Une page de documentation ? Éditez `docs/content/*.md`, lancez `scripts/build-docs.py`, commitez `docs/`.

## Les messages de commit

Chaque modification de la branche principale publie une version calculée à partir des messages, au format [Conventional Commits](https://www.conventionalcommits.org/fr/) :

```text
feat(routines): routines hebdomadaires aux jours choisis   → version mineure
fix(memory): ne pas retenir deux fois le même fait          → correctif
feat!: changer le format des sauvegardes                    → version majeure
```

`scripts/next-version.sh --explain` montre la prochaine version.
