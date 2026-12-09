---
title: Parler à Mav
nav: Parler à Mav
description: Une conversation à voix haute, comme un coup de fil. Vous parlez, Mav réagit tout de suite, vous pouvez lui couper la parole, et pendant que vous discutez des aides font les recherches en arrière-plan. Sa voix, Piper, est faite sur votre machine et s'installe toute seule.
---

Le bouton en forme d'ondes, à côté du micro dans la boîte de saisie, ouvre une **conversation à voix haute**, pensée comme **un appel** : Mav réagit tout de suite, vous pouvez lui couper la parole, et ce qui prend du temps (chercher sur le web, comparer, écrire) part chez **une aide qui travaille en arrière-plan** pendant que la conversation continue. Le grand Mav au centre de l'écran vit l'appel avec vous :

| Ce qu'il fait | Ce que vous voyez |
| --- | --- |
| **Il écoute** | Un anneau de barres bouge au son de votre voix, son œil vous regarde, ce que vous dites s'écrit dessous. |
| **Il réfléchit** | Il lève les yeux, un arc tourne autour de lui, et l'écran dit ce qu'il fait. |
| **Il parle** | Sa bouche et l'anneau suivent sa voix, il rebondit un peu, et les mots de la phrase s'allument à mesure qu'il les dit. |
| **Une aide travaille** | Une pastille au-dessus de lui (*Working on it*), puis *Done* quand le résultat est là. |

En haut, la durée de l'appel. La conversation est **une conversation ordinaire** : celle qui est ouverte, ou une nouvelle. Tout y reste, à relire ensuite.

## Une conversation, de bout en bout

:::steps
### Parler
Ouvrez l'écran (le bouton d'ondes, `/voice`, ou le raccourci **Talk** de l'application sur téléphone). Mav dit bonjour, puis écoute. Parlez naturellement : il comprend la fin de votre phrase tout seul.

### L'écouter
Ses premiers mots arrivent **tout de suite** : une réaction, comme quelqu'un au téléphone (« Ah, bonne idée ! »), dite dès qu'elle est écrite. S'ils tardent, un petit « Hmm… » remplit le silence. Puis il répond **phrase par phrase** pendant que la réponse s'écrit.

### Enchaîner
Quand il a fini, il écoute de nouveau (le mode **Hands-free**) : la conversation continue sans toucher à rien. Parlez pendant qu'il parle pour **lui couper la parole**. Dites « au revoir » ou « c'est tout » pour raccrocher, ou touchez le bouton rouge.
:::

| Geste | Effet |
| --- | --- |
| Parler pendant qu'il parle | Il **s'arrête** et vous écoute, et sait où il en était (*Cut in by talking*, dans ses réglages). |
| Toucher Mav, ou le grand bouton, pendant qu'il parle ou réfléchit | Pareil, sans parler. |
| Toucher pendant qu'il écoute | Vous avez fini de parler : il envoie ce qu'il a entendu. |
| Le micro barré | **Muet** : Mav n'écoute plus tout seul, l'appel continue. |
| Le bouton rouge, ou <kbd>Échap</kbd> | **Raccrocher** ; une réponse en cours continue dans la conversation. |
| <kbd>Espace</kbd> | Comme toucher Mav. |
| Le clavier, en bas à gauche | Écrire au lieu de parler : Mav répond toujours à voix haute. |

> [!NOTE] Couper la parole
> Pendant que Mav parle, le micro reste ouvert, avec l'annulation d'écho du navigateur, pour vous entendre par-dessus sa voix : il faut un quart de seconde de voix au-dessus du bruit de la pièce, pas une toux. Avec des haut-parleurs forts et sans casque, s'il se coupe tout seul, désactivez **Cut in by talking**.

## Pendant que vous parlez, des aides travaillent {#aides-de-fond}

Au téléphone, personne n'aime attendre en silence pendant que l'autre cherche. Pendant un appel, Mav **ne fait pas lui-même** ce qui est long : il confie la tâche à **une aide**, qui travaille dans une conversation à elle, et continue de vous parler.

:::steps
### Il confie
« Trouve-moi un restaurant de ramen près de la gare, ouvert ce soir. » Mav répond aussitôt (« Bonne idée, je regarde ça ! »), et une aide part avec la tâche, écrite pour quelqu'un qui n'a pas entendu l'appel : le lieu, l'heure, ce que vous avez déjà dit, votre mémoire.

### Vous continuez
La pastille *Working on it* s'affiche au-dessus de Mav. Pendant ce temps, vous parlez d'autre chose, ou de la même : il vous pose la question qui aidera, ou passe à la suite. Jusqu'à trois aides à la fois ; la croix de la pastille en arrête une.

### Il vous le dit
Quand l'aide a fini, Mav vous le dit **dès que vous ne parlez plus**, en deux phrases (« Bon, j'ai trouvé : Ichiran, à cinq minutes, ouvert jusqu'à 23 h. Je te le garde ? »). Le rapport complet reste dans la conversation, dans une carte *Helper's report*.
:::

Dans la conversation, la réponse de Mav montre une carte **Handed to a helper** à l'endroit où il a confié la tâche. Si vous raccrochez avant la fin, l'aide termine quand même, et Mav écrit son résultat dans la conversation.

> [!TIP] Une réponse en une seconde
> Pendant un appel, les tours de Mav se passent des outils lents (recherche, lecture de pages, sous-agents) : ce sont ceux des aides. Avec le **routage** activé (Réglages → Usage), c'est aussi le **modèle rapide** qui parle : il n'a qu'à converser, les aides utilisent le modèle principal. `MAV_CALL_HELPERS=0` revient à l'ancien fonctionnement : Mav utilise ses outils lui-même, en disant d'abord ce qu'il fait.

## Des réponses faites pour être entendues

Une réponse demandée à voix haute reçoit, en plus du [prompt général](reponses.md#le-bilan-douverture), un **prompt d'appel** (`dashboard/server/prompt_voice.md`), écrit comme un appel téléphonique :

| La règle | Pourquoi |
| --- | --- |
| **Parler tout de suite** : une réaction en quelques mots, avec de l'émotion | un silence au téléphone fait croire que la ligne a coupé |
| Deux à quatre phrases par tour, des mots parlés, des contractions | on écoute, on ne lit pas |
| Aucun Markdown, ni liste ni tableau ni lien ; les nombres et les dates dits comme on les dit | ce qui ne se dit pas ne s'écrit pas |
| Ne jamais répéter la même ouverture ou la même réaction | ne pas sonner comme un robot |
| Un mot mal compris : prendre le sens le plus probable, vérifier un nom ou un chiffre au passage | la reconnaissance de la parole se trompe |
| Coupé : répondre à ce que vous venez de dire, sans finir l'ancienne phrase | comme dans une vraie conversation |

S'y ajoutent **comment confier une tâche à une aide** (`prompt_call_helpers.md`) et, pour l'aide elle-même, **son brief** (`prompt_helper.md` : faire la tâche en entier, sans poser de question, et rendre un rapport : la réponse d'abord, puis les faits). Une adresse ou du code restent dans la conversation, pas dans la voix. Par sécurité, l'application retire de toute façon ce qui ne se lit pas : le code, les tableaux, les liens, les émojis, les suites proposées, les tâches confiées.

## La voix

Par défaut, Mav parle avec **[Piper](#piper)**, une voix naturelle faite sur sa machine, qu'il **installe tout seul** la première fois. La voix du navigateur ne sert que si vous la choisissez, ou si Piper ne peut pas s'installer (un Raspberry Pi en 32 bits, par exemple). Dans ce cas, Mav choisit **une voix d'homme** dans votre langue, de la meilleure qualité disponible :

| Appareil | Voix choisie, en français |
| --- | --- |
| Mac, iPhone, iPad | Thomas |
| Windows, Edge | Paul sous Windows ; Henri ou Rémy dans Edge (ses voix *Natural* sont les meilleures) |
| Chrome sur ordinateur | la voix d'homme du système si elle existe, sinon celle de Google |
| Android | une voix d'homme de Google si elle est installée |

Le bouton de réglages, en bas à droite de l'écran, change la **voix** et la **vitesse** pour cet appareil, et propose **Hear it** pour l'essayer. La voix de Mav sert aussi à **Read aloud** sous une réponse, et à **Read answers aloud** (Réglages → Général), qui lit chaque réponse de la conversation.

> [!NOTE] La reconnaissance de la parole
> Chrome et Edge envoient le son à leur service de reconnaissance (Google, Microsoft) ; Safari passe par Apple. Firefox ne sait pas écouter : écrivez, ou installez un serveur de transcription (plus bas). Le micro n'est ouvert que pendant que Mav écoute.

## Qui parle

**Réglages → Général → Mav's voice** (le propriétaire seulement ; chacun s'en sert ensuite) décide de la voix de Mav :

| Choix | La voix | Pour qui |
| --- | --- | --- |
| **Piper, offline** (par défaut) | une voix naturelle faite **sur la machine de Mav**, sans Internet ni compte | le meilleur choix en français |
| **Voice server** | OpenAI, ou un serveur à vous (Kokoro, Speaches) | l'anglais le plus naturel |
| **Browser** | celle du navigateur, différente d'un appareil à l'autre | si rien d'autre ne marche |

Avec Piper ou un serveur, la **bouche de Mav suit vraiment le son**. Et si la voix ne répond plus pendant une conversation, Mav le dit une fois et continue avec celle du navigateur. Un serveur de voix réglé avant l'arrivée de Piper reste la voix de Mav.

## Piper, sur votre machine {#piper}

[Piper](https://github.com/OHF-Voice/piper1-gpl) fabrique la voix sur la machine où tourne Mav : rien ne part sur Internet, rien ne se paie, et il reste rapide même sur un Raspberry Pi. Ses voix sont naturelles, dans une quarantaine de langues, et Mav propose d'abord **des voix d'homme**.

**Mav s'en occupe tout seul.** Au démarrage, puis la première fois que l'application s'ouvre dans une langue, il installe Piper dans son propre dossier (`piper/venv`, environ 300 Mo, quelques minutes, sans toucher au reste du système) et télécharge **la voix d'homme suggérée** pour cette langue (Tom en français). Pendant ce temps, l'écran d'appel dit *Getting my voice ready… 40 %* et Mav **écrit** ses phrases à l'écran au lieu de les dire avec la voix du navigateur ; dès que Piper est prêt, il parle avec. `MAV_PIPER_AUTO=0` laisse cela aux Réglages. Une installation ratée est retentée dix minutes plus tard.

Pour choisir une autre voix, ou installer à la main :

:::steps
### Installer Piper
Choisissez **Piper, offline**, puis **Install Piper** (s'il n'est pas déjà installé). Mav montre l'avancement.

### Télécharger une voix
La langue de votre appareil est déjà choisie. En tête : la voix suggérée, puis les autres voix d'homme ; **More voices** montre les autres. **Download** l'apporte (une voix *medium* fait environ 60 Mo), vérifiée avec sa taille et sa somme MD5.

### L'écouter
**Hear it** la fait parler. La première voix d'une langue la parle aussitôt ; **Use** en choisit une autre, et une voix à plusieurs personnes propose un **Speaker** (l'homme d'abord).
:::

| Langue | Voix suggérée | Autres voix d'homme |
| --- | --- | --- |
| Français | **Tom** (`fr_FR-tom-medium`) | Gilles, Pierre (dans *upmc*) |
| Anglais | **Ryan** (`en_US-ryan-medium`) | Joe, John, Norman, Bryce, Alan (britannique) |
| Espagnol | **Davefx** (`es_ES-davefx-medium`) | Ald (mexicain), Carlfm |
| Allemand | **Thorsten** (`de_DE-thorsten-medium`) | |
| Italien | **Riccardo** (`it_IT-riccardo-x_low`) | |

Chaque langue garde **sa** voix : Mav répond en français avec Tom et en anglais avec Ryan, selon la langue de l'appareil. Une langue sans voix Piper est dite par le navigateur.

:::tabs piper
@tab Déjà installé
Si Piper est déjà là, Mav le trouve, dans cet ordre :

1. `MAV_PIPER_PYTHON` : un Python qui a Piper (`pip install piper-tts`) ;
2. celui que Mav a installé (`piper/venv`) ;
3. le Python de Mav lui-même ;
4. la commande `piper` (avec `pipx install piper-tts`, son propre Python s'en sert ; `MAV_PIPER_BIN` en nomme une autre). Une version compilée de Piper marche aussi, lancée à chaque phrase.
@tab Voix copiées à la main
Une voix, ce sont deux fichiers : `nom.onnx` et `nom.onnx.json`. Copiez-les dans `piper/voices` (dans le dossier de Mav, `~/bot` par défaut) : elles apparaissent dans la liste, avec leur langue.
@tab Sans Internet
La liste des voix vient de [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) ; Mav la garde une semaine. Hors ligne, il montre sa courte liste de voix d'homme. `MAV_PIPER_VOICES_URL` désigne un miroir.
:::

> [!NOTE] Comment ça tourne
> Mav lance Piper dans un petit processus à part (`dashboard/server/piper_worker.py`), avec le Python qui a Piper : le serveur de Mav reste sans dépendance. Ce processus garde la voix en mémoire, si bien que chaque phrase arrive en une fraction de seconde. Il démarre à la première phrase (ou dès que l'écran de conversation s'ouvre), et s'arrête après un quart d'heure sans servir. Ce qu'il écrit est dans `piper/piper.log`.

Si l'installation échoue, Mav dit pourquoi et quoi faire : `python3-venv` manquant (`sudo apt install python3-venv`), un Raspberry Pi en 32 bits (Piper demande un système 64 bits), un disque plein ou pas d'Internet.

## Un serveur de voix {#serveur-de-voix}

Pour l'anglais le plus naturel, ou une écoute dans tous les navigateurs, choisissez **Voice server**. Tout serveur qui parle l'API audio d'OpenAI convient :

:::tabs voice
@tab OpenAI
Choisissez **OpenAI** : l'adresse, le modèle de voix (`gpt-4o-mini-tts`), la voix **onyx**, grave et masculine, et la transcription (`gpt-4o-mini-transcribe`) se remplissent. Si votre modèle principal est chez OpenAI, sa clé sert aussi ici ; sinon, donnez-en une. Autres voix d'homme : *ash*, *echo*, *ballad*. OpenAI facture la voix à l'usage.
@tab Kokoro, chez vous
[Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) tourne sur votre machine, sans clé ni coût, et parle très bien anglais :

```bash
docker run -d --name kokoro -p 8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu
```

Choisissez **Kokoro** : `http://localhost:8880/v1`, la voix *am_michael* (homme, américain) ou *bm_george* (homme, britannique). En français, Kokoro n'a qu'une voix de femme (*ff_siwis*) : préférez [Piper](#piper) pour une voix d'homme française.
:::

Pour la transcription sur votre machine, [Speaches](https://github.com/speaches-ai/speaches) (faster-whisper) parle la même API : son adresse et un modèle Whisper dans **Transcription model**. Un serveur qui ne fait que la transcription laisse la voix à qui l'avait : **Piper peut parler pendant que le serveur écoute**. Sans modèle de transcription, Mav écoute avec le navigateur.

**Hear it** enregistre et fait parler le serveur. La clé est rangée avec celles des fournisseurs, dans le fichier d'environnement du moteur (`MAV_VOICE_API_KEY`), et n'est jamais renvoyée à l'application. La **vitesse** choisie sur l'appareil s'applique aussi à Piper et au serveur.
