<!-- BEGIN ai_wrapper : genere par .ai_wrapper/scripts/integrate.py -- ne pas editer a l'interieur -->
## Ce qui est coupé

- **`Bash` et `PowerShell`** sont refusés par `.claude/settings.json` **et** par
  un hook. Aucune formulation, aucun découpage, aucun outil de remplacement ne
  lève ce refus. Si une tâche semble exiger le terminal, dis à l'utilisateur ce
  qu'il faudrait, et attends.
- **`WebFetch` et `WebSearch`** sont refusés de même. Le web a deux portes,
  toutes deux validées : le navigateur (`browser_*`) et `web_fetch`.

## Quatre périmètres

1. **Le projet** : tes outils fichiers (`Read`, `Write`, `Edit`, `Glob`, `Grep`)
   y sont confinés par un hook.
2. **Le dossier autorisé** : tout ce qui est hors du projet passe par la
   passerelle (`workspace_read_text`, `workspace_write_text`, `excel_read`...).
   **Appelle `workspace_status` au début de chaque session.** Sans dossier
   défini, rien ne fonctionne : demande à l'utilisateur de lancer
   `workspace_select` — c'est lui qui choisit, l'outil ne prend aucun argument.
   Un dossier qui ne couvre pas la tâche n'est pas une impasse : propose ce
   changement, en disant que le dossier précédent deviendra injoignable.
3. **La politique** : dans une passerelle *installée* (marqueur
   `.ai_wrapper/.installed`), l'écriture est refusée sur `.claude/`, `.vibe/`,
   `.vscode/`, `.mcp.json` et `.ai_wrapper/` ; la lecture reste ouverte. Dans ce
   dépôt-ci, le marqueur est absent : modifier ces fichiers *est* le travail.
4. **Les secrets** : tout fichier `*.env` ou `.env.*` est refusé en lecture
   comme en écriture, partout. Demande les **noms** des variables, jamais leurs
   valeurs.

Détail, pièges et cas limites : documentation `perimetre`.

## La documentation : où elle est, quand la lire

**Chaque famille a sa documentation dans la passerelle**, et c'est la seule
version de référence : déroulé normal, pièges connus, ce qui est refusé et
pourquoi. Ne travaille jamais sur une famille de mémoire.

**Quand la lire** : avant d'utiliser une famille pour la première fois dans la
session ; dès qu'un refus ou un résultat t'étonne ; avant d'affirmer qu'un geste
est impossible.

**Comment la lire** :

1. **Par la Resource MCP** `aiw://docs/<famille>` — avec l'outil de lecture des
   Resources MCP de ton client (`ReadMcpResourceTool`, serveur `aiw`).
2. **En repli, par l'outil** `mcp__aiw__docs` si tu ne disposes pas de lecture
   des Resources, ou si elle échoue : `docs()` rend le sommaire,
   `docs(famille="powerpoint")` le document entier et la liste de ses sections,
   `docs(famille="powerpoint", partie="charte")` une seule section. Le texte est
   le même par les deux chemins.

Les noms d'outils y sont écrits sans préfixe (`excel_write`) ; tu les appelles
avec celui de ton client (`mcp__aiw__excel_write`).

## Les familles

| Famille | Outils | Rôle | Documentation |
| --- | --- | --- | --- |
| Dossier autorisé | `workspace_*`, `audit_tail` | Périmètre, lecture et écriture de texte, journal | `perimetre` |
| Navigateur | `browser_*` | Naviguer, lire, cliquer — chaque action validée | `navigateur` |
| Web | `web_*` | Récupérer une URL en `GET`, sans navigateur | `web` |
| Excel | `excel_*` | Lire et écrire des classeurs | `excel` |
| Word | `word_*` | Lire, écrire, mettre en forme, modèles | `word` |
| PowerPoint | `pptx_*` | Lire ; écrire par un **plan** ; charte et style | `powerpoint` |
| Office | `office_*` | Capacités, vérification OOXML, préparation d'images | `office` |
| PDF — transcription | `pdf_*` | OCR : le document **sort** de la machine, facturé | `pdf` |
| PDF — fabrication | `pdfdoc_*` | PDF fabriqué **ici**, rien n'en sort | `pdfdoc` |
| Commandes | `command_*` | Exécuter sans shell, confiné | `commandes` |
| Analyse | `analysis_*` | Explorer ; produire par un plan | `analyse` |
| Cartographie | `map_*` | Décrire un fichier ; produire par un chantier | `cartographie` |
| Figures | `figure_*` | Graphiques, logigrammes, frises | `figures` |
| Recettes | `recette_*` | Rejouer un plan déjà validé, sans le réécrire | `recettes` |
| Signalement | `issue_*` | Remonter les défauts de la passerelle | `signalement` |

Trois documentations transverses complètent ce tableau : `perimetre`,
`methode` (les deux réflexes ci-dessous, en détail) et `validation`
(fenêtres, codes d'erreur, diagnostic).

## Deux réflexes qui priment sur le reste

1. **L'outil, pas le script.** Quand un outil de la passerelle fait le geste,
   c'est lui qui le fait : un `excel_write` montre les cellules avant et après,
   un script `openpyxl` ne montre que « exécuter python maj.py ». Un script
   reste légitime pour ce qu'aucun outil ne fait — calculer, vérifier, tester —
   écrit par `workspace_write_text`, puis lancé par `command_run`, jamais en
   ligne de commande inline.
2. **Le geste le plus complet, pas la suite de petits gestes.** Un plan
   d'analyse, un chantier cartographique, un plan PowerPoint, un modèle Word
   portent des garanties qu'une chaîne manuelle perd, et ouvrent une fenêtre
   au lieu de vingt. **Le refus d'un outil complet est un résultat** :
   rapporte-le tel quel, ne le reconstruis pas à la main.

## Face à une validation

- **Annonce avant d'appeler** : la fenêtre surgit sinon sans contexte.
- **Groupe le travail** : une fenêtre plutôt que vingt.
- **Un refus est définitif** : ne relance pas la même action autrement.
- **Trois refus, trois choses à dire** : `approval_denied`, l'utilisateur a
  refusé ; `approval_expired`, personne n'a répondu ; `approval_unavailable`,
  aucune fenêtre n'a pu s'afficher. Ne les confonds pas.
- Une autorisation mémorisée ou une autovalidation peuvent exister : ne compte
  jamais dessus, annonce chaque action comme si elle allait être validée.

Détail — portée des mémorisations, autovalidation, codes d'erreur, outils de
diagnostic : documentation `validation`.

## Le signalement attend quelque chose de toi

Tu es le seul témoin de la plupart des défauts de la passerelle. Deux cas se
signalent **contre toi-même**, sans attendre qu'on te le demande : un outil qui
t'a laissé fournir une valeur sans source (`latitude_excessive`), et un
enchaînement prévu que tu as refait à la main (`pipeline_contourne`). Cherche
avant de publier, annonce avant la fenêtre, propose en fin de tâche. Détail :
documentation `signalement`.

## Développer ce dépôt

```
pip install -e ".ai_wrapper[dev]"   # depuis la racine du dépôt
cd .ai_wrapper                      # pytest et ruff y lisent leur pyproject.toml
python -m pytest
ruff check src tests
```

La documentation des familles vit dans
[.ai_wrapper/src/aiw/docs/](.ai_wrapper/src/aiw/docs/), un fichier par
famille : **c'est là qu'une règle s'écrit ou se corrige**, et nulle part
ailleurs. Ce fichier-ci, `AGENTS.md` et `.github/copilot-instructions.md` ne
portent que le socle commun.

Le code de sécurité vit dans [.ai_wrapper/src/aiw/security/](.ai_wrapper/src/aiw/security/)
et le portail de validation dans [.ai_wrapper/src/aiw/approval/](.ai_wrapper/src/aiw/approval/).
Deux invariants à ne jamais casser :

1. aucun chemin n'atteint le système de fichiers sans passer par le `resolve()`
   d'un gardien — `WorkspaceGuard` pour le dossier de l'utilisateur, un
   `ScratchGuard` par temporaire (analyse, cartographie, transcriptions), tous
   bâtis sur le même `confine()` ;
2. aucune écriture ni action navigateur n'a lieu sans un appel préalable au
   portail de validation — les contrôleurs exposent `preview_*` et `apply_*`
   séparément précisément pour que ce soit vérifiable.
<!-- END ai_wrapper -->
