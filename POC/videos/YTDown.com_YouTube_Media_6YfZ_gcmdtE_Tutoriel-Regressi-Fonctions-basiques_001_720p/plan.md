# Plan de montage : Regressi, fonctions basiques

Validation 1 : le 2026-12-01, l'utilisateur a demandé de terminer le montage (« Vas-y finis stp »).
Il n'a pas relu ce plan avant l'aperçu.

- Source : 224,7 s, 1280×696, 10 i/s
- Durée estimée : **235,1 s** = 226,9 s d'extraits + 9 s de cartes − 0,8 s de fondus (8 raccords de 0,1 s)
- Le montage est plus long que l'original : il vise la clarté, pas la durée.

## Montage (temps de la source, en secondes)

| # | Élément | Début | Fin | Durée |
|---|---|---|---|---|
| 1 | Accroche | 215,8 | 223,9 | 8,1 |
| 2 | Introduction | 0,2 | 13,6 | 13,4 |
| 3 | Carte « ÉTAPE 1/3 · Saisir les données » | | | 3,0 |
| 4 | Saisie | 13,6 | 80,7 | 67,1 |
| 5 | Carte « ÉTAPE 2/3 · Tracer le graphique » | | | 3,0 |
| 6 | Graphique, avant la coupe | 80,8 | 115,7 | 34,9 |
| 7 | Graphique, après la coupe | 121,1 | 141,1 | 20,0 |
| 8 | Carte « ÉTAPE 3/3 · Modéliser » | | | 3,0 |
| 9 | Modélisation | 141,1 | 224,5 | 83,4 |

L'accroche reprend un extrait de la fin, qui reste aussi à sa place dans le tutoriel.

## Coupe dans les explications

**115,7 → 121,1 s : 5,4 s retirées**

- **Raison :** le prof répète comment utiliser le menu déroulant, juste après l'avoir montré.
- **Transcription :** on retire « de grandeur, il suffit juste de sélectionner ici le menu déroulant ».
  On garde « Donc vous voyez, c'est très facile de changer », puis « Vous pouvez ajouter une courbe ».
- **Correction après l'aperçu :** Whisper plaçait « de grandeur » avant la pause, mais le prof le dit
  après (vérifié en transcrivant séparément 113,5–115,75 et 115,9–117,12). La phrase reste
  compréhensible, car le prof vient de montrer comment changer les axes. Couper après « grandeur »
  ne laisserait qu'une pause de 0,13 s. **L'intonation est à valider à l'écoute, vers 2:08.**
- **Son :** les deux points sont dans des silences (115,30–116,34 et 120,92–121,31), fondu compris.
- **Image :** abscisse `t` et ordonnée `d` avant et après. Le choix de `d` (113,5–114,5) est gardé.
  Dans le passage retiré, le menu de l'abscisse s'ouvre, mais sa valeur reste la même.

## Autres raccords

| Point | Vérification |
|---|---|
| Accroche, 215,8 | Dans le silence 215,77–216,00, après « OK » ; la fenêtre est fermée |
| Accroche, 223,9 | Dans le silence 223,62–224,27 |
| Introduction, 0,2 | Dans le silence 0,00–0,40 |
| Carte 1, 13,6 | Dans le silence 13,47–13,76 ; écran fixe |
| Carte 2, 80,7 → 80,8 | Silences 80,58–80,73 et 80,77–80,97 ; seul un bruit bref est retiré (0,1 s) |
| Carte 3, 141,1 | Dans le silence 140,82–141,39 |
| Fin, 224,5 | Après la dernière phrase (silence dès 223,62) |

## Passages gardés malgré une pause

- **64,3–67,0 :** clic sur OK et retour au tableau.
- **203,4–206,0 :** navigation dans les options.
- **33,6–34,5, 137,4–138,2 et 220,9–221,7 :** aucun changement détecté, mais le gain serait trop faible
  (environ 1,4 s au total) pour ajouter trois raccords.
- **« s'alignent, enfin […] s'affichent » (vers 92 s) :** aucune pause assez longue pour couper
  proprement.

## Textes à l'écran

| Texte | Source (s) | Position |
|---|---|---|
| Objectif : modéliser vos données | 216,3–222,8 (accroche) | bas droite |
| Fichier › Nouveau › Clavier | 20,6–25,6 | bas centre |
| Variable : change · Paramètre : fixe | 40,0–45,0 | bas centre |
| Auto : affiche tous les points | 88,9–93,4 | bas droite |
| Coord. : choisir les axes | 100,5–105,0 | bas droite |
| Bouton Ajuster : à ne pas oublier | 172,4–177,0 | bas droite |
| Options › Affichage | 202,2–207,2 | bas droite |

## Son et rendu

1. `work/cards.json` : créer les trois cartes sans son.
2. `video_add_audio` sur chaque carte : `whoosh-soft.wav` (CC0), `volume=0.14`, `mix=false`,
   `duration_policy=pad_audio`. Le gain place l'effet 15 dB sous la voix (-24 LUFS) avant la
   normalisation : `10^((-24 - 15 + 22) / 20) ≈ 0,14`.
3. `edit.json` : coupes, textes, puis assemblage avec un fondu de 0,1 s vers `work/joined.mp4`.
4. `video_normalize_audio` : `target_lufs=-14`, `true_peak_dbtp=-1`, vers `preview.mp4`.

## Contrôles de `preview.mp4`

- Durée : 235,1 s, comme prévu ; 1280×696, 30 i/s ; SHA-256 de l'original inchangé.
- Son : décalage de 0,2 ms maximum, mesuré au début et à la fin de chacune des 6 parties.
- Image : 0 ms d'écart sur les 24 grands changements comparés, dans 4 parties. L'accroche et
  l'introduction n'en ont pas : leur image n'a pas pu être mesurée ainsi.
- Les 3 cartes et les 7 textes ont été vérifiés sur des images de l'aperçu.
- Niveau : -14,1 LUFS ; pic à **-0,5 dBFS**, au-dessus de la cible de -1 (non bloquant).
- Non vérifié : l'écoute complète, le rythme et l'intonation au niveau de la coupe.

## À vérifier à l'oreille

- La transcription est automatique : les mots exacts et les points de coupe sont à confirmer.
- Le prof dit « 0,98 » ; l'écran affiche `0,98978`.
