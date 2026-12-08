---
title: La mémoire
nav: Mémoire
description: Ce que Mav retient de vous, quand il s'en sert, comment le corriger, la relecture de la semaine, et où c'est stocké.
replaces: memoire>ce-que-mav-retient
---

## Ce que Mav retient

- **Des faits durables** : où vous vivez, votre travail, vos contraintes, vos préférences, des dates importantes. Un fait temporaire porte sa date : « à Alès pour son alternance jusqu'au 15 novembre 2026 ».
- **Des échanges passés** utiles, retrouvés par leurs mots.

L'Assistant les tient à jour **de lui-même**, pendant la conversation : il ajoute ce qu'il apprend, corrige un fait qui change au lieu d'en ajouter un contradictoire, oublie ce qui n'est plus vrai, et le dit en quelques mots (« Noté : j'utiliserai Alès jusqu'au 15 novembre »). Après chaque réponse, un modèle léger relit aussi l'échange pour repérer un fait oublié.

## Quand il s'en sert

Au début de chaque nouvelle conversation, les faits et les échanges utiles sont joints à votre premier message, sans s'afficher. Une réponse qui s'en est servie l'indique (*Used 2 things from memory*). Ensuite, la conversation elle-même sert de contexte.

## La corriger

La page **Memory** montre tout : ajoutez un fait, cherchez, effacez un fait ou un échange. Dans la barre, « Retiens que… » enregistre un fait sans ouvrir de conversation. **Forget** efface tout.

## La relecture de la semaine {#la-relecture-de-la-semaine}

Ce que Mav retient seul, vous ne le voyez pas passer. Alors **Aujourd'hui → Learned this week** montre les faits ajoutés ou corrigés par Mav depuis votre dernière relecture (sur sept jours au plus) : **Edit** pour corriger, **Forget** pour effacer, **Looks right** pour tout valider ; la section disparaît jusqu'au prochain fait. Le dimanche, si la semaine a apporté du nouveau, une notification (🧠) le résume en une ligne. Les faits que vous ajoutez vous-même n'y figurent pas.

## Où c'est stocké

Dans votre Postgres, nulle part ailleurs. Sans base, la mémoire est simplement coupée et l'application le dit (*Database offline*). Avec des comptes famille, chacun a sa propre mémoire.
