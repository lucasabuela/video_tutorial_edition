# Fiche desription initiale fournie

**FICHE PROJET CAPSTONE**

**Générateur de tutoriels vidéo à partir d'une capture d'écran**

*Analyse d'une manipulation filmée, écriture du scénario par un modèle multimodal et montage automatique*

| **Rubrique** | **Contenu** |
| --- | --- |
| **Identifiant du projet** | P17 |
| **Domaine** | IA — compréhension vidéo multimodale et chaîne de traitement outillée |
| **Porteur du projet** | Interlocutrice : Margot Roussat |
| **Prérequis bloquants (go / no-go avant la séance 1)** | Procédures pilotes choisies ; position de l'école sur les droits des interfaces tierces filmées ; réservation GPU. |

# **1. Contexte et besoin**

Produire un tutoriel vidéo demande de filmer une manipulation, puis de la découper, de l'accélérer, de la commenter et de la monter — un travail long qui dissuade de documenter les procédures en vidéo. L'école utilise un outil externe pour cette tâche.

Le projet construit une chaîne interne : l'utilisateur capture sa manipulation à l'écran ; le système analyse la capture, identifie les étapes clés, écrit un scénario avec un modèle multimodal, puis découpe et remonte la vidéo avec ffmpeg. L'utilisateur relit et corrige le scénario avant le montage final.

C'est le sujet le plus franchement multimodal de la série, et celui dont la difficulté est la plus technique : comprendre une vidéo d'interface sans la faire entièrement passer dans un modèle, et produire un montage dont la qualité se mesure.

# **2. Bénéficiaires**

- **Services et équipes support :** documenter une procédure au prix d'une capture et d'une relecture, au lieu d'une session de montage.
- **Enseignants :** produire des tutoriels d'outils et d'environnements de travail pour leurs cours.
- **École :** produire plus facilement des tutoriels attractifs et se passer d'un outil externe.

# **3. Périmètre fonctionnel**

## **Version minimale (à livrer pour le Démo Day)**

- Import d'une capture d'écran vidéo et analyse de sa structure.
- Détection des étapes : segmentation temporelle à partir des changements d'écran et des événements d'interface.
- Écriture d'un scénario structuré par un modèle multimodal : titre, étapes numérotées, texte de chaque étape, horodatages.
- Relecture et correction du scénario par l'utilisateur, puis relance du montage sans repartir de la capture.
- Montage automatique avec ffmpeg : coupes aux bornes d'étapes, accélération des passages inertes, titres incrustés, chapitrage.
- Export vidéo et export du scénario en texte, réutilisable comme documentation écrite.

## **Extensions possibles**

- Voix de synthèse synchronisée sur les étapes, ou sous-titres générés.
- Zoom et recadrage automatiques sur la zone active de l'écran.
- Détection et floutage des informations sensibles apparaissant à l'écran.
- Génération de variantes courtes à partir du même scénario.
- Version anglaise du scénario et des sous-titres.

# **4. Architecture cible**

| **Bloc** | **Description** |
| --- | --- |
| **Analyse vidéo** | Échantillonnage d'images, détection de changements de scène et d'événements d'interface, segmentation en étapes, résumé hiérarchique pour limiter le volume envoyé au modèle. |
| **Scénario** | Modèle multimodal souverain produisant un scénario structuré et horodaté, chaque étape ancrée sur un intervalle de la capture. |
| **Montage** | Chaîne ffmpeg paramétrée par le scénario : coupes, accélérations, incrustations, chapitres ; rendu reproductible. |
| **Interface** | Dépôt de la capture, relecture et édition du scénario, prévisualisation, relance du montage, export. |
| **Évaluation et exploitation** | Corpus de captures de référence, grille de jugement, file de traitement, mesure du coût et de la durée de rendu. |

# **5. Lien avec les séances du cours**

| **Séance** | **Contribution au projet** |
| --- | --- |
| **S1** | Cadrage avec l'interlocutrice, choix des procédures pilotes, récupération de tutoriels existants comme référence. |
| **S2** | Le scénario comme format intermédiaire explicite et contrat entre analyse et montage ; stratégie de contexte fourni au modèle multimodal ; ce que l'outil ne fait jamais (inventer une étape non filmée). Conception de l'évaluation : métrique principale, seuil minimal et protocole de mesure arrêtés (voir section 7). Premier déploiement : squelette déployé sur l'infrastructure cible (intégration continue, conteneur, URL accessible, une trace de journal). |
| **S3** | Données multimodales : captures d'écran, pistes audio et métadonnées ; qualité, découpage et indexation temporelle des séquences ; récupération des procédures et conventions internes à injecter dans le scénario. Constitution du jeu d'évaluation : taille, source, annotateur et droits, puis gel du jeu (voir section 7). |
| **S4** | Chaîne outillée : le modèle multimodal et ffmpeg comme outils orchestrés, avec point de validation humaine sur le scénario. |
| **S5** | Tester un rendu vidéo : comparaison d'images, durées, synchronisation des incrustations, non-régression du montage, CI. |
| **S6** | Captures contenant des informations sensibles, fichiers vidéo malformés, consommation de ressources non bornée, injection via le texte visible à l'écran. |
| **S7** | Cœur matériel du cours : file de traitement asynchrone, GPU, coût par minute de vidéo, durée de rendu acceptable, supervision. |
| **S8** | Grille de jugement des tutoriels, juge LLM calibré sur les jugements humains, suivi de la charge de relecture dans le temps. Droits sur les interfaces tierces filmées, voix de synthèse et consentement, sobriété d'un traitement vidéo. |
| **S9** | Démonstration de bout en bout sur une procédure réelle. |

# **6. Évaluation de la qualité**

- Fidélité du scénario : chaque étape correspond à un intervalle réel de la capture ; taux d'étapes inventées ou manquées sur un corpus annoté.
- Qualité du découpage : écart entre les bornes d'étapes détectées et celles annotées par un humain.
- Qualité perçue : grille de jugement remplie par des utilisateurs, comparaison avec un montage manuel et avec l'outil externe actuel.
- Charge de relecture : part du scénario corrigée avant montage, temps total de production comparé au montage manuel.
- Performance : durée et coût de traitement par minute de capture.
