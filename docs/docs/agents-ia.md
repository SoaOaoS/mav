---
title: Pour les agents IA
nav: Pour les agents IA
description: Donner Mav à lire à un modèle, et faire modifier son code par un agent sans rien casser.
---

## Lire la documentation

| Fichier | Pour |
| --- | --- |
| [`/llms.txt`](https://getmav.dev/llms.txt) | L'index de la documentation, au format [llms.txt](https://llmstxt.org) : une ligne par page, avec son lien Markdown. |
| [`/llms-full.txt`](https://getmav.dev/llms-full.txt) | Toute la documentation en un seul fichier Markdown. |
| `/docs/<page>.md` | Une page en Markdown : remplacez `.html` par `.md` dans l'adresse. |

Chaque page a aussi un bouton **Copier en Markdown**, prêt à coller dans une conversation.

## Modifier le code

Un agent qui travaille sur le dépôt commence par [`AGENTS.md`](https://github.com/SoaOaoS/mav/blob/main/AGENTS.md) : la carte du code, les règles qu'il suit et les vérifications à lancer. Le détail est dans [`docs/agents/`](https://github.com/SoaOaoS/mav/tree/main/docs/agents) : l'architecture, les recettes (ajouter une route, un réglage, un écran, une aide, une connexion) et les tests.

> [!NOTE] Les cinq oublis les plus fréquents
> Écrire un fichier partagé autrement que par `write_json` ; ajouter une route sans décider qui peut l'appeler ; oublier `scripts/build-demo.sh` après un changement dans `dashboard/` ; oublier `scripts/agent-hashes.sh` après un changement d'aide ; renommer un identifiant dont dépendent les tests.
