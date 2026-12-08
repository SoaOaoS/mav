---
title: API HTTP
nav: API HTTP
description: Tout ce que fait l'application passe par une API JSON que vous pouvez scripter. Se connecter, démarrer une réponse, lire son flux, piloter conversations, routines, surveillances et mémoire.
replaces: api>conventions
---

## Conventions

- Base : l'adresse de votre Mav, par exemple `http://mav.local:8787`. Toutes les routes commencent par `/api/`.
- Corps et réponses en **JSON**. Une erreur que vous pouvez corriger répond `400` avec `{"ok": false, "error": "…"}`.
- Chaque route demande la **session** de l'application, sauf `/api/auth/*`, `/api/health` et `/api/hooks/*`.
- Chaque route est marquée **propriétaire**, **membres** (aussi accessible aux comptes famille, chacun sur ses propres données) ou **public**.
- Les requêtes venues d'un autre site, d'après `Sec-Fetch-Site` et `Origin`, sont refusées. Un script en ligne de commande n'envoie pas ces en-têtes et passe.

## Se connecter depuis un script

```bash
MAV=http://mav.local:8787
curl -s -c mav.cookies -X POST "$MAV/api/auth/login" \
  -H 'Content-Type: application/json' -d '{"password": "votre-mot-de-passe"}'
curl -s -b mav.cookies "$MAV/api/status"
```

Le cookie `mav_session` vaut 30 jours. Avec des comptes famille, ajoutez `"name"` à la connexion.

## Une réponse, de bout en bout

```bash
SID=$(curl -s -b mav.cookies -X POST "$MAV/api/session/new" -d '{}' | jq -r .id)
curl -s -b mav.cookies -X POST "$MAV/api/run/start" \
  -d "{\"session\": \"$SID\", \"prompt\": \"Quel temps fait-il à Lyon ?\"}"
curl -sN -b mav.cookies "$MAV/api/stream?session=$SID&from=0"
```

:::endpoint POST /api/run/start member
Démarre une réponse dans la conversation `session`. Le message voyage dans le corps : un long texte collé passe. La réponse tourne côté serveur, détachée du client.

| Champ | Type | |
| --- | --- | --- |
| `session` | texte | l'identifiant de la conversation |
| `prompt` | texte | le message |
| `agent` | texte, facultatif | l'aide qui répond (`assistant`, `researcher`…) |
| `files` | liste, facultatif | pièces jointes déjà envoyées par `/api/upload` : `{url, mime, filename}` |

`409` si cette conversation a déjà une réponse en cours.
:::

:::endpoint GET /api/stream?session={id}&from={n} member
Le flux de la réponse, en *Server-Sent Events*. `from` est le nombre d'événements déjà reçus : une connexion coupée reprend exactement où elle en était. Une ligne `: ping` toutes les 20 secondes garde la connexion ouverte.

```sse
event: start
data: {"session": "ses_4e86b5", "agent": "assistant", "recalled": 1}

event: delta
data: {"delta": "Vous voulez savoir quel temps il fait à Lyon. Je regarde"}

event: tool
data: {"id": "call_1", "name": "webfetch", "status": "completed", "detail": "wttr.in", "at": 54}

event: done
data: {"session": "ses_4e86b5", "text": "…", "interrupted": false}
```

| Événement | Contenu |
| --- | --- |
| `start` | l'aide, le nombre de souvenirs joints, le modèle choisi par le routage |
| `delta` | la suite du texte |
| `reset` | le texte entier, quand il a été réécrit (rare) |
| `tool` | une étape : nom, état, entrée, sortie, début, fin, et `at`, sa place dans le texte |
| `metrics` | délai du premier mot, durée totale, étapes, jetons lus et en cache |
| `done` | le texte final, et les identifiants des messages côté moteur |
| `error` | `message`, compréhensible tel quel |
:::

:::endpoint POST /api/run/stop member
Arrête la réponse en cours de la conversation `{"id": "…"}`. Le texte déjà écrit est gardé.
:::

:::endpoint GET /api/runs member
Les réponses en cours, toutes conversations confondues.
:::

## Conversations

:::endpoint GET /api/sessions member
Vos conversations, les plus récentes d'abord : titre, aide, épinglée, routine.
:::

:::endpoint GET /api/session?id={id} member
Les messages d'une conversation, un par tour, avec leurs étapes. `running` vaut `true` pendant une réponse.
:::

:::endpoint POST /api/session/new member
Crée une conversation. Corps facultatif : `{"agent": "researcher"}`.
:::

:::endpoint POST /api/session/revert member
Reprend une question et ce qui suit (`{"id", "message"}`) ; renvoie son texte. C'est ce que font *Modifier* et *Régénérer*.
:::

:::endpoint POST /api/session/fork member
Une nouvelle conversation copiée de celle-ci, jusqu'à la réponse `message` si donnée.
:::

Autres actions sur une conversation, toutes `POST` avec `{"id": "…"}` : `rename` (`title`), `delete`, `pin`, `summary`, `compact`, `model` (`model`). `GET /api/session/export?id=` donne une conversation en Markdown, `GET /api/sessions/export` toutes, dans un zip.

## Tâches, routines, webhooks

:::endpoint POST /api/actions/start owner
Délègue une tâche de fond : `{"prompt", "name", "agent"}`. Elle a sa conversation, apparaît dans *En cours* et prévient à la fin.
:::

:::endpoint GET /api/jobs member
Vos routines, avec leur prochaine exécution. `POST /api/job/save` crée ou modifie, `job/run` lance maintenant, `job/toggle` met en pause, `job/delete` supprime.
:::

:::endpoint POST /api/hooks/event public
Déclenche les routines en mode *événement* dont le type correspond. Le jeton vient de **Réglages → Général → Webhook**.

```json
{"token": "…", "kind": "colis", "payload": {"statut": "livré"}}
```
:::

## Mémoire et surveillance

:::endpoint GET /api/memory member
Les faits et les échanges retenus. `POST /api/memory/fact/add` (`{"fact"}`), `fact/delete`, `exchange/delete`, `forget` (tout).
:::

:::endpoint GET /api/watch member
Vos surveillances. `POST /api/watch/add` (`{"kind": "web" | "price" | "news" | "rss" | "github", "target", …}`), `watch/remove`.
:::

## Système

:::endpoint GET /api/health public
`{"ok": true}` dès que l'application répond. Sert aux sondes de santé.
:::

:::endpoint GET /api/status member
L'état du moteur (`agent_online`), le modèle, le fournisseur, les compteurs.
:::

:::endpoint GET /api/metrics owner
Le format Prometheus : moteur et base joignables, réponses en cours, routines, coût du mois.
:::

La liste complète des routes, réglages compris, est tenue à jour dans [`dashboard/README.md`](https://github.com/SoaOaoS/mav/blob/main/dashboard/README.md#server-server).
