---
title: Les réponses
nav: Réponses
description: Comment une réponse s'ouvre, s'écrit, se vérifie et se retravaille. Le bilan d'ouverture et « Not quite », les étapes visibles, les suites proposées, d'où vient chaque message, les chiffres vérifiés, modifier, régénérer, et ce qui se passe quand le réseau lâche.
replaces: conversation>le-bilan-douverture
---

## Le bilan d'ouverture

Chaque réponse commence par **une ou deux phrases simples qui redisent ce que vous demandez**, et ce que Mav va faire, avant toute recherche ou appel d'outil :

> Vous cherchez un restaurant de ramen près de la gare, ouvert ce soir. Je regarde ce qu'il y a autour et ce qu'en disent les gens.

Vous voyez tout de suite s'il a compris. S'il s'est trompé, **Not quite**, à côté du bilan, l'arrête avant qu'il ne se mette au travail : la question est retirée de la conversation et revient dans la boîte, pour la dire autrement. Le bouton n'existe que tant que la réponse s'écrit. La règle vaut pour toutes les aides : elle est écrite dans un **prompt général**, `dashboard/server/prompt_general.md`, envoyé avec chaque message de vos conversations. Les appels internes de Mav (titres, mémoire) et les routines ne le reçoivent pas. Le modifier change le comportement de toutes les aides ; un fichier vide le désactive.

## Une réponse qui s'écrit

- Les mots s'affichent **au fil de l'eau**, à un rythme régulier, avec un curseur.
- Chaque **étape** (une recherche, une page lue, une aide appelée, la mémoire) apparaît à l'endroit du texte où elle a eu lieu. Un clic l'ouvre : l'outil, son entrée, sa sortie, quand et combien de temps.
- Sous la réponse : copier, télécharger en Markdown, régénérer, continuer ailleurs, lire à voix haute, et le temps mis (premier mot, total, nombre d'étapes, jetons lus et part en cache).

## Les suites proposées

Une réponse se termine, quand c'est utile, par **une à trois suites** sous forme de boutons : *En faire une routine chaque semaine*, *Comparer avec l'an dernier*, *Rédiger le courriel*. Un clic envoie la suite comme un message. Mav les écrit sur une ligne à part, `[[next: … | … ]]`, que l'application transforme en boutons ; elle n'apparaît ni dans la copie, ni dans le Markdown téléchargé, ni à la lecture à voix haute.

## D'où vient le message {#via}

Mav sait **comment chaque message lui est parvenu**, et y adapte sa réponse. Sous votre message, une petite étiquette le rappelle ; un message tapé dans l'application, le cas habituel, n'en a pas.

| Le message | L'étiquette | Ce que Mav en fait |
| --- | --- | --- |
| Dit pendant un **appel** | *Said on a call* | il parle au lieu d'écrire ([Parler à Mav](voix.md)) |
| **Dicté** avec le micro de la boîte | *Dictated* | il lit au-delà de la ponctuation manquante et des mots mal compris |
| **Partagé** depuis une autre application | *Shared from another app* | il dit ce que c'est, puis fait ce que vous voulez sans doute en faire |
| Une **suite** ou une suggestion touchée | *Suggestion* | il va droit au but |
| Une **alerte** ouverte (*Tell me more*) | *From an alert* | il commence par ce qui a changé et pourquoi ça compte |
| Envoyé par **un programme** (`/api/ask`, la ligne de commande) | *From a program* | une réponse complète, sans suites proposées |
| Le **rapport d'une aide** pendant un appel | une carte *Helper's report* | il vous dit ce qu'elle a trouvé |

Le message porte une étiquette cachée, `[via: voice]`, que Mav voit dans tout l'historique : il sait, dix messages plus loin, que celui-là avait été dicté. La façon de traiter chaque canal est écrite dans `dashboard/server/prompt_via.md`, une section par canal (`## voice`, `## dictation`…) : la modifier change ce que Mav en fait. `MAV_VIA_PROMPT` désigne un autre fichier.

## Les chiffres vérifiés

Quand une réponse s'appuie sur des pages lues (recherche, page web, fichier), Mav **compare ses chiffres** (prix, dates, heures, pourcentages, montants) à ce que ces pages contiennent. La vérification est faite par le serveur, sans modèle, donc sans coût. Un chiffre introuvable est signalé sous la réponse :

> Not found in the pages read: 11:30 (1 of 2 found)

Ce n'est pas forcément une erreur (un calcul, une conversion, une date déduite), mais c'est ce qu'il faut relire avant de s'y fier. Rien n'est affiché quand tout est retrouvé ou que la réponse n'a lu aucune page.

## Retravailler

| Action | Effet |
| --- | --- |
| **Modifier** un de vos messages | Il est repris avec ce qui suit, et son texte revient dans la boîte. |
| **Régénérer** | Reprend la dernière question avant de la reposer : la conversation la garde une seule fois et le modèle ne voit plus l'ancienne réponse. |
| **Continuer dans une nouvelle conversation** | Copie la conversation jusqu'à cette réponse, pour essayer une autre piste sans perdre celle-ci. |
| **Compacter** (menu de la conversation) | Mav résume ce qui précède et repart du résumé : les réponses suivantes sont plus rapides et moins chères. |
| **Modèle pour cette conversation** | Un autre modèle du même fournisseur, pour celle-ci seulement. |

## Quand le réseau lâche

- Un message qui **ne peut pas partir** (moteur qui redémarre, réseau coupé) reste dans la conversation, marqué *Not sent*, avec **Send again** et **Edit** : rien n'est perdu.
- Si Mav est **injoignable**, un bandeau le dit, l'application réessaie seule, puis se remet à jour dès son retour : conversations, réponses en cours, conversation affichée.
- Une réponse **survit** à un rechargement de la page, à un téléphone qui s'endort ou à un second onglet : elle continue côté serveur et reprend à l'endroit exact.
- Si le modèle principal **tombe en panne** au milieu d'une réponse (fournisseur indisponible, clé refusée) ou si le **budget du mois** est épuisé, un [modèle de secours](modeles.md#le-modele-de-secours) reprend la question, et la réponse le dit.
- Au démarrage, une installation réelle n'affiche **jamais la démo** : si Mav répond lentement, l'application s'ouvre avec un bandeau *Connecting* et garde ce que vous tapez. Le petit Mav, au-dessus de la boîte, ferme les yeux tant que le serveur est injoignable.
