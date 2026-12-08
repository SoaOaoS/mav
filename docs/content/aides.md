---
title: Les aides
nav: Aides
description: L'Assistant répond et appelle une aide spécialisée quand un gros morceau de travail le demande. Les aides livrées, comment en choisir une, et comment créer la vôtre.
replaces: aides>les-aides-livrees
---

Vous parlez à **l'Assistant**. Il répond lui-même la plupart du temps, cherche sur le web et lit les pages qu'il lui faut. Pour un vrai morceau de travail, il appelle une aide, lui donne la sous-question précise et le contexte, puis réunit son travail dans une seule réponse. Vous voyez toujours qui répond.

## Les aides livrées {#les-aides-livrees}

| Aide | Pour |
| --- | --- |
| **Assistant** | Tout le quotidien : questions, plans rapides, messages, décisions. Il garde la mémoire à jour. |
| **Researcher** | Des recherches sourcées sur plusieurs sites, des comparaisons sérieuses. |
| **Writer** | Une lettre, un courriel délicat, un discours. |
| **Planner** | Un voyage de plusieurs jours, un plan de projet, un planning. |
| **Money** | Un budget, un achat important à peser. |
| **Market analyst** | Cours, volume et sentiment autour d'une valeur, tenus séparés. |
| **Reviewer** | Relire un changement de code avant qu'il parte en production. |
| **Orchestrator** | Poser une question à plusieurs aides et en tirer une décision. |

Choisir une aide soi-même : le bouton de l'aide sous la barre de saisie, ou `/helper` dans la conversation.

## Créer la vôtre

**Réglages → Helpers** : un nom, ce qu'elle sait faire (une phrase : l'Assistant s'en sert pour décider de l'appeler), ses instructions et ce qu'elle a le droit de faire. Une aide est un fichier Markdown dans `~/.config/opencode/agent/` :

```text title="~/.config/opencode/agent/jardinier.md"
---
description: Conseils de jardinage pour un balcon plein sud à Lyon
mode: all
permission:
  "*": deny
  webfetch: allow
  websearch: allow
---

Tu aides à entretenir un balcon plein sud. Tu tiens compte de la saison,
de la météo de la semaine, et tu proposes au plus trois gestes concrets.
```

> [!NOTE] Mises à jour
> Une aide livrée que vous n'avez pas modifiée est mise à jour avec Mav. Une aide modifiée est laissée telle quelle : Mav compare son empreinte à celle qu'il a livrée.

## Instructions pour toutes les aides

**Réglages → Helpers → Custom instructions** écrit le fichier `AGENTS.md` global du moteur : ce que vous y mettez vaut pour toutes les aides (« tutoie-moi », « réponds en espagnol »). Le [bilan d'ouverture](reponses.md#le-bilan-douverture) de chaque réponse vient d'un autre fichier, le prompt général de Mav, que ce réglage ne touche pas.
