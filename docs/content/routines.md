---
title: Routines et briefing
nav: Routines
description: Une routine fait quelque chose seule, à l'heure ou quand un événement arrive, et ne vous dérange que s'il y a quelque chose à dire. Les rythmes, les rappels ponctuels, les objectifs suivis, les conditions, le briefing du matin et les niveaux de proactivité.
replaces: routines>les-rythmes
---

Une routine est **une consigne et un rythme** : « dis-moi s'il faut un parapluie », chaque matin à 7 h. Chaque routine a sa conversation, où arrivent ses rapports et où vous pouvez poursuivre.

## Créer une routine

- Dans la barre, écrivez-la comme vous la diriez : « Chaque vendredi à 18 h, rappelle-moi d'arroser les plantes ». Mav reconnaît la forme **Every…** et ouvre le formulaire rempli. Il comprend le français, l'anglais et l'espagnol.
- Ou **Routines → New**, ou une idée toute prête de la page **Ideas**.
- Après une bonne réponse, Mav propose parfois d'en faire une routine.

## Les rythmes

| Rythme | Exemple |
| --- | --- |
| Chaque jour, à une heure | tous les jours à 7 h 30 |
| Certains jours | du lundi au vendredi à 8 h 30 |
| Chaque mois | le 1er, le 15, ou le dernier jour du mois |
| Toutes les quelques heures | toutes les 6 heures |
| Une seule fois | le 12 mars à 9 h, voir [les rappels](#rappels) |
| Avant un rendez-vous | 15 minutes avant chaque événement de votre [calendrier](courriel-agenda.md#agendas) |
| À l'arrivée d'un événement | un webhook, voir plus bas |

Une routine manquée (machine éteinte) est rattrapée une seule fois au retour. Une routine peut être mise en pause, ou **reportée** pour une durée.

## Les rappels {#rappels}

« Rappelle-moi demain à 9 h d'envoyer la facture » : la barre reconnaît la forme **Remind** et **crée le rappel aussitôt**, sans formulaire. Un message confirme l'heure comprise, avec **Change** pour la corriger.

| Ce que vous écrivez | Ce que Mav comprend |
| --- | --- |
| dans 20 minutes, in 2 hours | à partir de maintenant |
| demain, après-demain, tonight, mañana | le jour, à 9 h si aucune heure n'est donnée (19 h pour *ce soir*) |
| vendredi, on monday, el lunes | le prochain jour de ce nom |
| le 12, le 12 mars | ce jour-là, le mois suivant si la date est passée |
| à 18 h, at 6pm, a las 7 | l'heure ; demain si elle est déjà passée aujourd'hui |

Un **rappel** ne demande rien au modèle : à l'heure dite, il arrive tel quel en notification (⏰), même pendant les heures calmes, puis il disparaît de la liste. Dans le formulaire d'une routine, le rythme **Once** fait la même chose pour une consigne complète (« le 1er mars, vérifie les horaires du déménageur »), qui est alors confiée au modèle une fois, à la date choisie. Une date que Mav ne sait pas lire ouvre le formulaire.

## Les objectifs {#objectifs}

« Mon objectif est de lire 12 livres d'ici décembre » : la forme **Goal** ouvre un formulaire avec l'objectif et sa date limite (*By*). Un objectif est une routine qui **fait le point chaque semaine** (le dimanche à 18 h par défaut) : où vous en êtes d'après vos conversations et votre mémoire, ce qui reste, une suggestion pour la semaine. Le point arrive en notification (🎯).

Sur [Aujourd'hui](aujourdhui.md#lecran-aujourdhui), chaque objectif a sa barre : le temps écoulé depuis qu'il a été fixé, jusqu'à sa date limite, et le prochain point.

## Les conditions

Une routine peut ne tourner que si une condition est vraie : « seulement s'il va pleuvoir », un nombre au-dessus d'un seuil, un texte qui contient un mot, un jour de la semaine. Quand la condition est fausse, **rien n'est demandé au modèle** : pas de coût, pas de message.

## Déclencher par un webhook

**Réglages → Général → Webhook** donne une adresse et un jeton. Une routine en mode *événement* tourne quand un service extérieur envoie :

```bash
curl -X POST https://votre-mav/api/hooks/event \
  -H 'Content-Type: application/json' \
  -d '{"token": "…", "kind": "colis", "payload": {"statut": "livré"}}'
```

Le contenu de `payload` est donné à la routine. Voir l'[API](api.md#post-api-hooks-event).

## Le briefing du matin

**Réglages → Général → Daily briefing** : une heure, et Mav réunit chaque jour la météo de chez vous, ce qui s'est passé depuis la veille, ce qui attend une décision, vos rendez-vous et quelque chose lié à vos centres d'intérêt. **Brief me** le demande à tout moment.

## La proactivité

Chaque alerte est classée : critique, importante, utile, pour info. **Réglages → Général → How proactive is Mav?** décide de ce qui vous dérange :

| Niveau | Vous prévient |
| --- | --- |
| **Quiet** | du critique seulement |
| **Normal** | du critique et de l'important |
| **Chatty** | de tout |

Ce qui passe sous votre seuil est réuni dans **un récap quotidien** (19 h par défaut, `DIGEST_HOUR`). Les heures calmes (`NOTIFY_QUIET`, 23 h à 7 h par défaut) ne laissent passer que le critique.
