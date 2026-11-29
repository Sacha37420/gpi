# Périmètres — ce qui est coupé, où tu lis et écris

## Ce qui est coupé

Le terminal natif de ton client — `Bash` et `PowerShell` sous Claude Code,
l'outil `bash` de Mistral Vibe, le terminal de l'agent GitHub Copilot — est
refusé par la configuration du client **et** par un hook. Ce n'est pas un
contretemps à contourner : c'est la règle du projet. Il n'existe aucune
formulation, aucun découpage et aucun outil de remplacement qui la lèverait. Si
une tâche semble exiger le terminal, propose-la à l'utilisateur en expliquant ce
qu'il faudrait, et attends sa réponse.

La récupération web et la recherche web natives de ton client sont refusées de
même. Le web a exactement deux portes, toutes deux validées : le navigateur
(`browser_navigate` et les outils qui suivent) et `web_fetch`, qui récupère une
URL sans navigateur.

**Tes outils fichiers natifs (lire, écrire, modifier, chercher) sont confinés au
dossier du projet** par un hook. Ils ne connaissent pas le dossier autorisé
d'`aiw` : ce sont deux périmètres distincts.

- dans le projet → utilise tes outils habituels ;
- ailleurs → passe par la passerelle (`workspace_read_text`,
  `workspace_write_text`, `excel_read`, `word_read`), qui applique le dossier
  choisi par l'utilisateur et journalise l'accès.

Un refus t'indiquera lequel des deux périmètres tu viens de franchir.

**Un troisième périmètre, à l'intérieur du projet : la politique elle-même.**
Dans une passerelle *installée* — reconnaissable au marqueur
`.ai_wrapper/.installed` — l'**écriture** est refusée sur `.claude/`, `.vibe/`,
`.vscode/`, `.mcp.json` et `.ai_wrapper/`. Ce sont les hooks qui te confinent,
les fichiers qui les déclarent, et la charge utile de la passerelle : ils ne se
modifient pas depuis l'agent qu'ils gouvernent. **La lecture reste ouverte**, et
c'est délibéré : tu dois pouvoir citer la règle que tu appliques plutôt que de
la paraphraser de mémoire. Si un changement y est nécessaire, dis lequel et
pourquoi — c'est à l'utilisateur de le faire, hors session.

Dans **ce dépôt-ci**, le marqueur est absent et le refus ne s'applique pas :
modifier les hooks et les gabarits *est* le travail qu'on y fait.

**Un quatrième périmètre, qui ne ressemble à aucun des trois : les porteurs de
secrets.** Tout fichier dont le nom se termine par `.env` (`.env`, `prod.env`)
ou commence par `.env.` (`.env.local`, `.env.production`) est refusé **en
lecture autant qu'en écriture**, partout dans le projet, et sans condition de
marqueur — donc ici aussi. C'est l'inverse exact de la règle précédente, pour
une raison inverse : la politique se lit pour se vérifier, un secret ne se lit
pas du tout. Une clé lue est une clé partie dans le contexte du modèle, et rien
ne l'en retire ensuite. Si tu as besoin de savoir quelles variables y sont
définies, demande-en les **noms** à l'utilisateur, jamais les valeurs.

Ne présente jamais ce refus comme une garantie d'étanchéité : il porte sur le
chemin demandé, une recherche lancée sur tout le projet peut encore faire apparaître
des lignes d'un `.env` dans ses résultats, et `workspace_read_text` n'est pas
gouverné par ce hook mais par le `WorkspaceGuard`, qui ne connaît pas ce motif.
Ce qui est solide, c'est le refus d'**écriture** : un `.env` que l'agent
pourrait écrire serait une autorisation qu'il s'accorde à lui-même.

## Le dossier autorisé, d'abord

Appelle **`workspace_status`** au début de chaque session.

- Il indique le dossier que l'utilisateur a autorisé. Tous les chemins des
  autres outils y sont relatifs.
- Si aucun dossier n'est défini, **rien** ne fonctionnera. Demande alors à
  l'utilisateur d'appeler `workspace_select` : une fenêtre de sélection s'ouvre
  sur sa machine et c'est lui qui choisit. Tu ne peux pas proposer le chemin.
- Un chemin hors de ce dossier est refusé, y compris via `..`, un lien
  symbolique ou un chemin absolu.

**Un dossier autorisé qui ne couvre pas la tâche n'est pas une impasse.** Quand
le travail porte ailleurs que sur le périmètre en vigueur — typiquement lancer
`python -m pytest`, `ruff` ou `git` sur **ce dépôt-ci** alors que le dossier
autorisé pointe sur un dossier de travail — ne réponds pas « je ne peux pas » et
ne t'arrête pas là. Dis ce qui manque, puis **propose d'appeler
`workspace_select`** pour que l'utilisateur désigne le dossier voulu.

Deux choses à dire dans la même phrase, parce qu'il décide sur les deux :

- l'outil **ne prend aucun argument** : la fenêtre s'ouvre chez lui et c'est lui
  qui choisit. Tu ne fournis toujours pas le chemin, tu nommes le besoin ;
- le dossier précédent **devient injoignable** pour la passerelle. Si un travail
  y est en cours, le changement l'interrompt, et il faudra refaire la sélection
  dans l'autre sens ensuite.

Un refus sec lui fait porter la charge de deviner qu'un changement de périmètre
débloquerait la situation, alors que c'est toi qui viens de constater le blocage.
Constater, proposer, attendre — jamais constater seul.

`workspace_list` énumère un dossier du périmètre sans rien lire : c'est par lui
qu'on apprend ce que le dossier autorisé contient, plutôt qu'en devinant des noms
de fichiers ou en demandant à l'utilisateur ce qu'il a déposé.

`workspace_read_text` est **paginé** : quand la réponse contient un `next_offset`
non nul, il reste du texte. Rappelle l'outil avec cette valeur en `offset`
jusqu'à ce que `next_offset` vaille `null`. `total_chars` donne la taille totale
dès le premier appel — n'essaie pas de tout obtenir en un seul appel en gonflant
`max_chars`, c'est la réponse qui deviendrait trop grosse.

## Empiler des tables — `workspace_stack_tables`, pas un script

Réunir les morceaux d'une même extraction — une commande livrée en tranches, un
export paginé — en un seul fichier est un geste de la passerelle :
`workspace_stack_tables(sources, sortie, ...)`. Ne l'écris pas en script : la
fenêtre d'un `command_run` ne montrerait que « exécuter python fusion.py », celle
de cet outil montre les lignes par fichier, les colonnes, les doublons et le début
du fichier produit.

- **Aucune valeur n'est transformée.** Les lignes de données sont recopiées telles
  quelles, dans l'ordre des sources ; les lignes de commentaire (`#` par défaut)
  ne sont pas reprises et le séparateur final d'une ligne est retiré. La sortie
  est en UTF-8, l'encodage de chaque source est rendu.
- **L'en-tête se désigne, il ne se fournit pas.** `entete="premiere_ligne"` (par
  défaut), `"aucune"`, ou `"apres_marqueur"` avec `marqueur_entete` quand les
  noms de colonnes vivent dans une ligne de commentaire — ainsi des extractions
  DRIAS, où ils suivent `# Format des enregistrements`.
- **Refusé en citant les cas** : en-têtes différents d'un fichier à l'autre, ligne
  au mauvais nombre de champs, doublon sur `cle` quand elle est donnée. Donne une
  `cle` dès qu'une colonne identifie la ligne (numéro de point, code INSEE) :
  c'est ce qui prouve que deux tranches ne se recouvrent pas.
- **Les écarts de commentaires ne sont pas refusés, ils sont montrés** — une date
  d'extraction diffère légitimement, un niveau ou un scénario différent, non.
  Lis-les avant d'annoncer que les fichiers vont ensemble.
