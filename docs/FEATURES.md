# Fonctions à ajouter

La liste ouverte de ce qui manque à Mav, par thème. Chaque entrée dit
pourquoi, combien d'effort, et où commencer dans le code. Une pull request
par entrée, avec ses tests ; prenez-en une et dites-le dans une issue.

Effort : **S** quelques jours · **M** une à deux semaines · **L** un vrai chantier.

## Déléguer mieux

| # | Fonction | Pourquoi | Effort | Où commencer |
| --- | --- | --- | --- | --- |
| D1 | **Plan avant exécution** pour une tâche déléguée : Mav propose 3 à 5 étapes, vous validez ou corrigez, puis il lance. | On délègue plus volontiers ce qu'on a vu venir. | M | `mav_routines.start_action`, `desk.js` (`delegateFromBar`), un agent `planner` en mode plan |
| D2 | **File d'approbation unique** : envoyer, supprimer, payer passent par « À décider », approuvables depuis la notification, avec « toujours autoriser ». | Aucune action sensible sans accord. | M | permissions d'opencode (`GET /permission`, `POST /permission/{id}/reply`), `ocnotify.py`, `desk.js` |
| D3 | **Questions à choix** : quand une précision change tout, Mav pose une question avec des boutons au lieu de deviner. | Moins d'allers-retours. | S | `OPENCODE_ENABLE_QUESTION_TOOL`, routes `/question/*` du moteur, `stream.js` |
| D4 | **Cascade de modèles** : si le modèle rapide échoue ou hésite, Mav relance seul sur le principal et le dit. | Le routage sans le risque. | S | `mav_stream.stream_answer`, `mav_router.py` |
| D5 | **Routage appris** : une réponse régénérée ou corrigée compte contre le modèle qui l'a écrite ; les seuils s'ajustent par personne. | Les règles fixes ne conviennent pas à tous. | M | `mav_router.py`, `ocusage.py` (signaux), `chat.js` (`regenerate`) |
| D6 | **Travail des aides visible** : l'étape « Researcher » s'ouvre sur ce que l'aide a lu et écrit. | Faire confiance au résultat. | S | `GET /session/{id}/children`, `mav_stream._tool_info`, `stream.js` |
| D7 | **Compaction proactive** : au-delà d'un seuil de jetons, Mav propose de résumer la conversation. | Des longues conversations rapides et peu chères. | S | `mav_chat.compact_session`, `metrics.input_tokens` |

## Aujourd'hui

| # | Fonction | Pourquoi | Effort | Où commencer |
| --- | --- | --- | --- | --- |
| A1 | **Actions en ligne** dans « À décider » : envoyer, modifier ou jeter un brouillon sans changer d'écran. | Décider en une seconde. | S | `desk.js` (`renderDeskList`), routes `/api/drafts/*` |
| A2 | **« Refais ça chaque semaine »** sur un élément livré : en faire une routine en un clic. | Transformer un bon résultat en habitude. | S | `desk.js`, `routines.js` (`editRoutine`) |
| A3 | **Semaine à venir** : routines et rendez-vous du calendrier sur sept jours. | Voir la charge de la semaine. | M | `desk.js` (`nextRunOf`), `occalendar.py`, `/api/calendar` |
| A4 | **Résumé du soir** à la demande sur Aujourd'hui : ce qui a été fait, ce qui reste. | Clore la journée. | S | `ocbriefing.py`, `desk.js` |

## Connexions

| # | Fonction | Pourquoi | Effort | Où commencer |
| --- | --- | --- | --- | --- |
| C1 | **Google et Microsoft** (courrier, agenda) par OAuth, au lieu d'IMAP et de mots de passe d'application. | La moitié des gens s'arrêtent à IMAP. | L | `mav_mail.py`, `occalendar.py`, OAuth MCP déjà géré dans `mav_engine.mcp_oauth_*` |
| C2 | **Répondre là où vous êtes** : un pont Telegram ou Matrix ; les routines y publient, les réponses reviennent à Mav. | Suivre une routine sans ouvrir l'application. | M | `occhannels.py`, un module `bot/ocbridge.py` |
| C3 | **Transférer un courriel** à Mav pour lui confier une tâche. | Déléguer depuis sa boîte. | S | `ocmail.py`, `mav_routines.start_action` |
| C4 | **Navigateur isolé** dans un conteneur pour les pages qui demandent JavaScript. | Le Researcher lit tout le web. | M | catalogue (`mcp-catalog.json`), `docker-compose.yml` |

## Confiance et sécurité

| # | Fonction | Pourquoi | Effort | Où commencer |
| --- | --- | --- | --- | --- |
| S1 | **Code en conteneur** (Docker ou gVisor) au lieu de la machine hôte. | « Exécuter du code » sans risque pour le serveur. | M | `dashboard/tools/mav_code.py` (classe `Local`), `mav_engine.code_set` |
| S2 | **Journal de tout ce que Mav a fait**, avec annulation quand c'est possible. | Savoir et revenir en arrière. | M | une table `audit` (`scripts/schema.sql`), `mav_stream`, `ocactions.py` |
| S3 | **Sauvegardes chiffrées** par mot de passe, et planifiées vers WebDAV ou S3. | Une sauvegarde contient vos clés. | S | `mav_backup.py` |
| S4 | **Passkeys** (WebAuthn) pour se connecter. | Plus de mot de passe à retenir. | M | `mav_auth.py`, `app.js` (écran de connexion) |
| S5 | **Expiration des faits temporaires** (« à Alès jusqu'au 15 novembre ») : oubliés à la date dite. | Une mémoire qui reste juste. | S | `ocmemory.py`, `dashboard/tools/mav_memory.py` |

## Application

| # | Fonction | Pourquoi | Effort | Où commencer |
| --- | --- | --- | --- | --- |
| P1 | **Interface en français et en espagnol** (les routines comprennent déjà les deux). | Mav parle déjà ces langues ; son interface non. | M | les chaînes de `index.html` et `assets/js/*.js` vers un dictionnaire ; adapter les tests |
| P2 | **Recherche dans le contenu de toutes les conversations**, pas seulement les titres. | Retrouver « le restaurant de Lyon ». | M | un index Postgres alimenté à chaque réponse (`mav_chat.remember_exchange`), `search.js` |
| P3 | **Écoute intégrée** : Whisper (faster-whisper) sur la machine, installé comme Piper, pour écouter dans tous les navigateurs sans service extérieur (Piper parle déjà sur la machine). | Une conversation à voix haute entièrement privée, Firefox compris. | M | `mav_piper.py` (même modèle), `mav_voice.py`, `voice.js` |
| P4 | **Relire hors ligne** les conversations récentes (PWA). | Dans le métro. | S | `dashboard/sw.js` |
| P5 | **Glisser-déposer un dossier** pour le donner au Researcher (index RAG). | Interroger ses propres documents. | M | `ocrag.py`, `/api/upload` |

## Exploitation

| # | Fonction | Pourquoi | Effort | Où commencer |
| --- | --- | --- | --- | --- |
| O1 | **Banc d'essai** : 50 tâches réelles par profil rejouées à chaque version, avec une note. | Qu'un changement de prompt ou de moteur ne dégrade rien en silence. | M | `tests/`, `fake_openai.py` pour l'infrastructure, un vrai modèle en CI manuelle |
| O2 | **Tableau Grafana** prêt à importer pour `/api/metrics`. | Surveiller son Mav comme le reste de son serveur. | S | `docs/`, `mav_engine.metrics_text` |
| O3 | **Montée de version du moteur assistée** : une batterie de vérifications contre la nouvelle version d'opencode avant de changer l'épinglage. | Le moteur évolue vite. | S | `docs/agents/testing.md`, un script `scripts/check-engine.sh` |
| O4 | **Images Docker plus petites** (moteur à part, multi-étapes plus strictes). | Les petites machines. | S | `Dockerfile` |

## Déjà fait (récemment)

Barre d'intention et écran Aujourd'hui · routage des modèles par message ·
réponses mot à mot depuis le flux d'événements · modifier, régénérer,
continuer, compacter · modèle par conversation · recherche web intégrée ·
export de toutes les conversations · métriques Prometheus · écritures
atomiques des fichiers partagés · nouvelle identité · bilan d'ouverture et
« Not quite » · suites proposées en boutons · chiffres vérifiés contre les
pages lues · rappels ponctuels et routines « une seule fois » · objectifs
suivis chaque semaine · projets · modèle de secours (panne ou budget) ·
relecture de la mémoire de la semaine · partage et raccourcis sur téléphone
· retour arrière automatique d'une mise à jour qui ne répond pas · conversation
à voix haute avec un Mav animé, voix d'homme, serveur de voix optionnel ·
Piper sur la machine : installation en un clic, voix d'homme par langue.
