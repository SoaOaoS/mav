---
title: Démarrage rapide
nav: Démarrage rapide
description: Installer Mav avec Docker, le protéger par un mot de passe, connecter un modèle et lui confier une première tâche. Comptez cinq minutes.
---

Il vous faut une machine avec **Docker Compose v2** (un serveur, un NAS, un Raspberry Pi 4 ou 5, un portable) et **une clé d'un fournisseur de modèles**, ou un serveur [Ollama](https://ollama.com) si vous voulez tout garder en local. Sans Docker, voir [l'installeur](installer.md#choisir-sa-methode).

:::steps
### Récupérer Mav

```bash
git clone https://github.com/SoaOaoS/mav.git && cd mav
```

### Régler deux choses (facultatif)

Copiez le modèle de réglages, puis changez au moins le mot de passe de la base et votre fuseau horaire : les heures des routines en dépendent.

```bash
cp .env.example .env
```

```env title=".env"
POSTGRES_PASSWORD=une-phrase-longue-et-unique
TZ=Europe/Paris
```

### Lancer

```bash
docker compose up -d
```

Quatre conteneurs démarrent : l'application, le moteur, le worker et Postgres. Les images existent pour `amd64` et `arm64`.

### Ouvrir l'application

Ouvrez `http://votre-machine:8787`. La première visite demande de **choisir un mot de passe** : il protège Mav sur tout votre réseau.

### Connecter un modèle

L'accueil propose les fournisseurs : Anthropic, OpenAI, OpenRouter, Ollama (local ou cloud) ou toute API compatible OpenAI. Collez la clé : **Check & list models** la vérifie et remplit la liste des modèles. Mav redémarre son moteur quelques secondes.

> [!TIP] Ollama sur la même machine
> Depuis Docker, l'adresse d'Ollama est `http://host.docker.internal:11434/v1`.

### Confier une première chose

Écrivez dans la barre du bas, par exemple « Chaque matin à 7 h, dis-moi s'il faut un parapluie ». Mav reconnaît une routine, ouvre le formulaire déjà rempli : vous n'avez qu'à valider.
:::

## Et ensuite

- Installer Mav comme une application sur votre téléphone, avec les notifications : [Sur téléphone](telephone.md).
- Comprendre ce que fait chaque forme de la barre : [Aujourd'hui et la barre d'intention](aujourdhui.md).
- Brancher vos outils (Notion, Todoist, GitHub, Home Assistant…) : [Connexions](connexions.md).
- Savoir combien ça coûte et fixer un budget : [Modèles, routage et coûts](modeles.md).
