---
mode: agent
description: Génère les classeurs de méthodologie de calcul pyabcd par aléa climatique (pipeline AMI+4 v2)
---

Exécute le pipeline AMI+4 décrit dans
`.ai_wrapper/prompts/ami4bat/0-ORCHESTRATEUR.md` (chemin relatif à la racine de ce
projet). Lis ce fichier maintenant et suis-en les instructions à la lettre —
il enchaîne lui-même, par aléa, `2-methode.md`, `3-saisies.md`,
`4-conseils.md` et `5-classeur.md` du même dossier, après avoir exécuté
`1-corpus.md` pour l'aléa concerné.

La méthode se dérive du corpus, elle ne se dicte pas — voir
`0-ORCHESTRATEUR.md` pour le détail.

Toutes les instructions de ce pipeline ne s'exécutent que via les outils MCP
`aiw` (`aiw_workspace_*`, `aiw_excel_*`, `aiw_word_*`, `aiw_browser_*`,
`aiw_command_*`) pour tout accès en dehors de ce dossier de projet — voir
`.github/copilot-instructions.md` à la racine si besoin de se rappeler la
règle.

> Ce fichier utilise la fonctionnalité "prompt files" de VS Code Copilot
> Chat (réglage `chat.promptFiles`). Si `/ai_wrapper_ami4` n'apparaît pas dans le chat,
> vérifie que ce réglage est activé — la syntaxe exacte du frontmatter a pu
> évoluer depuis l'écriture de ce fichier (2026-08-13), revérifie la
> documentation VS Code courante si besoin.
