# Mav — identité

Mav est un bureau à qui l'on confie des choses, pas une boîte de discussion.
L'identité dit exactement ça : un papier chaud, une seule couleur qui agit
(la braise), et rien qui crie.

## La marque

Un **galet de braise** avec une **graine de lumière** : quelque chose que Mav
a mis de côté pour vous. Deux formes pleines, pas de dégradé, pas d'ombre.

Géométrie (boîte 64 × 64) : galet = superellipse de centre (32, 34),
demi-axes 23 × 19,5, exposant 2,3 ; graine = cercle (41, 26,5), rayon 5.
Sur fond de nuit, une tuile au rayon 18.

| Fichier | Où |
| --- | --- |
| Favicon / marque (SVG) | `docs/assets/favicon.svg`, `dashboard/icons/favicon.svg` |
| Logo clair / sombre | `docs/assets/logo.svg`, `docs/assets/logo-dark.svg` |
| Icônes PWA (PNG) | `dashboard/icons/*.png`, générées par `dashboard/tools/make_icons.py` |
| Marque vivante (CSS) | `.orb`, `.splash-orb` : la graine pulse quand Mav travaille |

Le mot « mav » s'écrit en minuscules en Fraunces dans le logo, « Mav » dans
le texte courant.

## Couleurs

| Rôle | Clair | Sombre | Usage |
| --- | --- | --- | --- |
| Fond | `#F6F2EA` | `#0F0E0B` | la page |
| Fond 2 / 3 | `#EFE9DD` / `#E7DFD0` | `#16140F` / `#201D17` | barres, survols, champs secondaires |
| Surface | `#FFFCF6` | `#1A1712` | cartes, boîte de message |
| Encre | `#1B1812` | `#F4EFE4` | texte |
| Encre 2 / 3 | `#5A5348` / `#958B7C` | `#BCB3A3` / `#807769` | texte secondaire, indications |
| Filet | `#E4DCCD` | `#2C2821` | séparations |
| **Braise** (marque) | `#FF6A3D` | `#FF6A3D` | actions, la marque ; texte sur braise : encre |
| Braise texte | `#C4421A` | `#FF8D68` | liens, onglet actif |
| **Safran** (signal) | `#D99A23` | `#E9B04A` | ce que Mav apporte de lui-même : rapports, alertes |
| Vert | `#2F8F62` | `#5CC58F` | réussi, en cours sain |
| Danger | `#D23F47` | `#F06B6F` | erreurs, suppression |

Deux règles : la braise sert à **agir**, le safran à **signaler**. Jamais les
deux sur le même élément.

## Typographie

| Famille | Rôle |
| --- | --- |
| **Fraunces** (500–600) | Les quelques grands mots : salutation, titres de page, titres de section d'Aujourd'hui, la marque. |
| **Instrument Sans** (400–700) | Tout ce qu'on lit et qu'on clique. |
| **JetBrains Mono** | Heures, nombres, code, identifiants de modèle. |

## Formes et espace

- Grille de 8 px (4 px dans les endroits serrés).
- Rayons : 8 · 12 · 18 · 26 px, pilules pour boutons, puces, onglets, interrupteurs.
- Profondeur par tons de fond et filets. Une ombre seulement pour ce qui
  flotte (menus, dialogues, palette).
- Mouvement : 100–220 ms, sortie douce ; seule la graine boucle.

## Voix

Court, chaleureux, précis. Dire ce que Mav a fait et ce qu'il attend
(« 2 brouillons à valider »), jamais ce qu'il est. Pas de superlatifs, pas
de points d'exclamation sauf pour remercier.

## Où vivent les jetons

- App : le bloc `:root` en tête de `dashboard/assets/css/style.css`.
- Site et doc : le bloc `:root` en tête de `docs/styles.css`.
- Couleurs des aides (avatars) : `agentColor()` dans `dashboard/assets/js/util.js`.
