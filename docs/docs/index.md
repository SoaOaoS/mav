---
title: Documentation
nav: Présentation
description: Mav est un assistant personnel libre que vous installez chez vous, avec le modèle de votre choix. Cette documentation explique comment l'installer, comment il fonctionne et comment s'en servir.
---

Mav répond à vos questions, mais surtout il **fait les choses à votre place** : il travaille en arrière-plan, recommence chaque semaine, surveille une page ou un prix, retient ce qui compte pour vous, et ne revient vers vous que lorsque c'est utile. Il tourne sur votre machine : vos conversations, votre mémoire et vos clés y restent.

:::paths
- [Démarrage rapide](demarrage-rapide.md): Installer Mav avec Docker et poser une première question. Cinq minutes.
- [Comment Mav fonctionne](fonctionnement.md): Les quatre services, le trajet d'un message, ce qui sort de votre machine.
- [API HTTP](api.md): Scripter Mav : démarrer une réponse, lire le flux, déclencher une routine.
:::

## Ce que Mav sait faire

Vous écrivez une phrase ; Mav en devine la **forme** et l'affiche avant d'agir.

| Vous écrivez | Mav |
| --- | --- |
| « Quelle heure est-il à Lima ? » | répond dans une conversation, chaque étape visible |
| « Compare les vélos électriques à moins de 2 000 € » | travaille en arrière-plan et vous prévient du résultat |
| « Chaque vendredi à 18 h, rappelle-moi d'arroser les plantes » | crée une routine |
| « Préviens-moi quand ce téléviseur passe sous 400 € » | surveille la page |
| « Retiens que je suis végétarien » | l'enregistre en mémoire |

Chaque réponse commence par **redire simplement ce que vous demandez** avant de chercher quoi que ce soit : vous voyez tout de suite s'il a compris.

Et vous pouvez lui **parler** : le bouton d'ondes ouvre une [conversation à voix haute](voix.md), où un grand Mav animé vous écoute et vous répond avec sa voix.

## Le sommaire

:::contents
:::

## Pour les agents IA

Chaque page existe aussi en Markdown (bouton **Voir le .md**, ou l'adresse de la page avec `.md` à la place de `.html`). L'index [`llms.txt`](https://getmav.dev/llms.txt) et la documentation complète en un fichier, [`llms-full.txt`](https://getmav.dev/llms-full.txt), sont faits pour être donnés tels quels à un modèle. Pour modifier le code de Mav, un agent commence par [`AGENTS.md`](https://github.com/SoaOaoS/mav/blob/main/AGENTS.md) : voir [Pour les agents IA](agents-ia.md).
