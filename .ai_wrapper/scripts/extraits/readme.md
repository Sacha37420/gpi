## Passerelle `aiw`

Ce dépôt embarque **`aiw`**, une passerelle MCP sous contrôle humain. Elle est
le seul chemin autorisé, pour un agent IA travaillant ici, vers le navigateur,
la récupération d'une URL, Excel, Word, PowerPoint, la transcription de PDF,
l'exécution de commandes, l'analyse de données et la cartographie. Chaque action
sensible ouvre une fenêtre de validation sur la machine de la personne qui
travaille, et le terminal direct est coupé.

Tout ce qui lui appartient vit dans **`.ai_wrapper/`**. Les fichiers posés
ailleurs — `.claude/`, `.vibe/`, `.vscode/`, `.github/` — portent le préfixe
`ai_wrapper_` ou vivent dans un sous-dossier de ce nom : rien n'entre en
collision avec ce que le projet a déjà.

### Après un clone : une étape, obligatoire

Sur une machine qui n'a **jamais** fait tourner la passerelle ici — premier
clone, ou resynchronisation depuis une autre machine sans que l'environnement
virtuel `.ai_wrapper/.venv` ait suivi (il ne le peut pas, voir plus bas) :

```
.ai_wrapper\scripts\install.bat      # Windows
sh .ai_wrapper/scripts/install.sh    # Linux / macOS
```

Il trouve un interpréteur Python, crée l'environnement virtuel, installe le
paquet et Chromium, puis appelle `configure.py` pour vous. Réentrant : le
relancer répare une installation partielle sans rien casser.

Sur une machine où cet environnement existe déjà et où seuls des chemins ont
changé (dépôt déplacé sur le disque, par exemple) :

```
python .ai_wrapper/scripts/configure.py
```

Les fichiers qui déclarent la politique de sécurité ne sont **pas versionnés** :
ils portent des chemins absolus propres à chaque machine, et les versionner
ferait voyager le poste de quelqu'un d'autre. C'est leur gabarit qui suit le
clone, et ces commandes qui les recréent.

> **Tant qu'aucune des deux n'a tourné, la passerelle n'applique aucune règle,
> et rien ne le signale.** `python .ai_wrapper/scripts/configure.py --check` le
> dit et sort en 1 — c'est la commande à mettre en intégration continue.

Les scripts de hooks, eux, **doivent** être versionnés :
`.claude/hooks/ai_wrapper_*.py`, `.vibe/hooks/ai_wrapper_*.py`, et les
commandes sous `.claude/commands/ai_wrapper/`. Aucune commande ne sait les
recréer après un clone, et un hook déclaré dont le script manque **bloque**
les outils fichiers de l'agent. Si le `.gitignore` du projet ignore `.claude/`
en entier, remplacez cette règle par `.claude/*` suivie d'exceptions en `!` :
git ne ré-inclut jamais un fichier dont le dossier parent est ignoré.

Vérifiez ensuite que le canal de validation fonctionne :

```
.ai_wrapper/.venv/bin/aiw test-dialog           # Linux / macOS
.ai_wrapper\.venv\Scripts\aiw test-dialog       # Windows
```

Si aucune fenêtre n'apparaît, le serveur refusera toute action sensible : une
action non validable ne devient jamais une action autorisée.

### Ce que la passerelle ne protège pas

`command_run` valide une **invocation** ; il n'isole pas le processus qu'il
lance. Approuver l'exécution d'un interprète — `python`, `node` — revient donc à
approuver l'exécution de code arbitraire avec vos droits, et la fenêtre affiche
un nom de fichier, pas un effet. **Lisez le script avant d'approuver.** Le détail
est dans `.ai_wrapper/` (README de la passerelle, section « Ce que la passerelle
ne protège pas »).

### Mise à jour et retrait

`.ai_wrapper.json`, à la racine, recense ce que l'installation a posé et sous
quelle empreinte. Une mise à jour **remplace** tout ce qui appartient à la
passerelle par la version de la source, retouches locales comprises, et retire
ce que la source ne fournit plus : une correction se fait dans le dépôt source
d'`ai_wrapper`, pas ici. Le retrait, lui, conserve les fichiers modifiés :

```
python .ai_wrapper/scripts/integrate.py . --check       # a-t-elle dérivé ?
python .ai_wrapper/scripts/integrate.py . --update      # depuis un dépôt source
python .ai_wrapper/scripts/integrate.py . --uninstall
```
