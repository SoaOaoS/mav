---
title: Comment Mav fonctionne
nav: Fonctionnement
description: Les quatre services de Mav, le trajet d'un message de la barre de saisie jusqu'au modèle et retour, et ce qui sort de votre machine.
replaces: fonctionnement>les-quatre-services
---

## Les quatre services

```text
   navigateur / téléphone (PWA)
            │
            ▼
   mav-dashboard ─────────────▶ mav-server
   application + API             moteur opencode, épinglé
            │                          ▲
            ▼                          │
        Postgres  ◀──────────────  mav-worker
   mémoire, alertes             routines, surveillance, notifications
```

| Service | Rôle | Écrit en |
| --- | --- | --- |
| **mav-dashboard** | L'application web et son API, la connexion, les réglages. Suit chaque réponse et la renvoie mot à mot au navigateur. | Python, sans framework |
| **mav-server** | Le moteur [opencode](https://opencode.ai), épinglé à une version testée. Parle au modèle, appelle les outils et les aides. Joignable seulement par Mav (mot de passe partagé). | opencode |
| **mav-worker** | Exécute les routines et les surveillances à l'heure, envoie les notifications et le récap quotidien. | Python, asyncio |
| **Postgres** | La mémoire (faits, échanges), les alertes, les brouillons, les centres d'intérêt. | |

## Le trajet d'un message

1. **La barre d'intention** devine la forme de ce que vous écrivez (question, tâche, routine, surveillance, fait à retenir). Une question part vers une conversation ; le reste ne passe pas par le chat : voir [Aujourd'hui](aujourdhui.md).
2. **L'application** envoie le message à l'API (`POST /api/run/start`), qui démarre une *réponse* côté serveur, détachée du navigateur : fermer l'onglet ne l'arrête pas.
3. **Le serveur prépare la requête** : le texte et les pièces jointes, l'aide choisie, le modèle (celui de la conversation, ou choisi par le [routage](modeles.md#routage)), la mémoire au début d'une conversation, et le [prompt général](reponses.md#le-bilan-douverture), qui demande à chaque aide de redire la demande avant d'agir.
4. **Le moteur** appelle le modèle, puis les outils (recherche, page web, mémoire, une autre aide) autant de fois qu'il faut.
5. **Mav suit le moteur** par son flux d'événements : chaque mot et chaque étape arrivent au navigateur dès qu'ils existent (`GET /api/stream`). Une connexion coupée reprend là où elle en était.
6. **À la fin**, le coût et la vitesse sont notés, l'échange est rangé en mémoire, et le titre de la conversation ainsi que les faits appris sont produits par un modèle léger, quand le moteur est libre.

## Ce qui sort de votre machine

Seulement ce que vous envoyez au **fournisseur de modèles** que vous avez choisi, et rien du tout avec un Ollama local. S'y ajoutent les services que vous branchez vous-même (une connexion, la recherche web intégrée, un canal de notification), et la vérification des nouvelles versions sur GitHub. Pas de compte, pas de télémétrie, pas même une police chargée depuis un CDN.

## Comment Mav règle le moteur

opencode est d'abord un outil de programmation ; Mav le règle pour un assistant :

- **l'Assistant** devient l'aide par défaut, les aides de programmation sont désactivées ;
- une aide interne sans outil, `quick`, sert aux titres et aux résumés : quelques centaines d'octets par appel au lieu de 15 Ko ;
- le lanceur coupe ce qui ne sert pas : lecture de `~/.claude`, téléchargement de serveurs de langage, interface web du moteur, surveillance des fichiers, partage ;
- ces réglages ne s'appliquent qu'une fois et ne remplacent jamais les vôtres.
