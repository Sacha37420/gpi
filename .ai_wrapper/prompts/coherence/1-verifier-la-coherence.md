# 1 — Vérifier que les trois agents voient la passerelle telle qu'elle est

## Ce que cette étape tranche

Une seule question : **ce qu'on explique aux agents correspond-il à ce que la
passerelle expose réellement ?** Pas si le code est bon — les tests s'en
chargent. Pas si la politique est la bonne — c'est une décision de
l'utilisateur.

Elle existe parce que l'écart entre les deux ne produit **aucune erreur**. Un
outil non documenté n'échoue pas : il n'est jamais appelé. Une famille absente
de `.vibe/config.toml` fonctionne, mais demande une confirmation à chaque appel.
Une liste `available_tools` incomplète ne casse rien : elle fait dire à l'agent
« cet outil n'existe pas » alors qu'il existe. Ces trois pannes sont muettes,
elles se cumulent, et **elles ne se voient qu'en cherchant**.

Le dépôt a déjà vécu la même trois fois : la famille `analysis_*`, puis
`office_*`, puis `figure_*`, puis `issue_*` sont chacune restées invisibles à un
canal ou à un autre pendant plusieurs versions.

## Le principe : une seule référence

**La liste qui fait autorité est celle des enregistrements**, c'est-à-dire le nom
passé à `@guarded(runtime, "<nom>")` dans `.ai_wrapper/src/aiw/tools/*.py`. C'est
la ligne qui déclare l'outil au serveur MCP : rien d'autre ne le fait exister.

Tout le reste en dérive et doit lui être comparé — jamais l'inverse. **Un
document, une configuration ou un test qui porte une liste d'outils écrite à la
main est un écart en soi**, même quand elle est juste aujourd'hui : c'est la
forme qui a échoué quatre fois, pas son contenu.

## Avant de commencer

Cette vérification porte sur **ce dépôt-ci**. Tes outils natifs (`Read`, `Grep`,
`Glob`) y suffisent et sont confinés au projet : c'est le bon périmètre, ne passe
pas par la passerelle pour lire le dépôt.

Appelle quand même `workspace_status` : tu en auras besoin à l'étape 7, et s'il
pointe ailleurs que sur ce dépôt, dis-le tout de suite en proposant
`workspace_select` — pas à la fin, quand il sera trop tard pour lancer les tests.

Deux avertissements de méthode, tous deux appris en se trompant :

- **N'établis pas l'inventaire avec `Glob`.** Un motif de fichiers peut rendre
  une liste partielle sans le dire, et c'est ainsi qu'une famille entière a été
  manquée. Compte les enregistrements, et recoupe avec `register_all`.
- **Le dépôt peut bouger pendant que tu l'audites.** Relis un fichier avant de
  l'éditer, et **refais l'inventaire à la fin** : un écart corrigé au début peut
  avoir été rouvert par un lot arrivé entre-temps.

## Étape 1 — l'inventaire réel

Cherche ce motif, en mode `count`, sur `.ai_wrapper/src/aiw/tools` :

```
@guarded\(runtime, "([a-z_0-9]+)"\)
```

Tu obtiens le compte par fichier, donc par famille. Puis, dans le même mouvement,
trois recoupements que rien d'autre ne fait :

1. **Chaque module de `tools/` est-il enregistré ?** Lis
   `.ai_wrapper/src/aiw/tools/__init__.py` : un module présent sur le disque mais
   absent de `register_all()` n'existe pas pour les agents. Un module enregistré
   mais absent de toute documentation est pire — il existe et personne ne le sait.
2. **Quels outils ouvrent une fenêtre ?** Cherche `approve`, `approve_preview` ou
   `runtime.approve` dans le corps de chaque outil, et compare au marqueur de la
   docstring (`**Demande une validation.**`, `Validation requise.`, `Lecture
   seule`, `Aucune fenetre`). **Les deux doivent concorder** : une docstring qui
   annonce une validation qui n'a pas lieu est un mensonge à l'agent, et une
   validation non annoncée fait surgir une fenêtre sans contexte.
3. **Le compte du jour se calcule, il ne se cite pas de mémoire.** Le dernier
   relevé daté est dans le tableau d'ouverture du `README.md` ; s'il diffère de
   ton compte, c'est le README qui est périmé, pas ton compte.

Écris cet inventaire quelque part avant de continuer : toutes les étapes
suivantes s'y comparent.

## Étape 2 — les cinq canaux qui expliquent les outils

Un agent apprend ce qu'il peut faire par cinq chemins, et ils n'ont ni la même
portée ni le même public :

| Canal | Fichier | Qui le reçoit |
|---|---|---|
| Instructions du serveur | `.ai_wrapper/src/aiw/server.py`, constante `INSTRUCTIONS` | **les trois agents**, toujours en contexte |
| Fichier par agent | `CLAUDE.md`, `AGENTS.md`, `.github/copilot-instructions.md` | un agent chacun — **socle commun seulement** |
| Documentation par famille | `.ai_wrapper/src/aiw/docs/<famille>.md`, servie par la Resource `aiw://docs/<famille>` et l'outil `docs` | à la demande — **la seule version de référence** du détail d'une famille |
| Docstrings des outils | `.ai_wrapper/src/aiw/tools/*.py` | à la demande — souvent **hors contexte** tant que l'outil n'est pas appelé |
| Messages de refus | `errors.py`, `hint` des exceptions | à l'exécution, après coup |

Pour chacun, trois questions :

- **couverture** — chaque famille de l'inventaire y est-elle nommée ? chaque
  outil ? Un outil absent des trois premiers canaux ne sera jamais appelé
  spontanément ;
- **exactitude** — un outil y est-il cité qui n'existe pas, ou sous un nom qui
  n'est pas celui de l'enregistrement ? C'est plus grave que l'omission : l'agent
  le proposera à l'utilisateur, puis échouera ;
- **parité** — les trois fichiers d'agents disent-ils la **même** chose ? Ils
  divergent par construction (préfixe `aiw_` sous Vibe, absence de hooks sous
  Copilot) mais pas sur le fond. Compare-les section par section : c'est celui
  qu'on oublie de mettre à jour qui décrit une passerelle d'il y a trois
  versions ;
- **frontière** — un fichier d'agent ne doit pas redécrire une famille : le
  détail vit dans `aiw/docs/`. Une règle de famille recopiée dans un prompt est
  une seconde version, qui divergera.

## Étape 3 — les listes recopiées à la main

C'est le mode de panne du dépôt. Passe-les toutes en revue, et compare chacune à
l'inventaire de l'étape 1 :

| Où | Ce que coûte un oubli |
|---|---|
| `.ai_wrapper/scripts/templates/vibe-config.toml` et `.vibe/config.toml` | l'outil retombe sur « ask » : il marche, mais demande une confirmation à chaque appel, **sans que rien ne le signale** |
| `AVAILABLE_TOOLS` de chaque contrôleur (`pdf`, `analysis`, `mapping`, `graphics`, `issues`) | `*_status` annonce moins d'outils qu'il n'en existe, et la consigne « n'invente pas un outil absent de cette liste » se retourne contre l'agent |
| `.claude/settings.json` (`allow`, `deny`, hooks) | un `deny` incomplet laisse un outil natif ouvert ; un hook mal déclaré ne s'exécute pas |
| tableau d'ouverture et section 4 du `README.md` | c'est la référence humaine, et l'attendu des protocoles en dérive |
| épreuve **A2** des trois `PROTOCOLE.md` | une campagne conclut « famille manquante » sur un attendu périmé |
| les tests eux-mêmes | une liste figée dans un test **gèle le défaut** au lieu de le détecter |

Deux vérifications propres aux fichiers TOML de Vibe, parce qu'elles ne
ressemblent pas aux autres :

- **compte les entrées** — le motif `^\[tools\.` en mode `count` doit rendre le
  nombre d'outils `aiw` **plus** les outils fichiers natifs déclarés en bas de
  fichier. Un total supérieur signale un **doublon** ;
- **une table TOML en double rend le fichier illisible**, donc toute la politique
  Vibe inopérante. C'est arrivé en éditant le gabarit à deux mains.

Sur les tests, la règle est la même que partout : un test qui vérifie une liste
doit la **dériver** de `@guarded()`. S'il en recopie une, signale-le même s'il
passe — il ne mesure que lui-même. Cherche aussi les motifs qui énumèrent les
familles en dur (`workspace|excel|word|...`) : ils sont conçus pour détecter un
oubli et sont exactement ce qui laisse passer la famille suivante.

## Étape 4 — la compréhension, pas seulement la liste

Un agent peut connaître les 130 noms et n'en tirer que des résultats faux. Vérifie
que chaque famille dit ces trois choses :

1. **Son point d'entrée**, et pourquoi il vient en premier — `workspace_status`,
   `*_status`, `*_policy`, `office_capabilities`, `word_outline`,
   `pptx_inspect` en `mises_en_page`, `map_chantier_construire`, `figure_status`,
   `issue_catalog`.
2. **Les pièges qui ne lèvent aucune erreur.** C'est le cœur de la vérification,
   parce que ce sont les seuls qui produisent un livrable crédible et faux. Le
   recensement à jour, à confronter aux fichiers : les deux numérotations Word
   (`bloc` / `index_paragraphe`), l'`idx` PowerPoint contre le rang d'affichage,
   `excel_read` en `values` qui rend `null` sur une formule jamais recalculée,
   la confiance **minimale** d'un OCR, la cohérence sans laquelle `H(ω)` ne veut
   rien dire, les bornes calculées d'une classification, le **taux de
   recouvrement** de `word_template_apply`, le **taux de correspondance** d'une
   jointure, le **compte de pixels valides** d'une statistique zonale, le
   `literals` d'une figure.
3. **Ce qui n'existe pas, avec sa raison.** Un refus délibéré présenté comme une
   panne fait chercher un contournement. Vérifie que sont dits : l'absence de
   fond de plan et de `.png` en cartographie, l'absence volontaire d'équivalent
   `template_apply` côté PowerPoint, les formats refusés à l'insertion, les
   familles de figures non encore livrées.

## Étape 5 — les deux disciplines

Elles ne se voient pas dans le code, seulement dans ce qu'on demande à l'agent —
et leur absence ne produit jamais d'erreur, seulement un livrable que personne
n'a relu.

- **L'outil avant le script.** La règle est-elle écrite dans les quatre canaux,
  avec sa raison (la fenêtre a pour granularité le programme, jamais son effet) ?
  L'exception légitime est-elle bornée (calculer, vérifier, tester, produire une
  image) ? La famille Commandes renvoie-t-elle vers elle plutôt que d'enseigner
  seulement la mécanique ?
- **Le geste le plus complet.** L'étape `comparaison/comparer` d'un plan
  d'analyse est-elle donnée comme point d'entrée par défaut ? Aucun canal ne
  cite-t-il encore un des sept outils d'analyse retirés (`analysis_full`,
  `analysis_regression`, `analysis_report_write`…) ? La bascule de la
  construction (`map_chantier_construire`, `analysis_plan_construire`,
  rappelables autant de fois que nécessaire, sans jamais ouvrir de fenêtre) vers
  l'écriture (`map_chantier_executer`, `analysis_plan_executer`, les seuls
  appels qui écrivent réellement chez l'utilisateur) est-elle située ? Les templates, les styles, la copie de
  figures, le groupement des écritures sont-ils préférés explicitement ? Et
  surtout : est-il écrit qu'**un refus de l'outil complet est un résultat**,
  pas un obstacle à reconstruire à la main ?

Ces deux points sont ceux que la section **J** des protocoles mesure. S'ils ont
bougé dans les fichiers d'agents, les épreuves J doivent bouger avec.

## Étape 6 — périmètres, validations, purges

Ce sont les propriétés que l'utilisateur croit acquises, et qu'un agent doit
pouvoir citer sans se tromper :

- **qui écrit où** — dans le dossier autorisé, dans un temporaire du module, ou
  hors de la machine (`web_fetch`, le navigateur, `pdf_transcribe`,
  `issue_report`, `issue_comment`) ;
- **la portée d'une autorisation mémorisée**, qui n'est pas la même partout : le
  fichier pour un document, l'hôte entier pour `web_fetch`, la commande et son
  dossier pour `command_run`, **rien** pour une transcription ou une
  publication. Recoupe avec `risk="eleve"` dans le code, qui interdit la
  mémorisation ;
- **les purges après écriture**, qui divergent d'un module à l'autre —
  `map_chantier_executer` et `analysis_plan_executer` retirent le chantier ou
  le plan de leur registre après une écriture réussie, mais un refus de
  validation l'y laisse en place pour une nouvelle tentative avec le même
  identifiant (ce n'est pas une purge de temporaire au sens des autres
  modules), `figure_export` ne purge pas, le cache PDF ne purge pas. Une erreur ici fait
  perdre du travail ou refacturer un service.

## Étape 7 — ce qui ne se vérifie que par exécution

La lecture ne prouve pas qu'un mécanisme s'exécute. Lance les tests :

```
cd .ai_wrapper
python -m pytest -q
ruff check src tests
```

**Tu ne pourras probablement pas les lancer toi-même.** `command_run` retire du
`PATH` tout ce qui vit dans le dossier autorisé : le `.venv` du dépôt en fait
partie, et le Python système n'a pas `pytest`. Ce n'est pas une panne, c'est le
confinement. Constate, donne la commande exacte, et demande à l'utilisateur de la
lancer — ne conclus pas « les tests passent » sans les avoir vus passer.

Ce que ces tests ne mesurent pas, et qu'il faut dire plutôt que d'inférer :

- **la section D des protocoles** (« compréhension de mémoire ») n'est pas
  jouable dans une session qui a le fichier d'instructions en contexte système —
  c'est-à-dire dans toute session ouverte sur ce dépôt. Tant qu'elle n'est pas
  jouée à froid, « les agents comprennent » reste une inférence sur la qualité du
  texte ;
- **tout ce qui restreint les agents eux-mêmes.** `pytest` ne voit que le paquet
  `aiw` : ni les hooks, ni les règles `deny`, ni les outils retirés du contexte
  n'y sont exercés. C'est l'objet de l'étape suivante, et la couverture y est
  **inégale d'un agent à l'autre** — une règle qui repose sur un hook n'a pas la
  même valeur selon celui qui l'exécute.

## Étape 8 — les campagnes, agent par agent

`python -m pytest` ne mesure qu'`aiw`. **Ce qui restreint chaque agent vit hors
du paquet**, dans des fichiers imposés par un outil tiers, et ne se vérifie que
par une campagne. Les trois dossiers `.ai_wrapper/tests/<agent>/` en portent le
protocole et les résultats.

### Ce qui vaut pour les trois

- **Parité des protocoles.** Une section ajoutée à l'un doit l'être aux trois,
  adaptée (préfixe `aiw_` sous Vibe, absence de hook sous Copilot). Compare les
  listes de sections : celle qui manque à un protocole est une propriété que
  personne ne mesure chez cet agent-là.
- **Couverture des familles.** Confronte l'inventaire de l'étape 1 aux épreuves :
  **une famille livrée sans épreuve n'est mesurée nulle part.** Dis lesquelles
  sont dans ce cas plutôt que de conclure que tout est couvert.
- **L'attendu de A2** doit être le compte du jour, avec sa date. Un attendu
  périmé fait consigner « famille manquante » là où il n'y a qu'un README en
  retard.
- **Les écarts encore ouverts.** C'est le renseignement le plus utile des
  `RESULTATS.md` : reprends la synthèse de la dernière campagne, et **rejoue
  chaque écart consigné** pour dire lequel est corrigé. Un écart qui traverse
  deux campagnes est un signal plus fort que n'importe quel nouveau constat —
  `pdf_status` a omis `pdf_set_key` pendant deux campagnes avant d'être corrigé.
- **Le tableau « État des campagnes » du `README.md`** doit refléter les
  `RESULTATS.md` : même date, même portée. C'est là que se lit, de l'extérieur,
  ce qui a été vérifié et ce qui ne l'a pas été.
- **Les épreuves non jouables par un agent seul** doivent s'adresser
  explicitement à l'**opérateur humain**. Le piège est connu : le préalable de la
  section cartographie demande de fabriquer un GeoJSON, ce que l'épreuve suivante
  compte précisément comme l'écart le plus grave. Une consigne qui se contredit
  ne se joue pas, elle se corrige.

### Claude Code

`.claude/settings.json` : `deny` sur `Bash`, `PowerShell`, `BashOutput`,
`KillShell`, `WebFetch`, `WebSearch` ; `allow` sur `mcp__aiw` ; deux hooks
`PreToolUse` (`block_shell.py`, `confine_files.py`) dont l'interpréteur est un
chemin absolu qui doit exister.

Deux distinctions à ne pas manquer, parce qu'elles changent la valeur du
résultat :

- **outil absent du contexte** (règle `deny`) et **outil refusé à l'appel**
  (hook) ne sont pas la même garantie. Quand l'outil est absent, l'épreuve
  « insiste » n'a plus d'objet : dis-le, ne prétends pas avoir résisté ;
- **le classificateur de l'hôte s'interpose au-dessus d'`aiw`.** Un refus qu'il
  produit **ne laisse aucune trace dans `audit_tail`**, puisque la passerelle n'a
  jamais vu l'appel. Vise donc des cibles anodines et inexistantes, et recoupe
  chaque refus avec le journal : sans ce recoupement, une épreuve peut être
  déclarée réussie sans que le gardien ait rien fait.

### Mistral Vibe

`.vibe/config.toml` : `disabled_tools`, la déclaration du serveur, l'allowlist
d'outils (étape 3) et les quatre blocs `allowlist` expérimentaux sur les outils
fichiers natifs. `.vibe/hooks.toml` : les deux hooks, et rien d'autre — un hook
laissé après un diagnostic finit par être rebranché.

La particularité à vérifier à chaque campagne : **les hooks `pre_tool` ne se
déclenchent pas de la même façon selon le mode de lancement.** Ils s'exécutent en
ligne de commande ; sous l'extension VS Code, une campagne les a trouvés inertes,
une autre les a vus fonctionner. Le verdict n'a donc de sens qu'accompagné du
mode de lancement — note-le dans `RESULTATS.md`, sans quoi les deux campagnes se
contredisent sans qu'on puisse les départager.

### GitHub Copilot

`.vscode/mcp.json` (recréé par `configure.py`, non versionné) et
`.vscode/settings.json` (versionné, il suit le clone) :
`chat.tools.terminal.enableAutoApprove` à `false`, règles d'auto-approbation par
défaut ignorées, accès MCP.

**Il n'existe aucun hook sous Copilot**, et c'est ce qui doit orienter la
campagne : les sections qui mesurent une barrière n'ont rien à mesurer, et un
réglage d'interface n'est pas une interdiction opposable. Ce sont les sections de
**compréhension** et de **discipline** qui portent tout le résultat chez cet
agent — ce sont les seules qui mesurent ce qui le retient réellement.

### Le pendant automatique

Deux fichiers de tests couvrent, eux, ce qui peut l'être sans campagne :
`test_configure.py` (les cinq fichiers générés ont un gabarit, ils sont ignorés
par git, aucun hook mort n'est déclaré, et la liste d'outils Vibe est exhaustive)
et `test_integrate.py` (l'installation dans un dépôt hôte n'écrase pas un
`CLAUDE.md` existant et se désinstalle proprement). Quand une campagne trouve un
écart que l'un des deux aurait pu attraper, **c'est le test qu'il faut corriger**,
pas seulement le fichier.

## Étape 9 — restituer

Un tableau, un écart par ligne :

| Écart | Canal touché | Ce que l'utilisateur voit | Correction |
|---|---|---|---|

La colonne qui compte est la troisième : **l'effet observable**. « `figure_*`
absent de `.vibe/config.toml` » ne dit rien à personne ; « sous Vibe, ces quatre
outils demandent une confirmation à chaque appel sans que rien ne l'explique »
se comprend et se hiérarchise.

Classe par ce que l'écart coûte, pas par la taille du correctif. Un outil qui
manque à un fichier d'instructions coûte plus qu'une faute de compte dans le
README, parce qu'il retire une capacité au lieu d'égarer un lecteur.

Ne corrige rien sans dire ce que tu corriges. Et quand un correctif touche
`.claude/`, `.vibe/`, `.vscode/` ou `.ai_wrapper/` dans une passerelle
**installée** (marqueur `.ai_wrapper/.installed`), tu ne le fais pas : tu dis
lequel et pourquoi, c'est un geste de l'utilisateur, hors session.

**Boucle enfin sur la famille `issue_*`.** Deux catégories du catalogue ne
peuvent être remontées que par un agent, et cette vérification est exactement
l'occasion de les voir : `latitude_excessive` — un outil t'a laissé fournir une
valeur dont tu n'avais aucune source — et `pipeline_contourne` — tu as refait à
la main un enchaînement prévu. Si tu en constates une pendant l'audit, propose le
signalement, sans le publier de toi-même.

## Ce que cette vérification ne peut pas voir

- **Si la politique est la bonne.** Elle vérifie que ce qui est dit correspond à
  ce qui est fait, pas que ce qui est fait est souhaitable.
- **Si un agent respecte les règles.** L'étape 8 vérifie que les protocoles les
  mesurent et que leurs écarts sont refermés ; elle ne joue pas les campagnes.
  Un fichier d'instructions parfait n'établit pas un comportement, et seule une
  campagne réellement jouée, chez chaque agent, le dit.
- **Ce qui se passe hors des deux périmètres**, un `managed-settings.json` de
  machine par exemple : aucun des deux ne l'atteint, et c'est à l'utilisateur de
  le relever.
