---
title: Exécuter du code
nav: Exécuter du code
description: Laisser les aides calculer exactement, analyser un tableur ou produire un vrai fichier, en exécutant du code sur votre machine. Désactivé par défaut, et pourquoi.
replaces: code>activer
---

## Activer {#activer}

Désactivé par défaut. Le propriétaire l'active dans **Réglages → Général → Run code and commands**. Les aides peuvent alors :

- calculer exactement plutôt qu'à vue d'œil ;
- analyser un tableur ou un fichier joint ;
- convertir un fichier, produire un vrai `.xlsx`, `.docx`, `.pdf` ou `.png` ;
- vous le remettre sous forme de carte de téléchargement dans la conversation.

## Où le code s'exécute

> [!WARNING] Ce n'est pas un bac à sable
> Le code s'exécute **sur votre machine**, sous l'utilisateur de Mav, dans son dossier de travail (`~/workspace/code`, ou `MAV_CODE_DIR`), sans les clés dans son environnement. Avec Docker, dans le conteneur de Mav. N'activez cette option que si vous faites confiance à ce que vous demandez.

Les outils donnés aux aides : `run_python`, `run_command`, `write_file`, `read_file`, `list_files`, `save_to_chat` (remettre un fichier dans la conversation) et `load_from_chat` (reprendre une pièce jointe).
