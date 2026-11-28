# Feuille de route

Mav est un projet libre : pas d'offre payante, pas de version réservée. La
feuille de route dit dans quel ordre on avance et comment on sait qu'une
étape est finie. Le détail de chaque fonction est dans
[FEATURES.md](FEATURES.md).

Trois principes décident de l'ordre :

1. **Ça marche toujours.** Aucune réponse perdue, aucun « hors ligne » sans
   explication, aucune connexion qui casse le moteur.
2. **On délègue en confiance.** Ce que Mav fait se voit, se valide et
   s'annule.
3. **Mav vient à vous.** Votre courrier, votre agenda, vos messageries, sans
   effort de configuration.

Effort : **S** quelques jours · **M** une à deux semaines · **L** un vrai chantier.

## 0 — Fiabilité · fait

| | Étape | État |
| --- | --- | --- |
| 0.1 | Moteur épinglé, montée de version volontaire. | ✅ |
| 0.2 | Fichiers partagés écrits de façon atomique ; `opencode.json` modifié sous verrou. | ✅ |
| 0.3 | Réponses suivies par le flux d'événements du moteur, avec repli par lecture. | ✅ |
| 0.4 | Fichiers privés gardés en `0600`. | ✅ |

## 1 — Délégation · maintenant

| | Étape | Effort | Fini quand |
| --- | --- | --- | --- |
| 1.1 | Barre d'intention et écran Aujourd'hui. | M | ✅ Une phrase devient réponse, tâche, routine, surveillance ou fait. |
| 1.2 | Routage des modèles par message, raison affichée. | S | ✅ Les questions simples passent sur le modèle rapide. |
| 1.3 | Plan avant exécution pour les tâches déléguées (D1). | M | Une tâche longue montre son plan avant de partir. |
| 1.4 | File d'approbation unique (D2). | M | Aucune action sensible sans accord ou règle permanente. |
| 1.5 | Questions à choix (D3) et cascade de modèles (D4). | S | Moins d'allers-retours, aucune réponse ratée laissée telle quelle. |

## 2 — Connexions

| | Étape | Effort | Fini quand |
| --- | --- | --- | --- |
| 2.1 | Google et Microsoft par OAuth (C1). | L | Courrier et agenda connectés en un clic. |
| 2.2 | Pont Telegram ou Matrix (C2). | M | Une routine se suit sans ouvrir l'application. |
| 2.3 | Transférer un courriel pour déléguer (C3). | S | Un courriel transféré devient une tâche. |

## 3 — Confiance

| | Étape | Effort | Fini quand |
| --- | --- | --- | --- |
| 3.1 | Code en conteneur isolé (S1). | M | Exécuter du code ne touche plus la machine hôte. |
| 3.2 | Journal de tout ce que Mav a fait, avec annulation (S2). | M | Chaque action est listée avec son résultat. |
| 3.3 | Sauvegardes chiffrées et planifiées (S3). | S | Une sauvegarde volée est illisible. |

## 4 — Qualité des réponses

| | Étape | Effort | Fini quand |
| --- | --- | --- | --- |
| 4.1 | Banc d'essai de 50 tâches par profil (O1). | M | Aucun changement de prompt ou de moteur ne dégrade en silence. |
| 4.2 | Routage appris (D5). | M | Mieux sur les tâches difficiles, au même coût. |

## 5 — Communauté

| | Étape | Effort | Fini quand |
| --- | --- | --- | --- |
| 5.1 | Interface en français et en espagnol (P1). | M | Toute l'application dans la langue de la personne. |
| 5.2 | Guides pour contribuer une aide ou une connexion (`docs/agents/recipes.md`). | S | ✅ Une connexion s'ajoute sans lire le code. |
| 5.3 | Tableau Grafana et métriques (O2). | S | Mav se surveille comme le reste du serveur. |

## Comment une étape avance

Une pull request par étape, avec ses tests et, pour l'interface, un test
navigateur. Une étape est finie quand son « fini quand » est vrai sur une
vraie installation, pas quand le code est fusionné.
