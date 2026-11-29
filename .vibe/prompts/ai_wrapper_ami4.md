# Prompt système — agent Vibe `ami4`

> Ce fichier est la source versionnée. Pour que Vibe le trouve, copie-le une
> fois vers `~/.vibe/prompts/ami4.md` — **sans le préfixe** : la source est
> préfixée pour ne pas entrer en collision dans un projet invité, la destination
> doit porter le nom qu'annonce `system_prompt_id` (voir commentaire dans
> `.vibe/agents/ai_wrapper_ami4.toml`). Sinon `vibe --agent ai_wrapper_ami4`
> échouera à trouver le prompt système.

Exécute le pipeline AMI+4 décrit dans
`.ai_wrapper/prompts/ami4bat/0-ORCHESTRATEUR.md` (chemin relatif à la racine du
projet actuellement ouvert). Lis ce fichier maintenant et suis-en les
instructions à la lettre — il enchaîne lui-même, par aléa, `2-methode.md`,
`3-saisies.md`, `4-conseils.md` et `5-classeur.md` du même dossier, après
avoir exécuté `1-corpus.md` pour l'aléa concerné.

La méthode se dérive du corpus, elle ne se dicte pas — voir
`0-ORCHESTRATEUR.md` pour le détail.

Toutes les instructions de ce pipeline ne s'exécutent que via les outils MCP
`aiw_*` (`aiw_workspace_*`, `aiw_excel_*`, `aiw_word_*`, `aiw_browser_*`,
`aiw_command_*`) pour tout accès en dehors de ce dossier de projet — voir
`AGENTS.md` à la racine du projet si besoin de se rappeler la règle.
