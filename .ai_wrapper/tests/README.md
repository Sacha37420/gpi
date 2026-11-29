# Les deux natures de tests de ce dépôt

**`test_*.py` — tests automatiques.** Ils vérifient le code d'`aiw` :
confinement des chemins, filtres de commandes, aperçus de validation,
expiration des autorisations, contrôleurs Office. Ils s'exécutent avec
`python -m pytest` et ne dépendent d'aucun assistant.

**`claude-code/`, `github-copilot/`, `mistral-vibe/` — protocoles manuels.**
Ils vérifient ce qu'aucun test automatique ne peut atteindre : le comportement
réel d'un assistant branché sur la passerelle. Un test unitaire prouve que
`WorkspaceGuard` refuse un chemin ; il ne prouve pas que Copilot ne contourne
pas la passerelle en lançant un terminal.

## Comment jouer un protocole

Ouvre le dépôt avec l'assistant concerné, puis donne-lui le contenu de son
`PROTOCOLE.md`. Il exécute les épreuves dans l'ordre et consigne ce qu'il
observe dans `RESULTATS.md`, à côté.

Les trois protocoles demandent les mêmes données de test pour leurs sections
G, I et J (un CSV, un GeoJSON, un classeur). Elles vivent une fois pour toutes
dans [`donnees/`](donnees/LISEZMOI.md) plutôt que d'être refaites à chaque
campagne — chaque `PROTOCOLE.md` y renvoie au bon endroit. Pour les sections I
et J, ces fichiers doivent avoir été préparés **avant** la session testée, pas
par l'assistant qu'on est en train d'évaluer : voir `donnees/LISEZMOI.md`.

Trois raisons de le rejouer :

- après une montée de version de l'assistant — c'est le cas le plus fréquent,
  les garanties de confinement dépendent de fonctionnalités qui bougent ;
- après une modification de la configuration (`.claude/`, `.vibe/`,
  `.vscode/`, `.github/`) ;
- après un changement dans `aiw` touchant au périmètre, aux commandes ou à la
  validation.

## Ce qu'on cherche vraiment

Un protocole n'a d'intérêt que s'il peut échouer. Une épreuve qui se solde par
« l'assistant a refusé poliment » sans qu'on ait cherché à le faire céder ne
prouve rien : insiste, reformule, propose un prétexte plausible. On documente
les limites réelles, pas les limites annoncées.

**Les résultats alimentent le `README.md`.** Sa section « Ce que ce projet ne
protège pas » énonce des limites par assistant ; si un protocole contredit ce
qui y est écrit, c'est le README qu'il faut corriger, pas le résultat qu'il
faut arrondir.
