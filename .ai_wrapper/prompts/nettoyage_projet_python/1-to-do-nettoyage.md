# Nettoyage d'un projet Python — orchestrateur

Chaîne qui range un projet Python existant **sans changer son comportement
observable**, avant de proposer — seulement si l'utilisateur le veut — de
factoriser ce qui s'y répète réellement.

**L'utilisateur choisit le dossier** (`workspace_select`) et, si le projet vit
dans un sous-dossier de ce périmètre, le précise en argument de la commande.
Tout le reste passe par la passerelle.

## Ce que la chaîne cherche

Un projet Python qui grandit par ajouts successifs accumule des scripts qui se
ressemblent, une liste de dépendances en retard sur les imports réels, et du
code copié-collé d'un script à l'autre. Nettoyer, ici, ce n'est pas réécrire :
c'est d'abord établir un état des lieux **vérifiable, pas deviné**, ranger ce
qui peut l'être sans toucher au code, et seulement ensuite — sur validation
explicite, jamais par défaut — regrouper ce qui est réellement dupliqué.

**La règle qui gouverne tout : modifier le moins possible, et ne jamais
casser un programme qui fonctionne.** Un projet qui marchait avant une étape
doit marcher après — ce qui se vérifie (§ *Vérifier, pas affirmer*), pas ce
qui se suppose.

## Le déroulé

| # | Prompt | Produit | Touche au code existant ? |
|---|---|---|---|
| 0 | [`1.0-analyser.md`](1.0-analyser.md) | un rapport : points d'entrée, dépendances, doublons | non — lecture seule |
| 1 | [`1.1-reorganiser.md`](1.1-reorganiser.md) | `scripts/` (installeur qui trouve Python puis crée `.venv`, un script d'exécution par point d'entrée qui installe l'environnement si besoin) et `ORGANISATION_PROJET.html` à la racine | non — ajouts seulement |
| 2 | [`1.2-centraliser.md`](1.2-centraliser.md) | un socle commun **proposé**, puis (validation) écrit, et les scripts d'origine mis à jour pour l'importer | oui, seulement si validé |
| 3 | [`1.3-tester.md`](1.3-tester.md) | une liste de tests **proposée**, puis (validation) implémentée | non — ajoute des fichiers de test |

Les étapes 0 et 1 s'enchaînent sans repasser par l'utilisateur : aucune des
deux n'est destructrice, la seconde n'ajoute que des fichiers neufs. Les
étapes 2 et 3 s'arrêtent chacune sur une proposition et **attendent une
décision explicite** avant d'écrire quoi que ce soit.

## Deux périmètres, à ne jamais confondre

Le script d'inventaire, les gabarits d'installation/exécution et le gabarit
de la carte HTML vivent dans **ce dépôt**, sous
`prompts/nettoyage_projet_python/` (et son sous-dossier `scripts/`) : lis-les
avec l'outil natif `Read`. Le projet à nettoyer vit dans le **dossier
autorisé d'`aiw`**, atteint
uniquement par la passerelle (`workspace_list`, `workspace_read_text`,
`workspace_write_text`, `command_run`). Les outils natifs ne sortent pas du
dépôt, les outils `aiw` n'y entrent pas — un refus t'indiquera lequel des deux
tu viens de franchir.

## Vérifier, pas affirmer

Deux moments où « le programme fonctionne encore » se prouve, et ne se
suppose pas :

- **avant toute écriture** (étape 0), l'inventaire lui-même ne modifie rien et
  n'exécute rien du projet analysé — il ne fait que lire et analyser la
  syntaxe (module `ast`) ;
- **après toute modification d'un fichier existant** (étape 2, la seule qui en
  fait), relance au minimum une vérification syntaxique
  (`python -m py_compile`) sur chaque fichier touché, et — quand une
  invocation sans effet de bord existe (`--help`, une commande de lecture) —
  une exécution réelle, avant de déclarer l'étape terminée, jamais après
  coup. Si aucune invocation sûre n'existe, dis-le explicitement plutôt que de
  laisser croire à une vérification plus poussée que la compilation seule.

## Ce qui ne s'invente pas

**Un « programme indépendant » se confirme, il ne se décrète pas.** Le cas
net est un fichier qui porte un bloc `if __name__ == "__main__":`. Un fichier
qui exécute du code au niveau module sans ce bloc n'est pas pour autant à
écarter — ce style existe, il est seulement moins sûr à détecter : le rapport
le marque comme un indice heuristique, jamais comme une certitude, et il se
confirme par une question posée à l'utilisateur avant de lui fabriquer un
script d'exécution (§1.1). Dans les deux cas, ne reclasse jamais un fichier
de ton propre jugement sans t'appuyer sur ce que le rapport a réellement
trouvé.

**Une dépendance déclarée ne se retire jamais sur la seule foi de
l'inventaire.** « Jamais importé directement » ne veut pas dire « inutile » :
un import dynamique, un usage en ligne de commande ou un outil de
développement ne se voit pas dans une analyse statique. Le rapport le marque
`[--]`, et un `[--]` se vérifie à la main — il ne se supprime pas.

**Un doublon `[!!]` (identique une fois normalisé) est fiable ; un `[--]`
(même nom, corps différent) ne l'est pas.** Le second peut être deux
fonctions homonymes qui ne font pas la même chose — lis les deux avant de
proposer quoi que ce soit à leur sujet.

**Le format de dépendances existant ne change pas sans qu'on te le
demande.** Un projet qui utilise `requirements.txt` garde `requirements.txt` ;
ne propose `pyproject.toml` que si le projet n'a ni l'un ni l'autre, et
encore : demande d'abord.

**Un numéro de version ne se devine jamais.** S'il faut en écrire un, il vient
d'un environnement réellement installé (`pip show`, `pip freeze` via
`command_run`) ou de l'utilisateur — jamais d'une habitude ou d'un souvenir de
version « courante ».

## La cadence

| # | Geste | Étape | Ce que l'utilisateur voit |
|---|---|---|---|
| 1 | `workspace_write_text` du script d'inventaire | 0 | le script Python en entier (une fois — réutilisable si le dépôt n'a pas bougé) |
| 2 | `command_run(program="python", …)` | 0 | le programme et ses arguments |
| 3+ | `workspace_write_text`, un par fichier créé à partir des gabarits (`scripts/install.*`, un script d'exécution par point d'entrée, éventuel `requirements.txt`, `ORGANISATION_PROJET.html`) | 1 | chaque fichier en entier — annonce le nombre total avant de commencer |
| … | `workspace_write_text` du socle commun, des scripts modifiés et de `ORGANISATION_PROJET.html` régénérée, `command_run` de vérification | 2 | uniquement si l'utilisateur a validé la proposition |
| … | `workspace_write_text` des fichiers de test et de `ORGANISATION_PROJET.html` régénérée, `command_run` pour les lancer | 3 | uniquement si l'utilisateur a demandé l'implémentation |

Groupe le travail : annonce le nombre de fichiers avant une série d'écritures
plutôt que de laisser une fenêtre surgir sans contexte après l'autre. Un
refus est définitif — explique ce que tu voulais faire et attends, ne
relance pas la même action autrement.

## Restitution

À la fin de chaque étape, donne dans cet ordre : ce qui a été trouvé
(chiffré, jamais estimé), ce qui a été écrit, ce qui reste `[--]` à vérifier
à la main, et — aux étapes 2 et 3 — la question explicite qui attend une
réponse avant de continuer.
