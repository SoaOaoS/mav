---
title: Les réponses
nav: Réponses
description: Comment une réponse s'ouvre, s'écrit et se retravaille. Le bilan d'ouverture, les étapes visibles, modifier, régénérer, continuer ailleurs, compacter, et ce qui se passe quand le réseau lâche.
replaces: conversation>le-bilan-douverture
---

## Le bilan d'ouverture

Chaque réponse commence par **une ou deux phrases simples qui redisent ce que vous demandez**, et ce que Mav va faire, avant toute recherche ou appel d'outil :

> Vous cherchez un restaurant de ramen près de la gare, ouvert ce soir. Je regarde ce qu'il y a autour et ce qu'en disent les gens.

Vous voyez tout de suite s'il a compris. La règle vaut pour toutes les aides : elle est écrite dans un **prompt général**, `dashboard/server/prompt_general.md`, envoyé avec chaque message de vos conversations. Les appels internes de Mav (titres, mémoire) et les routines ne le reçoivent pas. Le modifier change le comportement de toutes les aides ; un fichier vide le désactive.

## Une réponse qui s'écrit

- Les mots s'affichent **au fil de l'eau**, à un rythme régulier, avec un curseur.
- Chaque **étape** (une recherche, une page lue, une aide appelée, la mémoire) apparaît à l'endroit du texte où elle a eu lieu. Un clic l'ouvre : l'outil, son entrée, sa sortie, quand et combien de temps.
- Sous la réponse : copier, télécharger en Markdown, régénérer, continuer ailleurs, lire à voix haute, et le temps mis (premier mot, total, nombre d'étapes, jetons lus et part en cache).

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
- Au démarrage, une installation réelle n'affiche **jamais la démo** : si Mav répond lentement, l'application s'ouvre avec un bandeau *Connecting* et garde ce que vous tapez.
