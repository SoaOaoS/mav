---
title: Modèles, routage et coûts
nav: Modèles et coûts
description: Choisir un fournisseur et un modèle, laisser Mav prendre le modèle rapide pour les questions simples, prévoir un modèle de secours, suivre la dépense et fixer un budget.
replaces: modele>choisir-un-modele recherche>recherche-web usage>couts-et-budget
---

## Choisir un modèle

**Réglages → Model** : un fournisseur, la clé, **Check & list models** qui la vérifie et remplit la liste, puis **Save**. Mav redémarre son moteur quelques secondes.

| Fournisseur | Ce qu'il faut |
| --- | --- |
| Anthropic, OpenAI, OpenRouter | Une clé d'API |
| Ollama local | L'adresse du serveur (`http://localhost:11434/v1`, ou `http://host.docker.internal:11434/v1` depuis Docker) |
| Ollama cloud | Une clé Ollama |
| Autre | Toute API compatible OpenAI : une adresse et une clé |

Une conversation peut avoir **son propre modèle** (menu de la conversation → *Model for this chat*), parmi ceux du même fournisseur.

## Le modèle d'arrière-plan

**Réglages → Usage → Model for background work** sert aux titres, à la mémoire et aux résumés. Un petit modèle rapide suffit et coûte peu.

## Le routage {#routage}

Avec un modèle d'arrière-plan, activez **Réglages → Usage → Pick the model for each message** : chaque message part sur le modèle rapide ou sur le principal, selon des règles lisibles.

| Va sur le modèle rapide | Va sur le principal |
| --- | --- |
| Une question courte (moins de 220 caractères) | Un plan, une analyse, une comparaison, un texte à écrire |
| Sans pièce jointe, sans lien | Une pièce jointe, un lien, du code |
| En début de conversation | Une longue conversation, un message de plus de 600 caractères |

Sous chaque réponse, Mav indique **quel modèle a écrit et pourquoi**. Une conversation qui a son propre modèle, les routines et les appels internes ne sont jamais réorientés.

## Le modèle de secours {#le-modele-de-secours}

**Réglages → Usage → Fallback model** : un second modèle, qui reprend la question quand le principal ne répond pas.

- Le fournisseur principal **renvoie une erreur** avant le premier mot (panne, clé refusée, modèle retiré) : Mav retire la question ratée et la repose au modèle de secours, une seule fois.
- Le **budget du mois** est épuisé avec l'action *refuser* : au lieu de refuser, les réponses passent sur le modèle de secours.

Sous la réponse, la ligne du modèle le dit : *fallback, the main model failed* ou *fallback, the monthly budget is used up*. Un modèle **Ollama** local est le choix naturel : il ne coûte rien et ne dépend pas d'internet. Donnez son nom (`ollama/llama3.1`) et, s'il n'est pas encore connecté, l'adresse du serveur Ollama : Mav l'ajoute à la configuration du moteur, qui redémarre une fois. Un champ vide supprime le secours : une panne est alors affichée telle quelle.

## Recherche web {#recherche-web}

Les aides lisent toujours les pages que vous leur donnez. **Réglages → Général → Built-in web search** leur permet de chercher elles-mêmes, via le service public d'Exa, gratuit et sans clé. Désactivé par défaut, puisque vos recherches partent alors chez un tiers. Une [connexion](connexions.md) de recherche, avec votre propre clé, reste possible.

## Coûts et budget {#couts-et-budget}

**Réglages → Usage** montre la dépense du mois, les jetons et un graphique sur 30 jours, répartis entre conversations, routines et travail de fond, ainsi que la vitesse habituelle d'une réponse. Fixez un **budget mensuel** : prévenir à 80 % et 100 %, ou refuser les nouvelles réponses une fois atteint. Un modèle local ne coûte rien ici. Avec un [modèle de secours](#le-modele-de-secours), le budget atteint fait basculer sur lui plutôt que de refuser.
