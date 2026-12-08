---
title: Sur téléphone
nav: Sur téléphone
description: Installer Mav comme une application sur Android ou iPhone, lui partager un lien ou une photo, recevoir ses notifications, et le joindre hors de chez soi sans l'exposer sur Internet.
replaces: telephone>installer-lapplication
---

Mav est une application web installable (PWA) : une icône sur l'écran d'accueil, plein écran, et des notifications même application fermée. Les navigateurs ne permettent cela qu'en **HTTPS**.

## Installer l'application {#installer-lapplication}

:::tabs install
@tab Docker
Placez un proxy HTTPS devant Mav : [Caddy](https://caddyserver.com), Traefik, Nginx Proxy Manager, ou `tailscale serve` qui donne une adresse HTTPS à votre machine sans rien ouvrir sur Internet.

```bash
tailscale serve --bg 8787    # https://votre-machine.votre-reseau.ts.net
```

Ouvrez ensuite cette adresse sur le téléphone, puis **Ajouter à l'écran d'accueil**.
@tab Installeur
L'installeur sert déjà Mav en HTTPS avec un certificat privé.

1. Sur le téléphone, ouvrez `https://votre-mav/certs/ca.cer` et faites confiance au certificat.
2. Ouvrez `https://votre-mav/`, puis **Ajouter à l'écran d'accueil**.
:::

## Partager vers Mav {#partager}

Une fois installé sur Android, Mav apparaît dans le menu **Partager** des autres applications. Un lien, un texte, une photo ou un PDF partagé arrive dans la boîte de saisie, fichiers joints, pour ajouter un mot avant d'envoyer. Rien ne part sans vous. (iOS ne permet pas encore aux applications web de recevoir un partage.)

## Les raccourcis

Un appui long sur l'icône propose quatre raccourcis : **New chat**, **Talk** (une [conversation à voix haute](voix.md), qui attend que vous touchiez Mav), **Remember** (la boîte s'ouvre sur la forme *Remember*) et **Routines**.

## Les notifications

Touchez la cloche, ou **Réglages → Général → Notifications**, puis **Send a test**. Chaque appareil s'active séparément. Ce qu'une notification vous montre, et quand, se règle dans [Notifications](notifications.md).

> [!NOTE] iPhone
> Sur iOS, les notifications web ne marchent que depuis l'application installée sur l'écran d'accueil, pas depuis Safari.

## Hors de chez vous

Préférez un VPN comme [Tailscale](https://tailscale.com) ou WireGuard à une ouverture de port : Mav reste invisible depuis Internet, et votre téléphone le joint comme à la maison. Si vous l'exposez quand même, gardez la connexion par mot de passe et un vrai certificat : voir [Sécurité](securite.md).
