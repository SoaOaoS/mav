---
title: Claude Code et Codex, avec votre abonnement
nav: Agents de code
description: Confier du code et des dépôts à Claude Code et à Codex avec votre propre abonnement, connecter GitHub ou GitLab, choisir ce que chaque agent peut ouvrir, et ce qui protège vos accès.
---

Mav garde son moteur et votre modèle pour la conversation. Pour le code, il peut confier la tâche à deux programmes spécialisés, **Claude Code** et **Codex**, qui travaillent sur votre serveur avec **votre abonnement**, sans clé d'API. Tout se règle dans **Réglages → Agents**.

## Mettre en place

:::tabs install
@tab Installeur
Rien à faire : `mav update` prépare le service `mav-agent-runner`. Pour ne pas l'avoir : `sudo MAV_NO_AGENTS=1 mav update --local`, choix gardé aux mises à jour suivantes.

@tab Docker
Ajoutez un secret dans `.env`, puis démarrez le profil `agents` :

```bash
echo "MAV_RUNNER_TOKEN=$(openssl rand -hex 32)" >> .env
```

```bash
docker compose --profile agents up -d
```

Sur un hôte Ubuntu 23.10 ou plus récent, autorisez d'abord les espaces de noms dont le bac à sable a besoin : `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`. Ce réglage vaut pour toute la machine ; avec l'installeur, seul le service de Mav est concerné.
:::

Le propriétaire installe ensuite chaque programme d'un clic. Mav télécharge la version officielle qu'il a testée et vérifie son empreinte.

## Se connecter

:::steps
### Lancer la connexion

**Connect** sur la carte de Claude Code ou de Codex, puis **Open the sign-in page**.

### Autoriser l'accès

Sur la page du fournisseur, avec votre propre compte.

### Échanger le code

Claude Code donne un code à coller dans Mav. Pour Codex, c'est l'inverse : tapez sur sa page le code que Mav affiche, et la fenêtre se ferme seule.
:::

Chaque personne connecte **son** compte. C'est le programme officiel qui se connecte et garde ses identifiants dans un dossier privé du serveur : Mav ne les lit pas, et ils ne passent jamais par le navigateur.

> [!WARNING] Un abonnement est personnel
> Ce que font les agents compte dans les limites de votre abonnement, avec votre usage habituel. Les conditions d'Anthropic permettent de se connecter au programme Claude Code non modifié avec son propre abonnement, pour un usage individuel ordinaire ; elles interdisent de partager un compte. Vérifiez celles d'OpenAI pour Codex. Pour un usage intensif ou à plusieurs, une clé d'API est faite pour ça : [Choisir un modèle](modeles.md).

## S'en servir

- **Dans une conversation**, choisissez Claude Code ou Codex comme n'importe quelle [aide](aides.md). Ils n'apparaissent que pour qui les a connectés. **Stop** arrête l'agent. Vous pouvez passer de l'un à l'autre, ou revenir à Mav, dans la même conversation : le suivant reçoit ce qui a été dit.
- **Dans une [routine](routines.md)**, par exemple « chaque matin, quelles demandes de fusion m'attendent ? ».
- **Depuis Réglages → Agents**, avec le journal en direct.

**Le modèle** utilisé est le premier trouvé dans cet ordre : celui de la conversation ou de la tâche, votre réglage, celui du propriétaire pour tout le monde, puis celui du programme. Menu `…` d'une conversation → **Model** pour choisir le modèle et le dépôt de celle-ci.

Si l'agent ne peut pas répondre (limite atteinte, modèle refusé, session expirée), Mav le dit et propose de réessayer, de changer de modèle ou de poser la question à Mav.

## Vos limites

**Réglages → Agents → Limits** montre ce qu'il reste de chaque abonnement : la fenêtre de 5 heures et celle de la semaine, en pourcentage consommé, avec l'heure de remise à zéro, telles que le fournisseur les rapporte. Le serveur les demande avec le jeton de la connexion, et les garde deux minutes ; **Refresh** les relit tout de suite.

Sous chaque agent, les jetons que ses tâches lancées depuis Mav ont consommés aujourd'hui et sur les 7 derniers jours, avec une barre par jour. Ce ne sont que les tâches passées par Mav : l'usage de Claude Code ou de Codex ailleurs n'est pas compté là.

## GitHub et GitLab

**Réglages → Agents → Your Git accounts.** Trois façons pour GitHub : un jeton *fine-grained* (conseillé), la connexion par code avec une GitHub App, ou les jetons d'une heure d'une GitHub App installée. Pour GitLab, un jeton personnel, de projet ou de compte *bot*, sur gitlab.com ou sur [votre propre instance](#gitlab-auto-heberge).

Mav accepte les jetons GitHub classiques ou fine-grained et les jetons GitLab, y compris administrateur, avec les scopes que vous choisissez. Un jeton qui vit plus de 90 jours ou sans expiration est accepté avec un avertissement. Ces mêmes comptes servent aussi à Mav dans la conversation : il peut lister les dépôts et appeler l'API GitHub/GitLab avec vos droits, sans jamais voir le jeton.

Rien n'est ouvert aux agents tant que vous ne l'avez pas permis, **agent par agent et dépôt par dépôt** :

| Droit | Ce que l'agent peut faire |
| --- | --- |
| **Read** | Travailler sur une copie locale et proposer des changements. Il ne reçoit jamais de jeton capable d'écrire ; une GitHub App ou un jeton GitLab limité à la lecture lui donnent un jeton qui sait seulement lire. |
| **Read and write** | Aussi pousser une branche et ouvrir une demande de fusion. |

Avec le réglage **Read only** (sous *More options*), un agent ne change rien, ni dans la copie ni sur le serveur : même avec le droit d'écrire, il ne reçoit pas de jeton qui le permette.

Un agent travaille sur une branche `agent/…`. Il ne pousse pas sur la branche principale et ne réécrit pas l'historique, mais ce garde-fou est dans sa copie : **protégez la branche principale** sur GitHub ou GitLab, c'est la vraie serrure.

## Votre propre GitLab {#gitlab-auto-heberge}

Le propriétaire donne son adresse, puis chacun connecte son compte.

:::steps
### Donner l'adresse

**Réglages → Agents**, bouton **Address** sur la carte GitLab. Par exemple `https://gitlab.example.com`, `https://192.168.1.20:8443` ou `https://example.com/gitlab`. Mav vérifie qu'un GitLab répond avant d'enregistrer ; s'il est seulement éteint, **Save anyway** garde l'adresse.

### Ajouter son certificat, s'il est signé par vous

Collez le certificat de votre autorité (`-----BEGIN CERTIFICATE-----`), jamais sa clé. Il sert à Mav, à Git et aux outils des agents.

### Créer un compte pour les agents

Dans GitLab, un compte avec le rôle *Developer* sur les projets utiles, ou administrateur si vous le voulez : Mav accepte le jeton tel quel.

### Connecter son jeton

Sur la carte GitLab, **Connect**. Droits du jeton : `read_api` et `read_repository` pour lire, `api` et `write_repository` pour ouvrir des demandes de fusion. GitLab 15.5 ou plus récent.
:::

Seul le serveur de Mav doit joindre GitLab : rien n'est à ouvrir sur Internet. Le service passe par le DNS de la machine ; avec Docker, un nom qui n'existe que dans son `/etc/hosts` n'est pas vu, donnez l'adresse IP. Une adresse en `http://` est acceptée sur un réseau privé seulement, car les jetons y circulent en clair.

Il y a une seule adresse pour toute la famille. Pour en changer, déconnectez d'abord les comptes GitLab.

## Les instructions communes

Un seul `AGENTS.md` pour les deux agents, dans **Réglages → Agents**. Ils le lisent avant les règles du dépôt. Seul le propriétaire le modifie ; les versions précédentes sont gardées, et aucun agent ne peut y écrire.

## Ce qui protège vos accès {#protection}

- Le service a son propre compte Linux (`mavagent`) et ses propres dossiers. Avec l'installeur, il ne peut écrire que dans `/var/lib/mav-agents`.
- Chaque commande tourne dans un **bac à sable** (bubblewrap) qui ne montre que le système en lecture seule, le dossier de la personne et le dépôt choisi. Sans bac à sable, rien ne tourne.
- Les jetons Git sont chiffrés sur le disque (AES-256-GCM). Un agent reçoit au plus celui que vous lui avez accordé, le temps de sa tâche. Ils sont retirés des journaux et ne reviennent jamais au navigateur.
- Le journal garde qui, quand, quel modèle, la durée et le résultat, avec le début de la demande seulement.

> [!WARNING] Ce que cela ne protège pas
> Un agent a accès au réseau, y compris au vôtre, et un jeton *Read and write* est entre ses mains pendant sa tâche. Un dépôt ou une page piégés peuvent chercher à le détourner. Donnez des jetons limités aux dépôts utiles. Un jeton personnel vaut pour tous les dépôts qu'il ouvre, même si vous n'en cochez qu'un.

## Sauvegarde et départ

Les échanges avec les agents sont dans la [sauvegarde](mettre-a-jour.md#sauvegarder) de Mav. Les connexions, les jetons, les copies de dépôts et `AGENTS.md` n'y sont pas : après une réinstallation, reconnectez vos comptes. **Disconnect** efface les identifiants du serveur, et retirer une personne de la [famille](famille.md) efface tout ce que le service gardait pour elle.

## En cas de problème

`mav doctor` dit si le bac à sable fonctionne, `mav logs agents` montre le journal du service. Avec Docker : `docker compose logs agents`.
