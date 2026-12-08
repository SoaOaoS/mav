---
title: Parler à Mav
nav: Parler à Mav
description: Une conversation à voix haute. Vous parlez, Mav écoute, réfléchit et vous répond avec sa voix, une voix d'homme par défaut, pendant que le petit Mav s'anime. Sans rien installer, ou avec un serveur de voix pour un meilleur son.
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

## Un serveur de voix {#serveur-de-voix}

Pour une voix plus naturelle, **une bouche qui suit vraiment le son**, et une écoute dans tous les navigateurs, donnez à Mav un serveur de voix : **Réglages → Général → Voice server** (le propriétaire seulement ; chacun s'en sert ensuite). Tout serveur qui parle l'API audio d'OpenAI convient :

:::tabs voice
@tab OpenAI
Choisissez **OpenAI** : l'adresse, le modèle de voix (`gpt-4o-mini-tts`), la voix **onyx**, grave et masculine, et la transcription (`gpt-4o-mini-transcribe`) se remplissent. Si votre modèle principal est chez OpenAI, sa clé sert aussi ici ; sinon, donnez-en une. Autres voix d'homme : *ash*, *echo*, *ballad*. OpenAI facture la voix à l'usage.
@tab Kokoro, chez vous
[Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) tourne sur votre machine, sans clé ni coût, et parle très bien anglais :

```bash
docker run -d --name kokoro -p 8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu
```

Choisissez **Kokoro** : `http://localhost:8880/v1`, la voix *am_michael* (homme, américain) ou *bm_george* (homme, britannique). En français, Kokoro n'a qu'une voix de femme (*ff_siwis*) : préférez Piper pour une voix d'homme française.
@tab Piper, en français
[openedai-speech](https://github.com/matatonic/openedai-speech) sert les voix [Piper](https://github.com/rhasspy/piper) avec l'API d'OpenAI, sur votre machine. La voix française d'homme *fr_FR-tom-medium* s'y associe à un nom de voix (par exemple *onyx*) dans son fichier `voice_to_speaker.yaml`. Dans Mav : son adresse (`http://localhost:8000/v1`), le modèle `tts-1`, ce nom de voix.
:::

Pour la transcription sur votre machine, [Speaches](https://github.com/speaches-ai/speaches) (faster-whisper) parle la même API : son adresse et un modèle Whisper dans **Transcription model**. Sans modèle de transcription, Mav écoute avec le navigateur et parle avec le serveur.

**Hear it** enregistre et fait parler le serveur. S'il ne répond plus pendant une conversation, Mav le dit une fois et continue avec la voix du navigateur. La clé est rangée avec celles des fournisseurs, dans le fichier d'environnement du moteur (`MAV_VOICE_API_KEY`), et n'est jamais renvoyée à l'application.
