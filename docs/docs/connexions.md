---
title: Connexions
nav: Connexions
description: Brancher vos services à Mav par MCP. Plus de soixante connexions prêtes, avec un guide pas à pas, la connexion par compte quand le service le permet, et n'importe quel serveur MCP.
replaces: connexions>le-catalogue
---

Une connexion donne de nouveaux outils aux aides : lire vos tâches Todoist, chercher dans Notion, allumer une lampe de Home Assistant. Mav utilise le protocole ouvert [MCP](https://modelcontextprotocol.io).

## Le catalogue {#le-catalogue}

**Réglages → Connections** propose 64 services prêts, chacun avec un guide pour obtenir la clé et une indication de coût :

| Domaine | Exemples |
| --- | --- |
| Web et recherche | lire une page, un navigateur, Brave, DuckDuckGo, Tavily, Exa, Kagi, Perplexity, transcriptions YouTube |
| Savoir | Wikipédia, arXiv, Zotero, documentations techniques |
| Quotidien | heure et fuseaux, météo, vos fichiers, traduction |
| Voyage | Google Maps, vols (Kiwi.com) |
| Notes et tâches | Notion, Todoist, Linear, monday.com, Airtable, Obsidian, Miro |
| Travail | Slack, Jira et Confluence, HubSpot, Intercom, Canva |
| Automatisation | Zapier, Make, n8n |
| Développement | GitHub, GitLab, Sentry, Vercel, Supabase, Hugging Face… |
| Données | PostgreSQL, MongoDB, SQLite |
| Argent | Stripe, PayPal, Shopify, cours de bourse et de crypto |
| Maison et médias | Home Assistant, voix ElevenLabs |

Remplissez la clé, ou connectez-vous simplement pour les services qui proposent une connexion par compte (OAuth). Mav **vérifie** une connexion avant de l'enregistrer.

## Ajouter n'importe quel serveur MCP

**Custom…** accepte un serveur local (une commande, lancée par Node.js ou `uv`) ou distant (une adresse). Les secrets restent dans la configuration du moteur, masqués dans l'application.

```json title="Une connexion dans opencode.json"
{
  "mcp": {
    "meteo": {
      "type": "local",
      "command": ["npx", "-y", "@acme/meteo-mcp"],
      "environment": { "METEO_KEY": "…" }
    }
  }
}
```

> [!WARNING] Une connexion qui ne démarre pas
> Un serveur qui échoue au démarrage peut gêner le moteur. Désactivez-le dans **Réglages → Connections**, puis **Restart assistant**.
