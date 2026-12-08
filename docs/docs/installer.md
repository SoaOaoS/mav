---
title: Installer
nav: Installer
description: Deux façons d'installer Mav, Docker sur n'importe quelle machine ou l'installeur sur Linux avec systemd, ce qu'il faut comme machine, et comment passer de l'une à l'autre.
replaces: installer>docker prerequis>prerequis raspberry>raspberry-pi vers-docker>passer-a-docker migrate>passer-a-docker
---

## Prérequis

| | Docker | Installeur |
| --- | --- | --- |
| Système | Linux 64 bits, NAS, Raspberry Pi 4/5 | Debian 12+, Ubuntu 22.04+, Arch et dérivés, Fedora |
| Outils | Docker Compose v2 | systemd et un accès root |
| Mémoire | environ 400 Mo au repos | environ 400 Mo au repos |
| Disque | 1,2 Go pour les images | moins de 1 Go |

Au repos, le moteur prend environ 258 Mo, Postgres 43 Mo, l'application 35 Mo et le worker 29 Mo. Il faut aussi une clé d'un fournisseur de modèles, ou un serveur Ollama.

## Choisir sa méthode

:::tabs install
@tab Docker
Sur toute machine qui fait tourner Docker Compose. C'est la méthode conseillée : une mise à jour est une seule commande, et tout ce que Mav garde vit dans deux volumes, `mav-data` et `pgdata`.

```bash
git clone https://github.com/SoaOaoS/mav.git && cd mav
cp .env.example .env    # facultatif : port, mot de passe Postgres, fuseau, modèle
docker compose up -d
```

Le fichier `.env` peut aussi connecter le modèle dès le premier démarrage :

```env title=".env"
MAV_PROVIDER=ollama             # anthropic · openai · ollama · ollama-cloud-api · openrouter · custom
MAV_MODEL=llama3.1
MAV_BASE_URL=http://host.docker.internal:11434/v1    # Ollama, ou une API compatible
# MAV_PROVIDER_APIKEY=                               # la clé, pour un fournisseur distant
```

`MAV_BIND=127.0.0.1` limite l'accès à la machine elle-même ; `MAV_PORT` change le port (8787 par défaut).
@tab Installeur
Sur Linux avec systemd. Une commande télécharge Mav et lance l'installeur :

```bash
curl -fsSL https://raw.githubusercontent.com/SoaOaoS/mav/main/get.sh | sudo bash
```

Il ne demande que l'essentiel : le fournisseur (aux flèches), la clé, vérifiée sur le champ, puis le modèle, choisi dans la liste du fournisseur. Le reste a des valeurs par défaut ; répondez oui à *Advanced settings?* pour changer l'utilisateur, les ports ou les heures calmes. Le détail va dans `/var/log/mav-install.log`.

```bash
sudo ./install.sh --dry-run    # montrer ce qui serait fait, sans rien changer
sudo ./install.sh --yes        # sans questions : MAV_PROVIDER, MAV_PROVIDER_APIKEY, MAV_OPENCODE_MODEL
sudo ./install.sh --uninstall  # retirer les services, garder les données
```

L'installeur crée trois services, `mav-dashboard`, `mav-server` et `mav-worker`, la commande [`mav`](cli.md), et sert l'application en HTTPS avec un certificat privé pour que les téléphones puissent l'installer.
:::

## Raspberry Pi {#raspberry-pi}

Mav est testé à chaque modification en `arm64`, et les images de version existent pour cette architecture. Prenez un système 64 bits et, si possible, un SSD plutôt qu'une carte SD : Postgres écrit souvent.

| Machine | Modèle conseillé |
| --- | --- |
| Pi 4 ou 5, 4 Go | Un modèle distant (Anthropic, OpenAI, OpenRouter…). Le Pi ne fait tourner que Mav : les réponses vont aussi vite que sur un gros serveur. |
| Pi 5, 8 à 16 Go | Un modèle distant pour les conversations, ou un petit modèle local via Ollama (1,5 à 3 milliards de paramètres) en acceptant la lenteur ; bon candidat pour le modèle d'arrière-plan. |
| Pi + un PC avec GPU | Ollama sur le PC, Mav pointé dessus (`http://pc:11434/v1`) : local et rapide. |

## Passer de l'installeur à Docker {#passer-a-docker}

Un script déplace tout : conversations, mémoire, routines, aides, connexions, modèle et clés, mot de passe et clés de notification.

```bash
sudo ./scripts/migrate-to-docker.sh            # demande avant de changer quoi que ce soit
sudo ./scripts/migrate-to-docker.sh --dry-run  # seulement montrer ce qui serait déplacé
```

Il sauvegarde la base dans `/var/backups/mav/`, copie la configuration du moteur et l'historique dans le volume Docker, réutilise la même base Postgres, arrête les services systemd et démarre Docker sur le même port. Rien n'est supprimé, et le script affiche les trois commandes pour revenir en arrière.

> [!WARNING] Base de données
> La pile Docker attend un utilisateur et une base nommés `mav`, et un mot de passe en lettres et chiffres. Si ce n'est pas le cas, le script s'arrête et l'explique avant de toucher à quoi que ce soit.

## Désinstaller

:::tabs install
@tab Docker
```bash
docker compose down                 # arrêter, garder les données
docker compose down --volumes       # tout effacer, mémoire comprise
```
@tab Installeur
```bash
mav uninstall                       # retirer les services, garder les données
```
:::
