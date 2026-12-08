---
title: Aujourd'hui et la barre d'intention
nav: Aujourd'hui
description: L'écran d'accueil montre votre journée, pas une conversation vide : ce qui attend, vos objectifs, ce que Mav a appris. La barre de saisie devine ce que vous voulez faire et le fait, sans tout transformer en chat.
replaces: aujourdhui>la-barre-dintention
---

## L'écran Aujourd'hui

| Section | Ce qu'on y trouve |
| --- | --- |
| **À décider** | Les brouillons préparés par Mav, à relire et envoyer. |
| **En cours** | Les réponses qui s'écrivent et les tâches déléguées, avec un lien vers leur conversation. |
| **Livré** | Les rapports de routines et les alertes des dernières 24 heures, avec *Tell me more*. |
| **Objectifs** | Vos [objectifs](routines.md#objectifs), chacun avec sa barre jusqu'à la date limite et son prochain point. |
| **Appris cette semaine** | Ce que Mav a retenu de lui-même depuis votre dernière relecture, voir [la mémoire](memoire.md#la-relecture-de-la-semaine). |
| **À venir** | Les prochaines exécutions de vos routines et vos rappels. |

## La barre d'intention

Pendant que vous écrivez, Mav devine la **forme** de votre phrase et l'affiche sous la boîte, avec la raison. Un clic, ou <kbd>Ctrl</kbd>/<kbd>⌘</kbd> + <kbd>1</kbd>…<kbd>7</kbd>, la corrige ; ce choix tient jusqu'à ce que la boîte soit vidée.

| Forme | Exemple | Ce que fait Mav |
| --- | --- | --- |
| **Ask** | « Quelle heure est-il à Lima ? » | Répond dans une conversation. |
| **Delegate** | « Compare les offres de fibre de mon quartier » | Lance une tâche de fond ; le résultat arrive dans *Livré* et en notification. |
| **Every…** | « Chaque lundi à 8 h, l'actualité tech » | Ouvre le formulaire de routine, déjà rempli. |
| **Watch** | « Préviens-moi quand ce prix passe sous 400 € » | Ouvre *Keep an eye on*, lien et seuil remplis. |
| **Remember** | « Retiens que je suis végétarien » | Enregistre le fait en mémoire, sans conversation. |
| **Remind** | « Rappelle-moi demain à 9 h d'envoyer la facture » | Crée le [rappel](routines.md#rappels) aussitôt et dit l'heure comprise. |
| **Goal** | « Mon objectif est de courir un semi en juin » | Ouvre le formulaire d'[objectif](routines.md#objectifs), date limite remplie. |

La forme est devinée à partir des mots, en français, en anglais et en espagnol : « chaque », « tous les » pour une routine, « préviens-moi », « surveille » pour une surveillance, « retiens que » pour la mémoire, « rappelle-moi » suivi d'un moment pour un rappel, « mon objectif », « je veux … d'ici » pour un objectif, « fais des recherches », « prépare » en début de phrase pour une tâche. La longueur seule ne compte pas : un long texte collé reste une question.

> [!TIP] Le petit Mav
> Dans une nouvelle conversation, le galet posé sur la barre suit ce que vous écrivez. Quand vous envoyez, il s'envole et devient la réponse.

## Raccourcis

| Touche | Action |
| --- | --- |
| <kbd>⌘</kbd> <kbd>K</kbd> | Rechercher et lancer une commande |
| <kbd>Alt</kbd> <kbd>N</kbd> | Nouvelle conversation |
| <kbd>Ctrl</kbd>/<kbd>⌘</kbd> <kbd>1</kbd>…<kbd>7</kbd> | Choisir la forme du message |
| <kbd>Échap</kbd> | Arrêter la réponse en cours |
| `/` | Commandes : `/new`, `/helper`, `/remember`, `/routine`, `/watch`, `/summary`, `/export` |
