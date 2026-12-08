---
title: Les projets
nav: Projets
description: Réunir les conversations d'un même sujet, un déménagement, un voyage, un dossier, et donner à Mav ce qu'il doit savoir à chaque message, sans le répéter.
---

Un projet est **un nom et un contexte** : « Déménagement à Lyon », et quelques lignes que Mav doit garder en tête (« on emménage le 1er mars, deux chats, budget 1 200 € par mois »). Chaque conversation du projet reçoit ce contexte avec chaque message, comme le [prompt général](reponses.md#le-bilan-douverture). La mémoire, elle, reste commune à tout Mav.

## Créer un projet

:::steps
### Nommer
Dans la barre latérale, **Projects → +**. Un nom suffit ; le contexte peut venir plus tard.

### Donner le contexte
Ce qui vaut pour toutes les conversations du projet : dates, contraintes, personnes, décisions déjà prises. 4 000 caractères au plus.

### Y travailler
Le projet devient le projet **ouvert** : la liste ne montre que ses conversations, l'accueil l'indique (*in Déménagement à Lyon*), et chaque nouvelle conversation y entre d'elle-même.
:::

## Ranger les conversations

- **All chats**, dans la barre du projet, revient à toutes les conversations ; le projet n'est plus ouvert.
- Le menu d'une conversation, **Project…**, la place dans un projet ou l'en sort.
- Supprimer un projet **ne supprime pas** ses conversations : elles reviennent hors projet.

> [!TIP] Projet ou mémoire ?
> Ce qui est vrai de vous, partout, va en [mémoire](memoire.md) : « je suis végétarien ». Ce qui ne vaut que pour un sujet va dans son projet : « le propriétaire veut le dossier avant vendredi ».

## Côté API

Les projets se lisent avec `GET /api/projects` et se modifient avec `POST /api/projects/save` ; voir l'[API](api.md#projets). Avec des comptes famille, chacun a ses propres projets.
