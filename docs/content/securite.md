---
title: Sécurité et vie privée
nav: Sécurité
description: Ce qui protège votre Mav, ce qui ne sort jamais de votre machine, et les précautions à prendre si vous l'ouvrez sur Internet.
---

## La connexion

La première visite demande un mot de passe ; ensuite, chaque appel de l'API exige la session de l'application : un cookie `HttpOnly`, `SameSite=Lax`, `Secure` en HTTPS, valable 30 jours. Changer le mot de passe déconnecte tous les autres appareils. Les essais répétés sont ralentis. Le mot de passe est stocké haché (PBKDF2-SHA256).

Seules routes publiques : `/api/auth/*`, `/api/health` et `/api/hooks/*` (un webhook porte son propre jeton). `sudo mav password` réinitialise le mot de passe depuis la machine.

## Ce qui protège l'application

- Une politique de sécurité du contenu stricte : aucun script d'une autre origine, aucune police ni feuille de style d'un CDN.
- Les requêtes d'un autre site sont refusées (en-têtes `Sec-Fetch-Site` et `Origin`).
- Le moteur a son propre mot de passe : seuls les services de Mav lui parlent, pas même l'outil de lecture de pages des aides.
- Les fichiers de secrets restent lisibles par le seul propriétaire, et une sauvegarde les contient : rangez-la comme un mot de passe.
- Les [agents de code](agents-abonnement.md#protection) tournent sous leur propre compte, chacun dans un bac à sable, et leurs jetons Git sont chiffrés.
- Avec des [comptes famille](famille.md), chaque appel vérifie à qui appartient la conversation, la routine ou le souvenir qu'il touche.

## Ce qui sort de votre machine

Ce que vous envoyez au fournisseur de modèles, et ce que vous branchez vous-même. Détails dans [Comment Mav fonctionne](fonctionnement.md#ce-qui-sort-de-votre-machine).

## Sur Internet

> [!WARNING] Préférez un VPN
> Tailscale ou WireGuard gardent Mav invisible depuis Internet. Si vous l'exposez, mettez-le derrière un proxy HTTPS avec un vrai certificat, gardez la connexion par mot de passe, et n'activez [l'exécution de code](code.md) que si vous en avez besoin.

## Signaler une faille

Pas d'issue publique : suivez [SECURITY.md](https://github.com/SoaOaoS/mav/blob/main/SECURITY.md).
