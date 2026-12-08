---
title: Notifications
nav: Notifications
description: Où Mav vous prévient (le téléphone, le navigateur, ntfy, Gotify, Discord, Slack), et comment il décide de vous déranger ou d'attendre.
replaces: notifications>les-canaux
---

## Les canaux {#les-canaux}

| Canal | Réglage |
| --- | --- |
| **Web Push** | Sur chaque appareil, **Réglages → Général → Notifications**, puis **Send a test**. Marche application fermée. |
| **ntfy** | Un sujet, sur ntfy.sh ou votre serveur. |
| **Gotify** | L'adresse du serveur et un jeton d'application. |
| **Discord**, **Slack** | Une adresse de webhook. |

Les canaux autres que Web Push se règlent dans **Réglages → Général → Other channels**, avec un bouton de test. Une routine peut choisir ses propres canaux.

## Être dérangé, ou pas

Mav classe chaque alerte (critique, importante, utile, pour info) et ne vous dérange qu'au-dessus de votre [niveau de proactivité](routines.md#la-proactivite). Le reste attend le **récap quotidien**. Pendant les **heures calmes** (23 h à 7 h par défaut), seul le critique passe. Une même alerte n'est envoyée qu'une fois dans une fenêtre de six heures.

## Ouvrir une notification

Toucher une notification ouvre Mav sur ce qu'elle annonce : le rapport d'une routine ouvre sa conversation, une alerte ouvre son détail.
