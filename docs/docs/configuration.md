---
title: Fichiers et variables
nav: Fichiers et variables
description: Où Mav range ses réglages et ses données, et les variables d'environnement qui changent son comportement.
replaces: fichiers>les-fichiers
---

## Les fichiers {#les-fichiers}

| Installeur | Docker | Contenu |
| --- | --- | --- |
| `/etc/mav-dashboard.env` | `/data/config/mav.env` | Application : adresse, ports, HTTPS, base de données, aide par défaut |
| `/etc/mav.env` | `/data/config/mav.env` | Worker : heures calmes, heure du récap, base de données |
| `/etc/mav-server.env` | `/data/config/server.env` | Moteur : clés des fournisseurs et du serveur de voix, recherche web |
| `~/.config/opencode/` | `/data/home/.config/opencode/` | Configuration du moteur (`opencode.json`), instructions (`AGENTS.md`), aides (`agent/`) |
| `~/bot/` | `/data/bot/` | Routines (`jobs.json`), comptes, coûts, médias, clés de notification |
| `dashboard/server/prompt_general.md` | `/app/dashboard/server/prompt_general.md` | Le [prompt général](reponses.md#le-bilan-douverture) |
| `dashboard/server/prompt_voice.md` | `/app/dashboard/server/prompt_voice.md` | Le prompt des [réponses à voix haute](voix.md#des-reponses-faites-pour-etre-entendues) |
| `~/bot/voice.json` | `/data/bot/voice.json` | [Qui parle](voix.md#qui-parle), les voix Piper choisies, le [serveur de voix](voix.md#serveur-de-voix) (sa clé est dans le fichier du moteur) |
| `~/bot/piper/` | `/data/bot/piper/` | [Piper](voix.md#piper) : `venv/` s'il a été installé par Mav, `voices/`, `piper.log`, `install.log` |

Après une modification à la main : `mav restart`, ou `docker compose restart`. Les fichiers qui contiennent des secrets sont gardés en lecture pour le seul propriétaire (`0600`).

## Docker : le fichier .env

| Variable | Par défaut | Rôle |
| --- | --- | --- |
| `MAV_VERSION` | `latest` | La version de l'image (`v3.1.0`…) |
| `MAV_BIND` | `0.0.0.0` | Où l'application écoute ; `127.0.0.1` pour la machine seule |
| `MAV_PORT` | `8787` | Son port |
| `POSTGRES_PASSWORD` | à changer | Le mot de passe de la base (lettres et chiffres) |
| `TZ` | `UTC` | Le fuseau horaire, pour les heures des routines |
| `MAV_PROVIDER`, `MAV_MODEL`, `MAV_BASE_URL`, `MAV_PROVIDER_APIKEY` | | Connecter un modèle au premier démarrage |
| `MAV_RUNNER_TOKEN` | | Le secret entre Mav et le service des [agents de code](agents-abonnement.md) (profil `agents`) |

## Variables utiles

| Variable | Par défaut | Rôle |
| --- | --- | --- |
| `MAV_API_BIND`, `MAV_API_PORT` | `0.0.0.0`, `8787` | Adresse et port de l'application (installeur) |
| `MAV_TLS_PORT`, `MAV_TLS_CERT`, `MAV_TLS_KEY` | | HTTPS servi par Mav lui-même ; port vide : pas de HTTPS |
| `MAV_AUTH` | `on` | `off` coupe la connexion, seulement derrière votre propre proxy authentifiant |
| `PG_DSN` | | La base Postgres de la mémoire |
| `NOTIFY_QUIET` | `23-7` | Les heures calmes |
| `DIGEST_HOUR` | `19` | L'heure du récap quotidien |
| `MAV_CODE_DIR` | `~/workspace/code` | Le dossier où le code s'exécute |
| `MAV_GENERAL_PROMPT` | `prompt_general.md` | Un autre fichier de prompt général ; un fichier vide le désactive |
| `MAV_VOICE_PROMPT` | `prompt_voice.md` | Un autre fichier de prompt d'appel |
| `MAV_CALL_HELPERS` | `1` | `0` : pendant un appel, Mav fait tout lui-même au lieu de confier les tâches longues à des aides |
| `MAV_CALL_HELPERS_PROMPT` | `prompt_call_helpers.md` | Un autre fichier pour la façon de confier une tâche pendant un appel |
| `MAV_HELPER_PROMPT` | `prompt_helper.md` | Un autre brief pour les aides qui travaillent en arrière-plan |
| `MAV_VIA_PROMPT` | `prompt_via.md` | Un autre fichier pour la façon de traiter chaque canal (dicté, partagé…) |
| `MAV_VOICE_API_KEY` | | La clé du serveur de voix (le réglage l'écrit pour vous) |
| `MAV_PIPER_DIR` | `~/bot/piper` | Le dossier de Piper : son installation et ses voix |
| `MAV_PIPER_AUTO` | `1` | `0` : Mav n'installe pas Piper ni ne télécharge de voix tout seul (Réglages → Général → Mav's voice) |
| `MAV_PIPER_PYTHON` | | Un Python qui a déjà Piper (`pip install piper-tts`) |
| `MAV_PIPER_BIN` | `piper` du `PATH` | Une commande `piper` précise |
| `MAV_PIPER_VOICES_URL` | Hugging Face | Un miroir de la liste des voix Piper (`voices.json` et les fichiers) |
| `MAV_STREAM_IDLE` | `240` | Secondes sans progrès du moteur avant d'abandonner une réponse |
| `MAV_MAX_BODY` | `64 Mio` | Taille maximale d'une requête (pièces jointes) |
| `MAV_STOP_GRACE` | `10` | Docker : secondes laissées au moteur pour s'arrêter avant d'être forcé |
| `MAV_NO_AGENTS` | | `1` à l'installation : sans le service des [agents de code](agents-abonnement.md) |
| `MAV_RUNNER_URL`, `MAV_RUNNER_TOKEN` | écrits par l'installeur | Où joindre ce service, et son secret (`/etc/mav-agent-runner.env`) |
| `MAV_AGENT_MAX_RUNS`, `MAV_AGENT_MAX_RUNS_PER_USER` | `4`, `2` | Tâches d'agents en même temps, en tout et par personne |
| `MAV_GITLAB_URL` | `https://gitlab.com` | Votre [GitLab auto-hébergé](agents-abonnement.md#gitlab-auto-heberge) pour les agents ; l'adresse donnée dans Réglages → Agents passe avant |
| `MAV_SANDBOX_TOOLS` | | Dossiers d'outils en plus pour les agents, en lecture seule, séparés par `:` |
| `OPENCODE_ENABLE_EXA` | | `1` active la recherche web intégrée (le réglage le fait pour vous) |
