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
| `voice` | booléen, facultatif | la question est posée [à voix haute](voix.md) : la réponse est écrite pour être entendue |
| `via` | texte, facultatif | [d'où vient le message](reponses.md#via) : `typed` (par défaut), `voice`, `dictation`, `share`, `suggestion`, `alert`, `task`, `api` |
| `task` | texte, facultatif | avec `via: "task"` pendant un appel : l'identifiant d'une [aide](voix.md#aides-de-fond) qui a fini ; son rapport remplace `prompt`, une seule fois |
| `cut` | texte, facultatif | pendant un appel : ce que Mav disait quand on lui a coupé la parole |

`409` si cette conversation a déjà une réponse en cours, ou si le rapport de cette aide a déjà été dit. Pendant un appel, l'événement `done` donne aussi `helpers`, les aides que Mav vient de lancer.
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
| `start` | l'aide, le nombre de souvenirs joints, et `route` : le modèle choisi par le routage, ou `{"kind": "fallback", "why", "model"}` quand le [modèle de secours](modeles.md#le-modele-de-secours) répond |
| `delta` | la suite du texte |
| `reset` | le texte entier, quand il a été réécrit (rare) |
| `tool` | une étape : nom, état, entrée, sortie, début, fin, et `at`, sa place dans le texte |
| `metrics` | délai du premier mot, durée totale, étapes, jetons lus et en cache |
| `check` | les [chiffres vérifiés](reponses.md#les-chiffres-verifies) : `checked`, `found`, `missing` ; seulement quand la réponse a lu des pages |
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
Crée une conversation. Corps facultatif : `{"agent": "researcher", "project": "prj_…"}`.
:::

:::endpoint POST /api/session/revert member
Reprend une question et ce qui suit (`{"id", "message"}`) ; renvoie son texte. C'est ce que font *Modifier* et *Régénérer*.
:::

:::endpoint POST /api/session/fork member
Une nouvelle conversation copiée de celle-ci, jusqu'à la réponse `message` si donnée.
:::

Autres actions sur une conversation, toutes `POST` avec `{"id": "…"}` : `rename` (`title`), `delete`, `pin`, `summary`, `compact`, `model` (`model`), `project` (`project`, vide pour la sortir de son projet). `GET /api/session/export?id=` donne une conversation en Markdown, `GET /api/sessions/export` toutes, dans un zip.

## Agents de code {#agents-cli}

Tout ce que fait **Réglages → Agents** ([la page](agents-abonnement.md)). `{agent}` vaut `claude` ou `codex`, `{git}` vaut `github` ou `gitlab`. Sans le service des agents, `GET /api/agents/cli` répond `{"available": false, "reason"}` et le reste `503`. Une route `PUT` accepte aussi `POST`. Aucune réponse ne contient de jeton.

:::endpoint GET /api/agents/cli member
Les agents : `status` (`not_installed`, `disconnected`, `starting`, `pending_user`, `verifying`, `connected`, `expired`, `error`), version, compte, réglages et modèles.
:::

:::endpoint POST /api/agents/cli/{agent}/connect/start member
Commence la connexion : `{"flow_id", "url", "code", "needs_code"}`. Avec `needs_code`, renvoyez le code de la page à `connect/complete` (`{"flow_id", "code"}`). `disconnect` efface les identifiants, `test` pose une question d'un mot.
:::

:::endpoint PUT /api/agents/cli/config member
Vos réglages d'un agent : `{"provider", "settings": {"model", "workspace", "reasoning_effort", "sandbox_mode", "timeout_s", "fallback_model", "enabled"}}`. Propriétaire : `"scope": "everybody"` pour tout le monde, et `{"global": {"gitlab_url", "gitlab_ca", "github_client_id"}}`. L'adresse de GitLab est vérifiée avant d'être gardée ; `"gitlab_force": true` la garde même s'il ne répond pas.
:::

:::endpoint POST /api/agents/cli/runs/start member
Lance une tâche : `{"provider", "prompt", "model", "workspace"}`, où `workspace` est `github:compte/depot`, `gitlab:groupe/projet` ou `none`. Renvoie `{"id"}`.
:::

:::endpoint GET /api/agents/cli/runs/{id}/stream?from={n} member
Le déroulé d'une tâche, en *Server-Sent Events* : `status`, `notice`, `delta`, `tool`, `model`, `workspace`, puis `done` ou `error`. `POST …/runs/{id}/cancel` l'arrête, `GET …/runs` donne les dernières.
:::

:::endpoint GET /api/agents/cli/usage member
Les limites des abonnements et les jetons dépensés : `{"providers": {"claude": {"connected", "status", "plan", "windows": [{"key", "label", "pct", "resets_at"}], "error"}, "codex": …}, "days": [{"day", "claude", "codex", "claude_runs", "codex_runs"}], "totals": {"claude": {"today", "week"}, …}}`. `?refresh=1` relit les limites chez le fournisseur ; sinon elles sont gardées deux minutes.
:::

:::endpoint POST /api/agents/cli/integrations/{git}/connect/start member
Connecte un compte : `{"mode": "pat", "token", "label"}`. Autres modes : `oauth` (code à taper, suivi de `connect/complete`), `github_app`, `bot`. Aussi `rotate` et `disconnect` (`{"id"}`), et `GET …/{git}/repos?connection=`.
:::

:::endpoint POST /api/agents/cli/grants member
Ouvre des dépôts à un agent : `{"agent": "claude-code", "provider": "github", "connection", "repos": [], "mode": "read" | "write", "days"}`. `{"action": "revoke", "id"}` les reprend.
:::

`GET` et `POST /api/agents/cli/workspaces` : les copies de dépôts (`{"action": "clone", "ref": "github:compte/depot"}`, `update` ou `delete` avec `id`). `GET /api/agents/cli/agents-md` : les instructions communes ; `PUT` (`{"text"}`), propriétaire. `POST /api/agents/cli/{agent}/install` (`{"version"}`), propriétaire. `GET /api/agents/cli/secrets/status` : le chiffrement est-il en place.

Dans une conversation, `agent` vaut `claude-code` ou `codex` sur `/api/run/start`. `POST /api/session/model` prend alors `{"id", "model": "claude-code/opus", "workspace"}`, et le flux ajoute l'événement `agent` (`kind` : `status`, `notice`, `workspace`).

## Projets

:::endpoint GET /api/projects member
Vos [projets](projets.md) : `id`, `name`, `context`, et `chats`, le nombre de conversations qu'il réunit.
:::

:::endpoint POST /api/projects/save member
Crée un projet (`{"name", "context"}`) ou le modifie (avec `id`). Le contexte, 4 000 caractères au plus, accompagne chaque message des conversations du projet.
:::

`POST /api/projects/delete` (`{"id"}`) supprime un projet ; ses conversations restent, hors projet.

## Tâches, routines, webhooks

:::endpoint POST /api/actions/start owner
Délègue une tâche de fond : `{"prompt", "name", "agent"}`. Elle a sa conversation, apparaît dans *En cours* et prévient à la fin.
:::

:::endpoint GET /api/jobs member
Vos routines, avec leur prochaine exécution. `POST /api/job/save` crée ou modifie, `job/run` lance maintenant, `job/toggle` met en pause, `job/delete` supprime.

Une routine **ponctuelle** a `"mode": "once"` et `"at": "2026-03-12 09:00"` ; avec `"kind": "reminder"`, c'est un [rappel](routines.md#rappels) remis tel quel, sans modèle. Un [objectif](routines.md#objectifs) a `"kind": "goal"` et `"goal_by": "2026-12-31"`.
:::

:::endpoint POST /api/hooks/event public
Déclenche les routines en mode *événement* dont le type correspond. Le jeton vient de **Réglages → Général → Webhook**.

```json
{"token": "…", "kind": "colis", "payload": {"statut": "livré"}}
```
:::

## Voix

:::endpoint GET /api/voice member
Pour tous : `{"speaks", "listens", "voice", "engine"}`, qui parle (`piper`, `server`, `browser`) et s'il sait écouter ; avec Piper, aussi `langs` (les langues qu'il parle) et `voices` (la voix de chacune). `?lang=fr-FR` : si Piper ne parle pas encore cette langue, Mav le prépare (installation, voix) et `preparing` dit où il en est (`state` : `installing`, `downloading`, `ready`, `failed`, `off` ; `done` et `total` pendant un téléchargement). `?warm=fr-FR` fait la même chose et charge tout de suite la voix de cette langue. Le propriétaire reçoit en plus les réglages du [serveur de voix](voix.md#serveur-de-voix) (sans la clé), les modèles prêts à l'emploi, et ce même état dans `status`.
:::

:::endpoint POST /api/voice/speech member
`{"text": "…", "lang": "fr-FR", "rate": 1.2}` (1 200 caractères au plus) : l'audio de ce texte. Avec Piper, en `audio/wav`, dans la voix choisie pour `lang` ; avec un serveur, en `audio/mpeg` le plus souvent. `rate` (0,5 à 2) est la vitesse choisie sur l'appareil. `400` avec `error` si personne ne peut le dire.
:::

:::endpoint POST /api/voice/transcribe member
`{"audio": "<base64>", "mime": "audio/webm", "lang": "fr-FR"}` : `{"text": "…"}`, ce qui a été dit, écrit par le serveur de transcription.
:::

`POST /api/voice/save` (propriétaire) : `{"engine"}` choisit qui parle ; `{"base_url", "api_key", "speech_model", "voice", "speed", "transcribe_model"}`, donnés ensemble, règlent le serveur ; `api_key` absent garde la clé, vide l'efface.

### Pendant un appel

| Route | Ce qu'elle fait |
| --- | --- |
| `POST /api/voice/call` | `{"session", "phase", "heard"}`, toutes les quelques secondes pendant un appel : où en est la personne (`listening`, `speaking`…, `heard` si elle parle) ; répond `{"helpers": […]}`. `{"session", "end": true}` raccroche. |
| `GET /api/helpers?session={id}` | Les aides de cette conversation : `id`, `session` (sa propre conversation), `title`, `task`, `state` (`running`, `done`, `error`, `stopped`), `delivered`, et `report` une fois fini |
| `POST /api/helpers/stop` | `{"session", "id"}` : arrête une aide |

### Piper

Tout est réservé au propriétaire.

| Route | Ce qu'elle fait |
| --- | --- |
| `GET /api/voice/piper` | L'état : `runtime` (où est Piper, sa version), `install` (`state`, `error`, `hint`, `log`), `installed`, `catalog`, `downloads` (`state`, `done`, `total`, `error`), `suggested`, `chosen`, `keys` (la voix de chaque langue) |
| `POST /api/voice/piper/install` | Installe Piper dans `piper/venv`, en arrière-plan |
| `POST /api/voice/piper/download` | `{"key": "fr_FR-tom-medium"}` : télécharge une voix de la liste, en arrière-plan |
| `POST /api/voice/piper/remove` | `{"key"}` : retire une voix, ou arrête son téléchargement |
| `POST /api/voice/piper/use` | `{"key", "lang", "speaker"}` : la voix (et la personne) d'une langue ; Piper devient la voix de Mav |

## Mémoire et surveillance

:::endpoint GET /api/memory member
Les faits et les échanges retenus, et `reviewed_until`, la date de la dernière [relecture](memoire.md#la-relecture-de-la-semaine). `POST /api/memory/fact/add` (`{"fact"}`), `fact/update` (`{"id", "fact"}`), `fact/delete`, `exchange/delete`, `review` (tout ce qui précède est relu), `forget` (tout).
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

:::endpoint POST /api/usage/fallback owner
Le [modèle de secours](modeles.md#le-modele-de-secours) : `{"model": "ollama/llama3.1", "ollama_url": "http://localhost:11434"}`, l'adresse étant facultative. Un `model` vide le retire. `restart` vaut `true` quand le moteur doit redémarrer pour la nouvelle connexion Ollama.
:::

:::endpoint GET /api/metrics owner
Le format Prometheus : moteur et base joignables, réponses en cours, routines, coût du mois.
:::

La liste complète des routes, réglages compris, est tenue à jour dans [`dashboard/README.md`](https://github.com/SoaOaoS/mav/blob/main/dashboard/README.md#server-server).
