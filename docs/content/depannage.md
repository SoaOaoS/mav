---
title: Dépannage
nav: Dépannage
description: Les problèmes courants, ce qu'ils veulent dire et comment les régler, en commençant par la commande qui vérifie tout.
replaces: depannage>tout-verifier
---

## Tout vérifier d'un coup {#tout-verifier}

```bash
mav doctor
```

Services, moteur, modèle, application, base, disque, permissions, certificat HTTPS et mises à jour, avec une piste pour chaque problème. Avec Docker : `docker compose ps` puis `docker compose logs`.

## « Assistant offline »

```bash
mav status
mav logs engine -n 50          # Docker : docker compose logs engine
```

Le plus souvent, la clé ou l'adresse du modèle est fausse : **Check & list models** dans **Réglages → Model** dit ce qui ne va pas.

## « Can't reach Mav »

Le bandeau dit que l'application ne joint plus le serveur : réseau coupé, Mav qui redémarre, proxy en panne. L'application réessaie seule et se remet à jour au retour ; un message tapé entre-temps reste là, avec **Send again**.

## `status=203/EXEC`

Le binaire du moteur manque. Installez-le puis redémarrez :

```bash
curl -fsSL https://opencode.ai/install | bash
sudo systemctl restart mav-server
```

## Une connexion bloque l'assistant

Mav vérifie une connexion avant de l'enregistrer, mais un serveur qui échoue au démarrage peut encore gêner le moteur. Désactivez-la dans **Réglages → Connections**, puis **Restart assistant**.

## Les routines ou les alertes n'arrivent pas

```bash
mav logs worker -n 50          # Docker : docker compose logs worker
```

Vérifiez que les notifications sont actives sur cet appareil (**Réglages → Général → Notifications → Send a test**), que vous n'êtes pas dans vos heures calmes, et le [niveau de proactivité](routines.md#la-proactivite).

## Repartir de zéro

:::tabs install
@tab Docker
```bash
docker compose down --volumes    # efface aussi la mémoire
```
@tab Installeur
```bash
mav uninstall
```
:::
