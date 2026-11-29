---
description: Génère les classeurs de méthodologie de calcul pyabcd par aléa climatique (pipeline AMI+4 v2)
argument-hint: [nom de l'aléa, optionnel — omettre pour traiter tous les aléas de la grille]
---

Exécute le pipeline AMI+4 décrit dans
`.ai_wrapper/prompts/ami4bat/0-ORCHESTRATEUR.md` (chemin relatif à la racine
de ce projet). Lis ce fichier maintenant et suis-en les instructions à la
lettre — il enchaîne lui-même, par aléa, `2-methode.md`, `3-saisies.md`,
`4-conseils.md` et `5-classeur.md` du même dossier, après avoir exécuté
`1-corpus.md` pour l'aléa concerné.

**La méthode se dérive du corpus, elle ne se dicte pas** — voir
`0-ORCHESTRATEUR.md` pour le pourquoi. Si un argument a été fourni
(`$ARGUMENTS`), limite le traitement à l'aléa nommé — vérifie qu'il apparaît
réellement dans le dossier autorisé ; sinon liste ce que le dossier autorisé
donne à voir et demande confirmation. Sans argument, traite tous les aléas
identifiables, comme le prévoit l'orchestrateur.

Rappel : toutes les instructions de ce pipeline ne s'exécutent que via les
outils de la passerelle `aiw` (`workspace_*`, `excel_*`, `word_*`,
`browser_*`, `command_*`) pour tout accès en dehors de ce dossier de projet —
voir `CLAUDE.md` à la racine si besoin de se rappeler la règle.
