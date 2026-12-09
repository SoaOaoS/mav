# Le site et la documentation — décisions de design

Ce document explique pourquoi getmav.dev et sa documentation ont cette forme.
L'identité elle-même (couleurs, marque, typographies, le Mav vivant) est dans
[BRAND.md](BRAND.md).

## L'idée : la petite présence qui veille

Mav n'est pas une boîte de discussion : on lui confie une chose, et il continue
quand on n'est plus là. Le site raconte cette différence avec un seul motif,
**la ligne de veille** : un filet horizontal sur lequel Mav est posé et le long
duquel le temps passe. On la retrouve trois fois :

- dans l'ouverture, c'est l'axe d'un prix surveillé du lundi au jeudi ;
- dans « Une journée ordinaire », ce sont les heures, de 6 h 52 à 23 h, et Mav
  y voyage d'heure en heure ;
- à la fin, c'est l'horizon de la nuit, où Mav dort.

Le site est reconnaissable sans son logo : un galet de braise posé sur un
filet, une lumière chaude qui change avec l'heure, des cartes qui sont celles
de l'application.

## L'ouverture : trois pistes, une retenue

| Piste | Composition | Pourquoi pas, ou pourquoi |
| --- | --- | --- |
| A. La fenêtre | Une grande capture de l'application, Mav qui dépasse de son bord | Fidèle, mais c'est une image : elle ne montre pas que Mav *continue* |
| B. Le fil du temps | Toute l'ouverture est une frise horizontale, le texte au-dessus | Fort, mais la phrase d'accroche passe au second plan et le mobile en souffre |
| **C. La veille** (retenue) | Le texte à gauche ; à droite, une phrase devient une surveillance, le temps passe sur la ligne, l'alerte arrive | Elle raconte la proactivité en neuf secondes, reste lisible sans animation (la dernière image est le HTML), et se replie bien sur un téléphone |

La séquence : la phrase s'écrit (Mav écoute), la forme « Surveiller » s'allume
(Mav réfléchit), la barre devient une étiquette de surveillance (Mav veille), le
prix descend le long de la ligne et passe sous le seuil (Mav prévient, en safran),
puis Mav revient au repos. Le bouton **Passer** l'arrête et montre la fin,
**Rejouer** la relance. Les prix sont marqués fictifs.

## Les sections

| Section | Ce qu'elle montre | Ce qui est vrai, ce qui est illustratif |
| --- | --- | --- |
| Les cinq formes | Un onglet par forme ; la scène se transforme (réponse, tâche, routine, surveillance, fait retenu) | Scénarios préparés, dits comme tels. Le fait retenu se modifie et s'oublie pour de vrai, dans la page |
| Une journée | Sept heures cliquables, la lumière du matin au soir, l'état de Mav à chaque heure | Données fictives ; les comportements (briefing, brouillon jamais envoyé seul, récap de 19 h, heures calmes 23 h–7 h) sont ceux du produit |
| Les écrans | Sept captures de la vraie application, en clair et en sombre, avec deux ou trois annotations | Captures de la démo (`docs/demo`), régénérables ; l'interface est en anglais, comme le produit |
| Il sait quand se taire | Quiet, Normal, Chatty et les heures calmes trient des alertes d'exemple | Les seuils sont ceux de `bot/ocpriority.py` (`PUSH_FLOOR`) |
| Chez vous | Les quatre services, ce qui sort de la machine selon le modèle et les outils activés | Tiré de `docs/content/fonctionnement.md` : y compris la vérification des versions sur GitHub et le service Web Push du navigateur |
| Installer | Docker et l'installeur, prérequis, commande à copier, étapes suivantes | Commandes de `docs/content/installer.md` ; le script en root est signalé, avec ses sources et `--dry-run` |
| Libre, et lisible | Les liens du projet, l'arborescence réelle du dépôt | Aucune statistique, rien ne dépend de l'API GitHub |

## Typographie et couleur

- **Fraunces** pour les titres de section, le titre de page de la doc, le logo.
  Pas de mot isolé en italique orange : un titre est une phrase.
- **Instrument Sans** pour tout ce qu'on lit et clique ; dans la doc, les
  intertitres aussi (la lecture reste calme).
- **JetBrains Mono** pour les heures, les prix, les commandes, les chemins.
- Échelle fluide (`clamp()`) : ouverture de 44 à 104 px, titres de section de
  34 à 60 px, texte de 17 à 20 px, doc à 16,5 px, code à 13,5 px.
- La braise agit (boutons, onglet choisi, lien), le safran signale (l'alerte,
  la voie « tout de suite »), le vert dit « fait ». Les gris de la palette les
  plus clairs (`#958B7C` sur papier : 3:1) ne servent qu'au texte décoratif ;
  le texte secondaire utilise `--text-3` (`#6D6457`, 4,8:1). La braise en texte
  sur fond teinté passe à `--accent-text-strong`.
- Le soir et la fin de page sont couleur de nuit dans les deux thèmes : la
  journée se termine.

## Le mouvement

| Niveau | Durée | Exemples |
| --- | --- | --- |
| Micro | 100–220 ms | boutons, onglets, copie (la coche), menus |
| Fonction | 220–500 ms | changement d'écran, de forme, d'heure ; les alertes qui changent de voie (FLIP) |
| Récit | quelques secondes | l'ouverture, le tour des formes, la journée qui défile |

Règles : rien n'empêche de lire (le texte est là dès le départ), toute séquence
automatique se met en pause (bouton **Pause**, ou dès qu'on choisit soi-même),
ce qui sort de l'écran s'arrête, et « réduire les animations » montre les états
finaux sans aucun mouvement. Pas de fondu sur chaque titre, pas de parallaxe,
pas de curseur personnalisé. Le champ WebGL de l'ancienne version a été retiré :
la scène de veille raconte plus, et sans GPU.

## La documentation

- Trois colonnes stables : le sommaire (groupes repliables, mémorisés ; le
  groupe de la page lue reste ouvert), la page (environ 72 caractères par
  ligne), « Sur cette page » qui suit la lecture. Sous 1 240 px, ce dernier se
  replie au-dessus de la page ; sous 900 px, le sommaire devient un tiroir qui
  garde le focus.
- L'accueil est un point de départ : une grande recherche et cinq parcours
  (découvrir, installer, utiliser, dépanner, contribuer), chacun avec un petit
  Mav dans l'état qui lui ressemble.
- La recherche (⌘K, Ctrl K, `/`) reste locale (`search.json`) : accents
  ignorés, une faute tolérée (deux pour un mot long), extraits surlignés,
  chapitre de chaque résultat, suggestions de départ, combobox accessible
  (`aria-activedescendant`), le focus revient où il était.
- Code : le nom du fichier et le langage, la copie (sans le `$`, dessiné), les
  lignes à montrer (```` ```bash {2,4-5} ````). Encadrés : une icône et un mot
  par type, l'attention et le danger ont un filet. Étapes reliées par un fil.
  Routes d'API : méthode, chemin, qui peut l'appeler.
- Plus de numéros de chapitre ni de section : un fil d'Ariane suffit. Les
  anciennes ancres et `docs.html#…` mènent toujours au bon endroit.

## Performance et accessibilité

Budget (compressé) et mesures, Chromium, réseau ~9 Mbit/s et processeur
ralenti 4 fois :

| | Budget | Mesuré |
| --- | --- | --- |
| HTML + CSS + JS de l'accueil | ≤ 60 Ko | 43 Ko |
| Polices (WOFF2 locales) | ≤ 170 Ko | 158 Ko (l'italique n'est plus chargée) |
| Une capture d'écran | ≤ 90 Ko | 44 à 81 Ko, en WebP, chargées à la demande |
| LCP | ≤ 2,5 s | 0,6 à 0,7 s (accueil), 0,45 à 0,5 s (doc) |
| CLS | ≤ 0,1 | 0 à 0,001 |

Ces chiffres viennent d'un serveur local sans compression ; en ligne, GitHub
Pages compresse. L'INP n'a pas été mesuré.

Vérifié par `tests/test_e2e_site.py` et à la main : un seul H1 par page, des
titres sans saut, toutes les images avec une alternative, chaque bouton et lien
nommé, des onglets au clavier (flèches, Début, Fin), les menus qui se ferment à
Échap et rendent le focus, aucun défilement horizontal de 320 à 1 920 px.

## Décisions prises sans consigne explicite

- Le thème suit le système, avec un choix manuel commun au site et à la doc
  (`mav-theme`, l'ancien `mav-docs-theme` est encore lu).
- Les captures viennent de la démo et non d'une installation réelle : elle
  montre des données d'exemple sans rien exposer. Le panneau des notifications
  et l'écran d'usage, vides ou absents en démo, ne sont pas montrés.
- Le choix d'onglet « Docker / Installeur » est partagé entre l'accueil et la
  doc.
- Les apostrophes du site sont typographiques (’) ; celles de la doc restent
  celles des sources Markdown.

## Ce qui reste

- Firefox et WebKit ne sont pas testés (seul Chromium est disponible ici).
- Pas d'audit Lighthouse ni de mesure de l'INP.
- Les captures sont à refaire quand l'interface change :
  `scripts/build-demo.sh`, puis `python3 scripts/site-captures.py`, puis
  vérifier les annotations de chaque écran (`SCREENS` dans `docs/site.js`).
