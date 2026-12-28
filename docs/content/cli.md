---
title: La commande mav
nav: Commande mav
description: La commande installée avec l'installeur pour voir l'état de Mav, le mettre à jour, le redémarrer, lire ses journaux et le sauvegarder.
---

L'installeur installe `mav` dans `/usr/local/bin`. Avec Docker, les mêmes gestes passent par `docker compose` (indiqué à chaque fois).

## Voir l'état

| Commande | Ce qu'elle fait |
| --- | --- |
| `mav status` | Ce qui tourne, l'adresse, le modèle. |
| `mav doctor` | Tout vérifier (services, moteur, modèle, application, base, disque, permissions, certificat HTTPS, mises à jour), avec une piste pour chaque problème. |
| `mav version` | La version installée et la dernière disponible. |

## Mettre à jour

```bash
mav update                 # la dernière version, réglages conservés
mav update --check         # savoir seulement s'il y en a une
mav update --to v3.0.0     # une version précise, aussi pour revenir en arrière
mav update --channel main  # suivre la branche principale
mav update --local         # réinstaller la copie locale, sans téléchargement
mav update --force         # réinstaller même si c'est déjà à jour
```

Après l'installation, `mav update` vérifie que Mav répond, et revient à la version d'avant sinon : voir [Mettre à jour](mettre-a-jour.md#retour-arriere). Avec Docker : `docker compose pull && docker compose up -d`.

## Services et journaux

```bash
mav restart                # tout : engine, worker, web et agents
mav restart engine         # seulement le moteur
mav stop worker            # arrêter un service ; mav start pour le relancer
mav logs engine            # suivre les journaux (engine, worker, web, agents, install)
mav logs worker -n 50      # les 50 dernières lignes, puis rendre la main
```

Avec Docker : `docker compose restart engine`, `docker compose logs -f engine`.

## Sauvegarde et accès

| Commande | Ce qu'elle fait |
| --- | --- |
| `mav backup [fichier]` | Sauvegarder la mémoire, les routines et les réglages dans un fichier. |
| `mav password` | Choisir ou réinitialiser le mot de passe de l'application. |
| `mav reconfigure` | Changer le modèle, ou relancer la configuration. |
| `mav uninstall` | Retirer les services ; vos données restent. |
