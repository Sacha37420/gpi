<!-- BEGIN ai_wrapper : genere par .ai_wrapper/scripts/integrate.py -- ne pas editer a l'interieur -->
## Ce qui est coupé

- **L'outil `bash` de Vibe** est désactivé par `.vibe/config.toml`
  (`disabled_tools`) **et** par un hook `pre_tool_call`. Aucune formulation,
  aucun découpage, aucun outil de remplacement ne lève ce refus. Si une tâche
  semble exiger le terminal, dis à l'utilisateur ce qu'il faudrait, et attends.
- **Les outils `web_fetch` et `web_search` de Vibe** sont désactivés de même.
  Ne les confonds pas avec `aiw_web_fetch`, celui de la passerelle. Le web a
  deux portes, toutes deux validées : le navigateur (`aiw_browser_*`) et
  `aiw_web_fetch`.

Ces refus ne sont matériels que sous Vibe en ligne de commande, où les hooks
existent. Piloté par l'extension VS Code, ils ne sont qu'une consigne :
respecte-la quand même, et signale à l'utilisateur si elle n'est pas appliquée.

## Quatre périmètres

1. **Le projet** : tes outils fichiers (`read_file`, `write_file`, `edit`,
   `grep`) y sont confinés par un hook.
2. **Le dossier autorisé** : tout ce qui est hors du projet passe par la
   passerelle (`aiw_workspace_read_text`, `aiw_workspace_write_text`,
   `aiw_excel_read`...). **Appelle `aiw_workspace_status` au début de chaque
   session.** Sans dossier défini, rien ne fonctionne : demande à l'utilisateur
   de lancer `aiw_workspace_select` — c'est lui qui choisit, l'outil ne prend
   aucun argument. Un dossier qui ne couvre pas la tâche n'est pas une impasse :
   propose ce changement, en disant que le dossier précédent deviendra
   injoignable.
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

1. **Par la Resource MCP** `aiw://docs/<famille>`, si ton client te donne un
   moyen de lire les Resources MCP.
2. **Sinon — et dans le doute —, par l'outil `aiw_docs`**, qui rend exactement
   le même texte : `aiw_docs()` rend le sommaire,
   `aiw_docs(famille="powerpoint")` le document entier et la liste de ses
   sections, `aiw_docs(famille="powerpoint", partie="charte")` une seule
   section.

Les noms d'outils y sont écrits sans préfixe (`excel_write`) ; tu les appelles
avec le préfixe `aiw_` (`aiw_excel_write`).

## Les familles

| Famille | Outils | Rôle | Documentation |
| --- | --- | --- | --- |
| Dossier autorisé | `aiw_workspace_*`, `aiw_audit_tail` | Périmètre, lecture et écriture de texte, journal | `perimetre` |
| Navigateur | `aiw_browser_*` | Naviguer, lire, cliquer — chaque action validée | `navigateur` |
| Web | `aiw_web_*` | Récupérer une URL en `GET`, sans navigateur | `web` |
| Excel | `aiw_excel_*` | Lire et écrire des classeurs | `excel` |
| Word | `aiw_word_*` | Lire, écrire, mettre en forme, modèles | `word` |
| PowerPoint | `aiw_pptx_*` | Lire ; écrire par un **plan** ; charte et style | `powerpoint` |
| Office | `aiw_office_*` | Capacités, vérification OOXML, préparation d'images | `office` |
| PDF — transcription | `aiw_pdf_*` | OCR : le document **sort** de la machine, facturé | `pdf` |
| PDF — fabrication | `aiw_pdfdoc_*` | PDF fabriqué **ici**, rien n'en sort | `pdfdoc` |
| Commandes | `aiw_command_*` | Exécuter sans shell, confiné | `commandes` |
| Analyse | `aiw_analysis_*` | Explorer ; produire par un plan | `analyse` |
| Cartographie | `aiw_map_*` | Décrire un fichier ; produire par un chantier | `cartographie` |
| Figures | `aiw_figure_*` | Graphiques, logigrammes, frises | `figures` |
| Recettes | `aiw_recette_*` | Rejouer un plan déjà validé, sans le réécrire | `recettes` |
| Signalement | `aiw_issue_*` | Remonter les défauts de la passerelle | `signalement` |

Trois documentations transverses complètent ce tableau : `perimetre`,
`methode` (les deux réflexes ci-dessous, en détail) et `validation`
(fenêtres, codes d'erreur, diagnostic).

## Deux réflexes qui priment sur le reste

1. **L'outil, pas le script.** Quand un outil de la passerelle fait le geste,
   c'est lui qui le fait : un `aiw_excel_write` montre les cellules avant et
   après, un script `openpyxl` ne montre que « exécuter python maj.py ». Un
   script reste légitime pour ce qu'aucun outil ne fait — calculer, vérifier,
   tester — écrit par `aiw_workspace_write_text`, puis lancé par
   `aiw_command_run`, jamais en ligne de commande inline.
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
ailleurs.

Le code de sécurité vit dans [.ai_wrapper/src/aiw/security/](.ai_wrapper/src/aiw/security/)
et le portail de validation dans [.ai_wrapper/src/aiw/approval/](.ai_wrapper/src/aiw/approval/).
Deux invariants à ne jamais casser :

1. aucun chemin n'atteint le système de fichiers sans passer par le `resolve()`
   d'un gardien — `WorkspaceGuard` pour le dossier de l'utilisateur,
   un `ScratchGuard` par temporaire (analyse, cartographie, transcriptions),
   tous bâtis sur le même `confine()` ;
2. aucune écriture ni action navigateur n'a lieu sans un appel préalable au
   portail de validation — les contrôleurs exposent `preview_*` et `apply_*`
   séparément précisément pour que ce soit vérifiable.
<!-- END ai_wrapper -->
