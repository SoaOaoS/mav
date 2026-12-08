---
title: Parler à Mav
nav: Parler à Mav
description: Une conversation à voix haute. Vous parlez, Mav écoute, réfléchit et vous répond avec sa voix, une voix d'homme par défaut, pendant que le petit Mav s'anime. Sans rien installer, avec Piper sur votre machine, ou avec un serveur de voix.
---

Le bouton en forme d'ondes, à côté du micro dans la boîte de saisie, ouvre une **conversation à voix haute**. Vous parlez, Mav vous répond de vive voix, et le grand Mav au centre de l'écran vit la conversation avec vous :

| Ce qu'il fait | Ce que vous voyez |
| --- | --- |
| **Il écoute** | Des cercles partent de lui au rythme de votre voix, son œil vous regarde, ce que vous dites s'écrit dessous. |
| **Il réfléchit** | Il lève les yeux, des bulles apparaissent, et l'écran dit ce qu'il fait (*Searching the web…*). |
| **Il parle** | Sa bouche suit la voix, il rebondit et se balance un peu, la phrase en cours s'affiche en grand. |

La conversation est **une conversation ordinaire** : celle qui est ouverte, ou une nouvelle. Tout y reste, à relire ensuite.

## Une conversation, de bout en bout

:::steps
### Parler
Ouvrez l'écran (le bouton d'ondes, `/voice`, ou le raccourci **Talk** de l'application sur téléphone). Mav dit bonjour, puis écoute. Parlez naturellement : il comprend la fin de votre phrase tout seul.

### L'écouter
Il commence par redire ce que vous voulez, en une phrase, puis travaille, et répond **phrase par phrase** pendant que la réponse s'écrit : pas besoin d'attendre la fin pour entendre le début.

### Enchaîner
Quand il a fini, il écoute de nouveau (le mode **Hands-free**) : la conversation continue sans toucher à rien. Dites « au revoir » ou « c'est tout » pour terminer, ou touchez la croix.
:::

| Geste | Effet |
| --- | --- |
| Toucher Mav, ou le grand bouton, pendant qu'il parle ou réfléchit | Il **s'arrête** et vous écoute. |
| Toucher pendant qu'il écoute | Vous avez fini de parler : il envoie ce qu'il a entendu. |
| <kbd>Espace</kbd> | Comme toucher Mav. |
| <kbd>Échap</kbd> | Fermer l'écran ; la réponse en cours continue dans la conversation. |
| Le clavier, en bas à gauche | Écrire au lieu de parler : Mav répond toujours à voix haute. |

## Des réponses faites pour être entendues

Une réponse demandée à voix haute reçoit, en plus du [prompt général](reponses.md#le-bilan-douverture), un **prompt de voix** (`dashboard/server/prompt_voice.md`) : phrases courtes, aucun Markdown, ni liste ni tableau ni lien, les nombres et les dates dits comme on les dit, une seule question à la fois. Une adresse ou du code restent dans la conversation, pas dans la voix. Par sécurité, l'application retire de toute façon ce qui ne se lit pas : le code, les tableaux, les liens, les émojis, les suites proposées.

## La voix

Par défaut, Mav parle avec **la voix du navigateur**, et choisit **une voix d'homme** dans votre langue, de la meilleure qualité disponible :

| Appareil | Voix choisie, en français |
| --- | --- |
| Mac, iPhone, iPad | Thomas |
| Windows, Edge | Paul sous Windows ; Henri ou Rémy dans Edge (ses voix *Natural* sont les meilleures) |
| Chrome sur ordinateur | la voix d'homme du système si elle existe, sinon celle de Google |
| Android | une voix d'homme de Google si elle est installée |

Le bouton de réglages, en bas à droite de l'écran, change la **voix** et la **vitesse** pour cet appareil, et propose **Hear it** pour l'essayer. Le même choix sert à **Read answers aloud** (Réglages → Général), qui lit chaque réponse de la conversation.

> [!NOTE] La reconnaissance de la parole
> Chrome et Edge envoient le son à leur service de reconnaissance (Google, Microsoft) ; Safari passe par Apple. Firefox ne sait pas écouter : écrivez, ou installez un serveur de transcription (plus bas). Le micro n'est ouvert que pendant que Mav écoute.

## Qui parle

**Réglages → Général → Mav's voice** (le propriétaire seulement ; chacun s'en sert ensuite) décide de la voix de Mav :

| Choix | La voix | Pour qui |
| --- | --- | --- |
| **Browser** | celle du navigateur, différente d'un appareil à l'autre | rien à installer |
| **Piper, offline** | une voix naturelle faite **sur la machine de Mav**, sans Internet ni compte | le meilleur choix en français |
| **Voice server** | OpenAI, ou un serveur à vous (Kokoro, Speaches) | l'anglais le plus naturel |

Avec Piper ou un serveur, la **bouche de Mav suit vraiment le son**. Et si la voix ne répond plus pendant une conversation, Mav le dit une fois et continue avec celle du navigateur.

## Piper, sur votre machine {#piper}

[Piper](https://github.com/OHF-Voice/piper1-gpl) fabrique la voix sur la machine où tourne Mav : rien ne part sur Internet, rien ne se paie, et il reste rapide même sur un Raspberry Pi. Ses voix sont naturelles, dans une quarantaine de langues, et Mav propose d'abord **des voix d'homme**.

:::steps
### Installer Piper
Choisissez **Piper, offline**, puis **Install Piper**. Mav l'installe dans son propre dossier (`piper/venv`, environ 300 Mo, quelques minutes) sans toucher au reste du système, et montre l'avancement.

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
