---
description: Analyse complète de relevés de température extérieure et intérieure — appariement des sondes, fonctions de transfert, régression sur les paramètres d'enveloppe
argument-hint: [nom d'un bâtiment ou d'une pièce, optionnel — omettre pour traiter tout le dossier]
---

Exécute la chaîne « thermique du bâti » décrite dans
`.ai_wrapper/prompts/thermique/1-to-do-thermique.md` (chemin relatif à la racine
du dépôt ; préfixe-le du nom du dossier de clone si la passerelle est installée
dans un autre projet). Lis ce fichier maintenant et suis-en les instructions à la lettre —
il enchaîne lui-même `1.0-inventorier-les-series.md`,
`1.1-apparier-les-sondes.md`, `1.2-consolider-et-segmenter.md`,
`1.3-relever-les-parametres.md`, `1.4-analyser-chaque-piece.md`,
`1.5-analyser-le-parc.md` et `1.6-restituer.md` du même dossier.

**Commence par `workspace_status` puis `analysis_status`.** Si aucun dossier
n'est défini, demande à l'utilisateur d'appeler `workspace_select` : c'est le
seul geste qu'on attend de lui, et tu ne peux pas choisir le chemin à sa place.
Si les bibliothèques scientifiques manquent, donne la commande exacte que rend
`analysis_status` et arrête-toi là.

Si un argument a été fourni (`$ARGUMENTS`), limite le traitement au bâtiment ou
à la pièce nommés — vérifie d'abord à l'inventaire qu'ils existent, sinon liste
ce qui a été trouvé et demande confirmation. Sans argument, traite tout le
dossier.

Quatre rappels que la chaîne détaille et qui ne se négocient pas : **aucun
paramètre d'enveloppe ne s'invente** (une valeur absente reste absente),
**l'appariement d'une sonde intérieure à une sonde extérieure vient d'une
déclaration** ou porte la mention « proposé », **un trou dans l'enregistrement
se découpe en segments**, il ne se rebouche pas — et **la période d'étude se
désigne**, jamais ne se déduit des températures elles-mêmes.

Une seule question sera posée à l'utilisateur, à l'étape 2 : sur quelle période
porte l'étude — tout le dossier, hors saison de chauffe, ou les seules
intersaisons. Pose-la avec un nombre de jours en face de chaque option, pas dans
le vide.

**La réponse est une liste fermée de fenêtres retenues**, pas une liste de
périodes retirées : après un retrait, ce qui est analysé est « tout le reste »,
y compris ce que personne n'a pensé à retirer. Si le dossier déclare le régime
lui-même (état de chaudière, calendrier d'exploitation), le script en dérive
cette liste, l'imprime, et c'est la liste imprimée qui fait foi.

Toutes les instructions de cette chaîne ne s'exécutent que via les outils de la
passerelle `aiw` (`workspace_*`, `analysis_*`, `excel_*`, `word_*`,
`command_*`) pour tout accès en dehors de ce dossier de projet — voir
`CLAUDE.md` à la racine si besoin de se rappeler la règle.
