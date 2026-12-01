# Montage de tutoriels vidéo

Transformer un MP4 brut (enregistrement d'écran commenté) en tutoriel plus clair et plus vivant.
Une vidéo à la fois, en local. **Claude décide, Kinocut exécute, l'utilisateur valide.**
Pas de code d'application : ne pas ajouter de script sans accord.

## Fichiers

`<nom>` est le nom du MP4 sans son extension.

```text
videos/<nom>/
  source.mp4             # original, jamais modifié
  source.sha256          # empreinte de l'original
  transcript.json        # transcription horodatée
  plan.md                # choix à valider, leurs raisons et réglages du son
  edit.json              # workflow Kinocut : coupes, textes, assemblage
  work/                  # fichiers temporaires (audio, images, cartes, sons CC0, tests)
  preview.mp4
  final.mp4
```

Un workflow Kinocut ne peut utiliser que les fichiers du dossier d'`edit.json`, sous-dossiers
compris : tout regrouper dans `videos/<nom>/`.

`plan.md` dit quoi faire et pourquoi ; `edit.json` dit comment. Vérifier qu'ils correspondent avant
chaque rendu. Si le plan change après sa validation, le soumettre à nouveau.

## Outils

- **Skill `editing-videos`** : le charger au début, avec `recipes/narrated-screen-tutorial.md`
  pour un tutoriel d'écran. Suivre ses règles de montage, pas son pipeline
  Playwright/ElevenLabs/HyperFrames. En cas de conflit, ce fichier est prioritaire.
- **MCP `kinocut`** : seul moteur de rendu. Lancer `video_doctor` au début. Lire le schéma de chaque
  opération avec `describe_operation` avant son premier usage. Utiliser des chemins absolus.
- **`ffmpeg` / `ffprobe`** : seulement pour préparer l'audio destiné à Whisper et pour les contrôles.
  Jamais pour le montage.
- **`whisper-cli`** : transcription locale, langue `fr`, modèle
  `~/.cache/whisper.cpp/ggml-large-v3-turbo-q5_0.bin`.
- Kinocut doit utiliser un FFmpeg avec `drawtext` (installation : voir `README.md`).
  `video_doctor` ne permet pas de le vérifier : contrôler le `PATH` de son processus si le texte échoue.

### Pièges de Kinocut 2.2.0 (vérifiés par des tests ou dans son code)

- **Assemblage : toujours `merge` avec `"transition": "fade", "transition_duration": 0.1`.** Sans
  transition, Kinocut colle l'AAC sans le décoder et le son se décale à chaque raccord (84 ms mesurés
  après 2 raccords, contre 0,1 ms après 5 raccords avec le fondu).
- Chaque fondu superpose 0,1 s des deux clips : garder 0,1 s sans parole ni action utile de chaque
  côté, et retirer 0,1 s par raccord de la durée estimée.
- **Textes : utiliser `’`, jamais `'`.** L'apostrophe droite affiche des paramètres FFmpeg à l'écran,
  alors que Kinocut annonce un rendu réussi. Toujours regarder les images obtenues.
- **Cartes** : fond `composite_layers` (`solid`), puis `add_text`, puis `video_add_audio` avec
  `mix=false` et `duration_policy=pad_audio`, **avant** l'assemblage.
- Ne pas utiliser `video_edit` avec une piste audio : le premier son remplace la voix.
- Le workflow ne gère ni l'ajout de sons ni la normalisation : utiliser `video_add_audio` et
  `video_normalize_audio`, et noter leurs réglages dans `plan.md`.
- Si les formats des clips diffèrent (les cartes sont en 48 kHz mono), la vidéo passe à 30 i/s.
  C'est accepté.

S'il manque une fonction ou si un outil échoue, **s'arrêter et demander**. Ne pas changer de moteur
de rendu ni installer de dépendance sans accord.

## Règle de coupe

> La transcription aide à choisir quoi couper, le son évite de couper un mot et l'image évite de
> couper une action. **On vérifie les trois avant chaque coupe. En cas de doute, on garde.**

- Regarder les images avant, pendant et après chaque coupe envisagée (`video_extract_frame`). En
  ajouter si une action rapide a pu passer entre deux images.
- Un silence n'est pas forcément un temps mort : le prof peut cliquer ou saisir une valeur. Un petit
  changement à l'écran peut être essentiel.
- Les horodatages de Whisper sont approximatifs et il peut omettre les « euh » : placer les coupes
  d'après le son. Vérifier les termes techniques à l'écran et signaler les passages incertains.
- Avant de valider une coupe, transcrire séparément l'audio juste avant et juste après : Whisper peut
  placer un mot du mauvais côté d'une pause. Après l'aperçu, le transcrire et comparer les raccords.
- Ne pas utiliser `video_ai_remove_silence`, qui coupe sans vérifier l'image.

## Montage

- Garder la voix d'origine et l'ordre des explications. Seule l'accroche peut reprendre un extrait
  de la fin. Ne jamais changer le sens.
- **Accroche d'environ 10 s** : le résultat final, avec une phrase du prof si elle se comprend
  seule ; sinon, un texte court sans voix.
- **Cartes de chapitre de 3 s** : écran-titre (« Étape 2/3 »), avec un léger son CC0 de la
  bibliothèque du skill. Copier les sons dans `videos/<nom>/work/`.
- **Descriptions à l'écran** : 6 mots maximum, seulement aux étapes importantes, sans cacher
  l'interface ni répéter toute la phrase du prof. Les afficher assez longtemps pour être lues.
- **Son** : viser -14 LUFS et -1 dBTP maximum. Mesurer le résultat et l'indiquer, sans en faire un
  critère de réussite.
- **Image** : garder la définition d'origine. 30 i/s accepté après l'assemblage. Laisser les filigranes existants et ne
  pas en ajouter.
- Pas de zoom, de voix IA, de musique sous la voix ni d'effet décoratif.

## Étapes

1. **Préparer** : vérifier les outils et inspecter la vidéo (`video_info`). Pour une nouvelle vidéo,
   enregistrer son SHA-256 dans `source.sha256` ; sinon, vérifier qu'il n'a pas changé.
2. **Analyser** : transcription, silences (`video_audio_waveform`), vue d'ensemble
   (`video_storyboard`), puis images autour des coupes envisagées. `video_detect_scenes` peut rater
   un clic ou une saisie : ne pas s'en servir pour écarter une action.
3. **Écrire `plan.md`** : accroche, cartes, textes et coupes. Pour chaque coupe : début, fin, raison,
   preuves (transcription, son, image) et durée gagnée. Indiquer aussi la durée finale estimée.
4. **✅ Validation 1** : attendre l'accord de l'utilisateur sur `plan.md`.
5. **Faire l'aperçu** : écrire `edit.json`, le valider sans rendu si le format le permet, puis créer
   `preview.mp4` et le contrôler.
6. **✅ Validation 2** : l'utilisateur regarde l'aperçu en entier. Corriger si besoin, puis attendre
   son accord pour l'export.
7. **Exporter** : créer `final.mp4`, refaire les contrôles et vérifier le SHA-256 de l'original.

Aucun rendu avant la validation 1, sauf un court test technique dans `videos/<nom>/work/` approuvé par
l'utilisateur. Ne jamais écraser un fichier sans l'avoir vérifié.

## Critères de réussite

- Aucun mot n'est coupé, aucune action utile ne manque et le son reste synchronisé.
- Les textes sont lisibles et ne cachent rien d'utile.
- L'original est intact (même SHA-256).
- Après avoir regardé la vidéo en entier, l'utilisateur la trouve plus claire et moins ennuyeuse.

Une commande réussie ne prouve pas que le montage est bon. Indiquer ce qui a été vérifié, comment,
et ce qui reste à vérifier. Seul l'utilisateur peut juger le rythme.

## Confidentialité et droits

- La transcription se fait en local, mais Claude lit le texte et les images, traités hors de la machine.
  N'envoyer les médias à aucun autre service.
- Ne jamais publier une vidéo. Pouvoir la télécharger ne donne pas le droit de la republier.
