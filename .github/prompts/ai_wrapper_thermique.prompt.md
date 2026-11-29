---
mode: agent
description: Analyse complète de relevés de température extérieure et intérieure — appariement des sondes, fonctions de transfert, régression sur les paramètres d'enveloppe
---

Exécute la chaîne « thermique du bâti » décrite dans
`.ai_wrapper/prompts/thermique/1-to-do-thermique.md` (chemin relatif à la racine
du dépôt ; préfixe-le du nom du dossier de clone si la passerelle est installée
dans un autre projet). Lis ce fichier maintenant et suis-en les instructions à
la lettre —
il enchaîne lui-même `1.0-inventorier-les-series.md`,
`1.1-apparier-les-sondes.md`, `1.2-consolider-et-segmenter.md`,
`1.3-relever-les-parametres.md`, `1.4-analyser-chaque-piece.md`,
`1.5-analyser-le-parc.md` et `1.6-restituer.md` du même dossier, pour toutes
les pièces trouvées dans le dossier autorisé.

Commence par `aiw_workspace_status` puis `aiw_analysis_status`. Si aucun
dossier n'est défini, demande à l'utilisateur d'appeler `aiw_workspace_select` :
c'est le seul geste attendu de lui, et tu ne peux pas choisir le chemin à sa
place.

Quatre rappels que la chaîne détaille et qui ne se négocient pas : **aucun
paramètre d'enveloppe ne s'invente**, **l'appariement des sondes vient d'une
déclaration** ou porte la mention « proposé », **un trou dans l'enregistrement
se découpe en segments**, il ne se rebouche pas — et **la période d'étude se
désigne**, jamais ne se déduit des températures elles-mêmes.

Une seule question sera posée à l'utilisateur, à l'étape 2 : sur quelle période
porte l'étude — tout le dossier, hors saison de chauffe, ou les seules
intersaisons. Pose-la avec un nombre de jours en face de chaque option. La
réponse est une **liste fermée de fenêtres retenues**, pas une liste de périodes
retirées : après un retrait, ce qui est analysé est « tout le reste », y compris
ce que personne n'a pensé à retirer.

Toutes les instructions de cette chaîne ne s'exécutent que via les outils MCP
`aiw` (`aiw_workspace_*`, `aiw_analysis_*`, `aiw_excel_*`, `aiw_word_*`,
`aiw_command_*`) pour tout accès en dehors de ce dossier de projet — voir
`.github/copilot-instructions.md` à la racine si besoin de se rappeler la
règle.

> Ce fichier utilise la fonctionnalité "prompt files" de VS Code Copilot
> Chat (réglage `chat.promptFiles`). Si `/ai_wrapper_thermique` n'apparaît pas dans le
> chat, vérifie que ce réglage est activé — la syntaxe exacte du frontmatter a
> pu évoluer depuis l'écriture de ce fichier (2026-08-25), revérifie la
> documentation VS Code courante si besoin.
