---
title: Mettre à jour et sauvegarder
nav: Mettre à jour, sauvegarder
description: Recevoir les nouvelles versions, revenir en arrière, sauvegarder tout Mav dans un fichier et le restaurer, ailleurs si besoin.
replaces: mettre-a-jour>mettre-a-jour sauvegarde>sauvegarder
---

## Mettre à jour

Quand une version sort, la barre latérale affiche **Update to vX.Y.Z**, avec les nouveautés, et l'installe pour vous. À la main :

:::tabs install
@tab Docker
```bash
docker compose pull && docker compose up -d
```

`MAV_VERSION` dans `.env` fixe une version précise (`v3.1.0`) au lieu de `latest`.
@tab Installeur
```bash
mav update                 # la dernière version, réglages conservés
mav update --check         # seulement savoir s'il y en a une
mav update --to v3.0.0     # une version précise, aussi pour revenir en arrière
mav update --channel main  # suivre la branche principale plutôt que les versions
```
:::

### Si la nouvelle version ne répond pas {#retour-arriere}

Avec l'installeur, `mav update` **vérifie** que tout répond après l'installation : les trois services tournent, le moteur se dit en bonne santé et l'application répond, pendant 90 secondes au plus (`MAV_VERIFY_SECONDS`). Sinon, il **revient seul à la version d'avant** et le dit :

```text
! Mav v3.2.0 does not answer after the update: going back to v3.1.0.
Back to v3.1.0. The update to v3.2.0 is logged in /var/log/mav-install.log.
```

Vos réglages et vos données ne sont pas touchés : seule l'application change de version. Avec Docker, revenez en arrière en fixant `MAV_VERSION` à l'ancienne version, puis `docker compose up -d`.

### Les numéros de version

Chaque modification de la branche principale publie une version, numérotée selon le [versionnement sémantique](https://semver.org/lang/fr/) à partir des messages de commit : `feat!` pour une rupture (4.0.0), `feat` pour une fonction (3.2.0), le reste pour un correctif (3.1.1). Les notes de chaque version sont sur la [page des versions](https://github.com/SoaOaoS/mav/releases).

## Sauvegarder

**Réglages → Général → Sauvegarde → Télécharger** met tout dans un seul `.tar.gz` : la mémoire (toutes les tables), les routines, les conversations, les aides, les connexions, les réglages, les clés et le mot de passe. C'est aussi la façon de déplacer Mav vers une autre machine.

```bash
mav backup ~/mav-$(date +%F).tar.gz    # la même chose, depuis le terminal
```

> [!DANGER] Une sauvegarde contient vos clés
> Clés des fournisseurs, des connexions et de notification : rangez le fichier comme un mot de passe.

Pour vos seules conversations, **Exporter toutes les conversations** (menu des conversations) donne un zip de fichiers Markdown.

## Restaurer

**Restaurer…** redemande le mot de passe, vérifie le fichier, garde une copie de l'état actuel (les trois dernières, dans `bot/backups/`), remplace la mémoire en une seule transaction, puis les fichiers, et redémarre le moteur. Un fichier incomplet ou d'une autre forme est refusé sans rien changer.
