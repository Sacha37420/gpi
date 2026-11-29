# Audit export Excel multi-kind (kind_id = -1) — Phase 1 : analyse détaillée

**Statut : analyse close (2026-08-04), correctifs non commencés** (instruction explicite :
s'arrêter après l'analyse et remonter les incohérences avant de coder). Réf. `to_do_excel_export.md`
— tâche 1. Aucun fichier de production modifié par cette phase : la seule édition faite pour le test
(`calculation_export.py:72-76`) a été revertée après génération de l'export (`git checkout --`).

## 1. Méthode

Conformément à la consigne ("observer le fichier .xlsx réellement produit plutôt que de raisonner
uniquement sur la lecture du code") et à la leçon déjà tirée sur ce projet
(`PHASE4_REPORT.md` §2/§3 — un test isolé par kind ne révèle pas les bugs d'interaction inter-kinds,
il faut passer par le vrai point d'entrée combiné) :

1. Le blocage `calculation_export.py:72-76` a été temporairement levé, **et** un gap complémentaire
   corrigé en local (voir §2.1 — sans cette seconde correction l'export est vide) : `kind_id=-1`
   traduit en `kind_id=None` avant l'appel à `Excel_writter` (c'est la seule valeur que la classe
   sait interpréter comme "tous les kinds", cf. `Excel_writter.py:19` `kind_id: int = None`).
2. Appel réel via `django.test.Client` sur `GET /api/v1/calculationexport?group_id=5&kind_id=-1`
   (middleware Django complet exécuté, y compris `CurrentUserMiddleware`/`SchemaCacheMiddleware`).
   Seuls l'authentification JWT (`CustomJWTAuthentication.authenticate`) et la vérification de
   groupe (`autorization.group`) ont été mockés (`unittest.mock.patch`) — aucune mutation de la
   base (le groupe test `bench_small`/`group_id=5` a un champ `emails` vide en base, cf.
   `PHASE0_BASELINE_REPORT.md`). Ce contournement porte uniquement sur le transport HTTP/auth, pas
   sur la logique métier auditée — même principe que `phase4_dump_group_calc.py`, qui appelle
   `calculateForce` directement sans passer par la vue HTTP.
3. Groupe utilisé : `bench_small` (`group_id=5`, 100 bâtiments synthétiques, cf.
   `PHASE0_BASELINE_REPORT.md` §1) — lecture seule, aucun calcul ni écriture déclenchés par un
   export.
4. Fichier obtenu : 1 556 308 octets, 38 feuilles. Inspecté avec `openpyxl`
   (`load_workbook(..., data_only=False)`, lecture des formules texte telles qu'écrites — pas de
   moteur de calcul Excel disponible dans cet environnement pour évaluer les formules
   numériquement ; l'analyse porte donc sur la structure et le texte des formules, pas sur leur
   résultat chiffré final).
5. En complément, `Excel_writter(kind_id=None, group_id=5, create_new=True)` a été appelé
   directement en Python (mêmes fichiers, sans HTTP) pour inspecter les mappings internes
   (`default_mapping`, `input_mapping`, `excel_simple_to_simplified`) cellule par cellule.

**Conclusion générale : le mode `kind_id=-1` n'est pas dans un état "presque bon avec une
incohérence à trancher" — il est structurellement cassé à plusieurs niveaux indépendants, dont
deux qui corrompent la quasi-totalité du fichier généré.** Le détail ci-dessous est classé par
sévérité, avec pour chaque point : fichier/ligne, comportement observé sur le fichier réel généré,
et statut de vérification.

## 2. Constats — classés par sévérité

### 2.1 [BLOQUANT, endpoint] `kind_id=-1` n'est jamais traduit en `kind_id=None`

- **Où** : `calculation_export.py:72-76` (blocage) et `:78-85` (appel `Excel_writter`, `kind_id=kind_id`
  passé tel quel).
- **Constat** : `Excel_writter.__init__` (`Excel_writter.py:19`, `kind_id: int = None`) ne traite
  "tous les kinds" que pour `kind_id is None` — `_load_inputs`/`_load_datas`/`_load_indicators`
  (`Excel_writter.py:124,141,159`) filtrent par `[["kind_id", "=", self.kind_id]]` dès que
  `kind_id is not None`, y compris pour `kind_id=-1` (qui ne matche aucune ligne, aucun kind n'a
  `kind_id=-1` en base). **Simplement retirer le blocage produirait donc un classeur quasi vide**
  (aucun input/data/indicator chargé), pas un export multi-kind. C'est ce que j'ai corrigé
  localement (`writer_kind_id = None if kind_id == -1 else kind_id`) pour pouvoir tester le
  comportement réellement voulu par `Excel_writter`/les writers.
- **Vérifié** : en observant le code (filtre sur `self.kind_id is not None`) et en confirmant que
  l'export ne devient non trivial qu'après cette traduction.

### 2.2 [CRITIQUE, corruption silencieuse] Les inputs de kinds différents à la même adresse s'écrasent — les formules lisent le mauvais champ

- **Où** : `inputs_writter.py:36-42` (`InputWritter.__init__`, construction de
  `self.excel_simple_to_simplified: Dict[str, str]`).
- **Mécanisme** : ce dict associe l'adresse brute d'origine d'un input (`excel_simple_name`, ex.
  `"sheet_Inputs!J2"`) à son `simplified_name`. Il est construit en itérant **tous les inputs de
  tous les kinds mélangés** (`self.inputs` = la liste combinée quand `kind_id=None`), sans aucune
  clé par kind — une simple affectation `self.excel_simple_to_simplified[excel_simple_name] =
  simplified` qui écrase silencieusement toute entrée précédente à la même adresse.
- **Pourquoi ça casse concrètement** : chaque kind a été défini à partir d'un classeur Excel
  d'origine distinct (9 classeurs historiques), et `excel_simple_name` encode juste "quelle
  colonne dans **ce** classeur" — ces adresses ne sont donc PAS globalement uniques entre kinds.
  Vérifié en base (table `inputs`, 335 lignes, 82 `excel_simple_name` distincts, **41 collisions
  entre kinds**, soit un input sur deux). Exemple mesuré concrètement : à l'adresse
  `sheet_Inputs!J2`, 9 champs totalement différents coexistent, un par kind :

  | kind_id | champ réel à `sheet_Inputs!J2` |
  |---|---|
  | 1 | `_longitude_` |
  | 2, 3 | `Consommations sur le réseau de froid urbain de l'année en cours` |
  | 5 | `COTATION Zone refuge` |
  | 6 | `Commentaires COTATION Matériaux second œuvre des murs des pièces exposées` |
  | 7 | `Présence de fissures` |
  | 8 | `Nombre d'occupants` |
  | 9 | `Contrôle espèces envahissantes` |

  Le dict ne peut garder qu'un seul gagnant (`excel_simple_to_simplified["sheet_Inputs!J2"] ==
  "nombredoccupants"`, le kind 8, sur ce run). Ce mapping est ensuite injecté tel quel dans
  `FormulaGenerator` par **chaque** writer (`update_mappings(self.excel_simple_to_simplified)`
  dans `datas_default_writter.py:61`, `datas_calculated_writter.py:31`,
  `indicators_writter.py:32`) et utilisé pour résoudre **toute** formule de **tous les kinds**.
- **Observé dans le fichier réel** : `sheet_Defaults_5!J2` (défaut du kind 5 pour "COTATION Zone
  refuge") et `sheet_Defaults_9!J2` (défaut du kind 9 pour "Contrôle espèces envahissantes")
  contiennent **tous les deux** une référence à `sheet_Inputs!CD2` :
  ```
  sheet_Defaults_5!J2 = =(IF((((sheet_Inputs!CD2))=((""))),(VLOOKUP(...)),(sheet_Inputs!CD2)))
  sheet_Defaults_9!J2 = =(IF((((sheet_Inputs!CD2))=((""))),("Non"),(sheet_Inputs!CD2)))
  ```
  Or `sheet_Inputs!CD2` est la colonne fusionnée de… `Nombre d'occupants` (kind 8) — vérifié via
  `w.input_mapping[8]`. Ni le kind 5 ni le kind 9 ne lisent leur propre champ
  (`w.input_mapping[5]["cotationzonerefuge"] == "sheet_Inputs!J2"`,
  `w.input_mapping[9]["contrleespcesenvahissantes"] == "sheet_Inputs!EW2"` — deux colonnes
  différentes, ni l'une ni l'autre n'est `CD2`).
- **Gravité** : c'est le bug le plus dangereux du lot car **silencieux** — la formule est
  syntaxiquement valide, pointe vers une vraie colonne remplie de vraies données, et calcule un
  résultat plausible mais faux, sans `#REF!` ni erreur visible. Contrairement à 2.3 ci-dessous,
  rien ne signale le problème à l'utilisateur qui ouvrirait le fichier.
- **Statut** : confirmé sur données réelles, à l'échelle (41/82 adresses input concernées).

### 2.3 [CRITIQUE, casse visible] Les références vers les feuilles "brutes" (non suffixées) ne se résolvent jamais en mode multi-kind

- **Où** : `formula_generator.py:34-51` (`add_mapping_category`, garde `single_kind`) et
  `:282-346` (`_replace_single_cell_reference`, résolution effective).
- **Mécanisme** : `add_mapping_category` reçoit des mappings `Dict[Tuple[kind_id, str], str]`
  (`data_mapping`, `default_mapping`, `calculated_mapping`, tous transmis d'un writer au suivant).
  Elle calcule `single_kind = len(kind_ids) <= 1` sur l'ensemble du mapping reçu, et **n'expose la
  clé "nue"** (`cell_mappings[simple_name] = value`, celle que la résolution sait effectivement
  chercher) **que si `single_kind` est vrai**. Sinon, seules des clés préfixées sont écrites
  (`kind_{kind_id}_{simple_name}`, `{category}_{simple_name}`, `str((kind_id, simple_name))`).
  Or `_replace_single_cell_reference` (`formula_generator.py:282-346`, seule fonction qui résout
  réellement une référence de cellule dans une formule) **ne tente jamais** l'une de ces formes
  préfixées — ses variantes de recherche (`result`, `.strip()`, `.replace('$','')`, et en option
  bas/haut de casse si pas de `!`) ne contiennent aucune tentative `kind_{...}_{...}` ni
  `{category}_{...}`. Il n'existe nulle part de notion de "kind actuellement en cours de
  génération" transmise à `_build_formula_from_ast`/`_replace_cell_references` pour construire une
  telle clé. **Ces clés préfixées sont donc écrites mais jamais lues : code mort pour la
  désambiguïsation inter-kind.**
- **Conséquence en mode multi-kind (`kind_id=None`)** : dès qu'un mapping combine plusieurs kinds
  (systématique dès que `kind_id=-1`), `single_kind` est faux **pour tous les kinds**, y compris
  ceux dont l'`excel_simple_name` n'entre en collision avec personne — la garde ne teste pas "est-ce
  que CE nom précis est ambigu", juste "est-ce que CE mapping contient plus d'un kind au total".
  Toute formule référençant une feuille "source" non suffixée (`sheet_Data`, `sheet_Validation`,
  `sheet_hidden` — les noms historiques utilisés tels quels dans les AST stockés en base) échoue à
  se résoudre et le texte brut non traduit est réinjecté tel quel dans la formule Excel, qui
  pointera vers une feuille absente du classeur (`#REF!` à l'ouverture).
- **Vérifié y compris hors collision** : `sheet_Data!CC4` est **unique au kind 1** en base (aucune
  autre ligne `datas`/`inputs` ne partage cette adresse, vérifié par requête) — la résolution
  échoue quand même :
  ```
  sheet_Defaults_1!A2 = =(IF((((sheet_Inputs!AP2))=((""))),(IF((((sheet_Data!CC4))=((""))),
                        (""),(sheet_Data!CC4))),(sheet_Inputs!AP2)))
  ```
  `sheet_Data` n'existe pas comme nom de feuille dans le classeur (seules `sheet_data_1`…
  `sheet_data_9` existent) — ceci prouve que la cause n'est pas (seulement) la collision de noms
  documentée par le to_do, mais la garde `single_kind` elle-même.
- **Mesuré sur l'ensemble du fichier** : 53 500 cellules-formule au total, **42 300 (79 %)**
  référencent au moins un nom de feuille absent du classeur.
- **Statut** : confirmé et quantifié sur le fichier réel généré.

### 2.4 [MAJEUR, contamination silencieuse] Métadonnées mélangées entre kinds qui partagent un même nom de feuille source

- **Où** : `datas_fixes_writter.py:19-21` (`self.metadata_by_sheet`, regroupement par
  `meta['sheet']` uniquement), `:44-47` (bornes `sheet_max_rows` calculées sur tout
  `metadata_by_sheet`, non filtré par kind) et `:78-83` (écriture de
  `self.metadata_by_sheet.get(original_sheet, [])`, non filtré par kind, dans la feuille
  `sheet_data_{kind_id}` du kind **en cours de traitement**).
- **Mécanisme** : la table `metadatas` porte une colonne `kind_id` (schéma dans
  `calculation_add.py:58-66`), mais `DatasFixedWritter` ne l'utilise jamais pour filtrer — le
  regroupement se fait uniquement par nom de feuille d'origine (`sheet_Data`,
  `sheet_Validation`…), qui est **partagé par construction** entre plusieurs kinds (même
  convention de nommage historique). Résultat : à chaque passage `_process_kind_id(kind_id)`
  (appelé une fois par kind, boucle `for k in self.kind_ids` à `datas_fixes_writter.py:29-30`),
  **toutes** les métadonnées de **tous** les kinds partageant ce nom de feuille sont réécrites dans
  la feuille de sortie du kind courant.
- **Vérifié en base** : la table `metadatas` (3149 lignes) confirme le partage de noms de feuille
  entre kinds : `sheet_Data` → kinds {1,2,3,4,5,6} ; `sheet_Validation` → {1,2,3,4,5,9} ;
  `sheet_hidden` → {2,3,4,5,6,8} ; `sheet_local_hidden` → {1,9}.
- **Observé dans le fichier réel** : les métadonnées `"Electricité"` / `"Gaz"` (labels d'un tableau
  de conversion d'énergie, `kind_id=2`, `sheet="sheet_Data"`, id 4598/4599 en base — donc
  spécifiques au kind 2 "Carbone") apparaissent physiquement dans **`sheet_data_1`** (feuille du
  kind 1 "Canicule") aux cellules `A172`/`B172`. Kind 1 n'a rien à voir avec cette table de
  conversion.
- **Gravité** : comme 2.2, silencieux — pas d'erreur Excel, juste des libellés/valeurs d'un autre
  kind qui s'invitent dans la feuille de données fixes. Dupliqué autant de fois qu'il y a de kinds
  partageant le nom de feuille (jusqu'à 6 copies identiques de la même métadonnée à travers le
  classeur).
- **Statut** : confirmé sur données réelles.

### 2.5 [MINEUR à ce stade, mais réel et déjà à la limite] Parenthésage systématique de `FormulaGenerator`

- **Où** : `formula_generator.py:63-187` (`_build_formula_from_ast`), commentaire explicite ligne
  66 ("Parenthésage systématique pour éviter les problèmes de priorité").
- **Constat** : chaque sous-expression est parenthésée à chaque niveau de récursion sans condition
  de nécessité — une simple comparaison `A=B` entre deux références de cellules devient
  `((A))=((B))` (3 niveaux de parenthèses redondantes autour de chaque opérande : une fois par la
  fonction appelante, une fois par le cas "feuille" de `_build_formula_from_ast`).
- **Mesuré sur le fichier réel** (multi-kind, bench_small, 53 500 formules) : longueur moyenne 241
  caractères, p99 = 1882, **maximum 8198 caractères** — juste au-dessus de la limite Excel de 8192
  caractères pour rester éditable dans l'interface (limite dure 32767, non approchée : 0 cellule
  au-delà). Les 2 cellules concernées (`sheet_Defaults_1!AJ100`/`AJ101`) sont sur le kind 1
  (Canicule), déjà identifié comme le kind le plus profond/coûteux (`PHASE0_BASELINE_REPORT.md`
  §3, 53,6 % du temps de calcul total). La formule est l'expansion d'une table de correspondance
  (VLOOKUP-like) en ~35 `IF`/`AND` imbriqués, chaque comparaison portant 3 niveaux de parenthèses
  inutiles.
- **Nuance** : ce mécanisme n'est pas spécifique à `kind_id=-1` — `FormulaGenerator` est le même
  en mode kind unique (production actuelle) — mais l'audit multi-kind est ce qui l'a fait
  apparaître concrètement à la limite. Le fichier testé ici ne contient que 100 bâtiments
  (`bench_small`) ; le nombre de lignes de données n'affecte pas la longueur de formule (les
  formules ne référencent pas d'autres lignes de la même feuille dans ce cas), donc ce chiffre
  n'est pas censé grossir avec plus de bâtiments — mais il n'y a pas de marge confortable non plus.
- **Statut** : confirmé et quantifié ; gravité réelle mais pas bloquante (contrairement à 2.2-2.4,
  aucune donnée n'est fausse ou perdue, juste un risque de dépassement de limite Excel).

### 2.6 [Signalé par le to_do, vérifié NON reproduit] Numérotation locale des colonnes dans `DatasDefaultWritter`

Le to_do soulevait une inquiétude sur `datas_default_writter.py:104-166` — une numérotation locale
des colonnes (`input_to_col`, propre à chaque `sheet_Defaults_{kind_id}`) potentiellement
incohérente avec la numérotation globale de `sheet_Inputs`. Vérifié directement sur
`Excel_writter.default_mapping` : les entrées `(5, "sheet_Validation!J2") →
"sheet_Defaults_5!J2"` et `(9, "sheet_Validation!J2") → "sheet_Defaults_9!J2"` sont bien
distinctes et cohérentes avec leur position d'écriture réelle dans le fichier — **ce point précis
n'est pas fautif** : la numérotation locale sert uniquement au positionnement dans la feuille de
sortie du kind courant (en-tête ligne 1 + formule dessous, même colonne), indépendante de la
numérotation de `sheet_Inputs`, et reste auto-cohérente. Le problème réel n'est pas *où* la
formule est écrite mais *ce qu'elle contient* (cf. 2.2/2.3 ci-dessus).

### 2.7 [Bug latent, réel mais non déclenché dans ce test] `ExcelElement.__hash__`/`__eq__` ignorent `kind_id`

- **Où** : `types.py:38-46`.
- **Constat** : l'égalité/hash d'un `ExcelElement` repose uniquement sur `excel_simple_name` — deux
  éléments de kinds différents mais de même adresse brute sont considérés identiques par tout
  dict/set Python. Confirmé qu'aucune collision `excel_simple_name` n'existe **au sein d'un même
  kind_id** (vérifié sur les 3 tables `inputs`/`datas`/`indicators`), donc le mode kind unique
  (production actuelle) n'est jamais affecté. En mode multi-kind, `datas_default_writter.py:23`
  (`self.default_to_input: Dict[ExcelElement, ExcelElement]`) est peuplé sans distinction de kind
  dans `_link_defaults_to_inputs` (`:40-58`) — une paire `(default, input)` d'un kind peut écraser
  celle d'un autre kind si leurs `excel_simple_name` respectifs coïncident (confirmé : 313/1709
  lignes `datas` colllisionnent entre kinds, dont des paires "default"-pattern réelles comme
  `sheet_Validation!J2` kinds {5,9}).
- **Testé concrètement sur la paire kind 5/9 `sheet_Validation!J2`** (choisie pour son excel_simple_name
  colllisionnant réel) : le pire cas (perte totale d'une colonne Defaults pour un kind) **ne s'est
  pas produit** ici — les deux kinds ont bien récupéré une entrée dans `default_mapping`, grâce au
  garde-fou accidentel `if input_elem in input_to_col` (`datas_default_writter.py:149`) qui, dans
  ce cas précis, retombe sur la bonne colonne du kind courant par coïncidence de nommage. Le
  mécanisme reste néanmoins fragile et pourrait, pour d'autres paires de kinds où le kind "perdant"
  n'a pas d'input de même nom que le kind "gagnant", supprimer silencieusement toute une colonne
  Defaults (formule + mapping absents, sans erreur). Non observé dans ce run, mais pas prouvé
  absent sur l'ensemble des ~300 collisions possibles — nécessiterait un balayage exhaustif si ce
  correctif est fait indépendamment du reste.
- **Statut** : mécanisme confirmé cassé en théorie et par le code ; impact concret sur ce run
  limité (masqué par 2.3 qui casse de toute façon la quasi-totalité des formules avant qu'on
  puisse juger de l'effet isolé de celui-ci).

## 3. Le réimport ne supporte pas du tout le mode multi-kind — pas un bug à corriger, une fonctionnalité absente

- **Point d'entrée réel unique** : `POST /v1/calculationadd` → `upload_excel`
  (`calculation_add.py:367-479`), routé dans `api/__init__.py:132` sous le nom **"Ajout d'une
  méthode de calcul"**. Aucune autre route de réimport n'existe (`api/__init__.py` grep exhaustif :
  `export`/`upload_excel`/`calculationadd` n'apparaissent que là).
- **Contrat de cet endpoint, tel qu'il existe aujourd'hui** :
  - un seul nom de feuille d'input (`input_sheet`, form param), un seul nom de feuille
    d'indicateurs (`indicator_sheet`) — `calculation_add.py:378-379,394-395` ;
  - un seul `kind_id` en sortie, dérivé du **nom du fichier uploadé**
    (`calculation_name = os.path.splitext(file.name)[0]...`, `:406-414`) — recherché ou créé dans
    la table `kind`, puis **toutes** les données lues (`ER.inputs`/`ER.datas`/`ER.indicators`,
    quelles que soient les feuilles d'où elles viennent une fois `extand_all()` lancé) sont
    sauvegardées sous cet unique `kind_id` (`_save_calculation_data`, `:95-134`) ;
  - `_cleanup_existing_data(kind_id)` (`:86-92`) supprime au préalable **toutes** les lignes
    existantes de ce `kind_id` dans `inputs`/`indicators`/`datas`/`metadatas` — destructif sur les
    tables globales de définition, pas sur les données d'un groupe.
- **Conséquence directe** : il n'existe aujourd'hui **aucun mécanisme** capable de lire un fichier
  exporté en `kind_id=-1` (feuilles suffixées `sheet_indicators_1`..`sheet_indicators_9`,
  `sheet_Defaults_1`..`sheet_Defaults_9`, etc.) et de le redistribuer correctement entre les 9
  `kind_id`. Réimporter un tel fichier via `/v1/calculationadd` tel quel obligerait à choisir **un
  seul** `input_sheet`/`indicator_sheet` (ex. `sheet_indicators_3`), et **tout** ce que
  `extand_all()` découvrirait en suivant les références (y compris, si les bugs 2.2/2.3 sont
  corrigés un jour, des cellules d'autres kinds référencées légitimement) serait rangé sous le
  `kind_id` du fichier uploadé — mélange global potentiel entre kinds au niveau des tables de
  définition elles-mêmes.
- Le README (`README_EXPORT.md` §"Réimport sélectif", voir §4 ci-dessous) documentait une intention
  cohérente avec cette contrainte : réimporter **un kind à la fois** en pointant
  `indicator_sheet`/`input_sheet` vers les feuilles du kind voulu — mais même cette version
  "diminuée" ne fonctionne pas telle quelle avec le code actuel : `upload_excel` ne prend que 2
  noms de feuille en paramètre (`input_sheet`, `indicator_sheet`), alors que le README répertorie 4
  feuilles distinctes par kind à faire correspondre (`data{kind_id}{kind_name}`,
  `data_calculated{kind_id}{kind_name}` en plus) — la découverte des feuilles de données fixes/
  calculées se fait uniquement par **suivi de référence** (`extand_all`/`get_unknown`), pas par nom
  de feuille passé en paramètre. Et le nom de feuille `sheet_Inputs`/`sheet_Ref` étant **partagé**
  entre tous les kinds côté écriture (une seule feuille fusionnée, pas suffixée), un réimport
  "kind par kind" y retrouverait les inputs fusionnés de tous les kinds, pas seulement ceux du kind
  visé — cohérent avec l'intention documentée ("mapping unifié"), mais à confirmer que
  `add_inputs`/`_get_buildings_to_recalculate` s'en accommodent sans dupliquer/écraser les colonnes
  des groupes pour des kinds non concernés par ce réimport précis. Non testé ici (nécessiterait un
  export corrigé pour être testé utilement, cf. §5).
- **Ce point relève explicitement du "Hors périmètre" du to_do** ("à confirmer avec l'utilisateur
  avant de modifier le côté import") — je m'arrête donc ici sans coder de solution, cf. §6.

## 4. `README_EXPORT.md` vs code — aucun des deux n'est une évolution de l'autre

Historique git complet du package et de la doc (`git log --follow`) :

| Commit | Date | Fichiers |
|---|---|---|
| `3fd5dc4` | 2026-07-02 | introduit **à la fois** `README_EXPORT.md` et tout le package `excel_writter/` (même commit, "Mise à jour du projet depuis l'assistant") |
| `65a96cb` | 2026-07-02 | 1 seule ligne changée dans `inputs_writter.py` (renommage de schéma `abcddev`→`pyabcd`, sans rapport avec la structure) |

Aucun autre commit ne touche ni le README ni le package depuis. Le README **n'a donc jamais
reflété une version antérieure du code qui aurait ensuite évolué** — les deux ont été introduits
simultanément et étaient déjà en désaccord dès ce commit initial (noms de feuilles différents
— `indicators{kind_id}{kind_name}` documenté vs `sheet_indicators_{kind_id}` codé —, une feuille
Defaults par kind absente de la doc mais présente dans le code, des sections entières sans
équivalent code : `Donnees_Completes_Tous_Kinds`, `Metadonnees_Detaillees`, ligne "Kinds: 1,2" de
traçabilité dans `sheet_Ref`, annotations de conflit de type `"float [CONFLIT: str]"`). Aucun des
deux ne peut donc être présumé "source de vérité" sur la seule base de l'historique — c'est une
divergence de conception dès l'origine, pas une dérive documentaire au fil du temps. Décision à
prendre avec l'utilisateur (cf. §6).

## 5. Note sur une citation du to_do (mineure, transparence)

Le to_do cite `PHASE4_REPORT.md` §2 comme source de l'exemple `isolationthermiquedesmurs`
(`'Aucune'` kind 1 / `'ITE'` kind 6). Vérification : cet exemple précis **n'apparaît pas** dans
`PHASE4_REPORT.md` (qui documente un exemple différent :
`facteurdmissiondurseaudechaleururbaindelanne...`, kinds 2/3) ni ailleurs dans le dépôt hors le
to_do lui-même. **La donnée sous-jacente est en revanche bien réelle et vérifiée directement en
base** : `inputs` (kind 1, `sheet_Inputs!AV2`, name="Isolation thermique des murs") et (kind 6,
`sheet_Inputs!L2`, même name) ; leurs formules "Validation" respectives
(`datas`, kind 1 `sheet_Validation!AV2` / kind 6 `sheet_validation!L2`) retombent bien sur des
valeurs fixes différentes en cas de champ vide : `"Aucune"` (kind 1, `sheet_Data!AV4`) vs `"ITE"`
(kind 6, `sheet_Data!L3`). Ce cas reste donc un bon scénario de test pour la Phase 3 (validation
bout en bout) — la citation de source est juste inexacte, pas la donnée.

## 6. Point d'étape — questions à trancher avant de coder

Conformément à la consigne, je m'arrête ici : aucun correctif n'a été appliqué. Deux niveaux de
décision distincts se posent, cf. message de synthèse envoyé en parallèle de ce rapport :

1. Faut-il corriger les bugs d'écriture (2.1-2.5) **avant** de statuer sur la stratégie de
   réimport (§3), sachant qu'un export corrigé mais non réimportable a une valeur déjà réelle
   (audit humain, traçabilité) mais ne couvre pas le besoin "cycle complet" du to_do ?
2. Quelle stratégie de réimport (§3) : réimport multi-kind en un seul appel (changement plus large,
   touchant `ExcelReader`/`ExcelParser`/`calculation_add.py`), réimport sélectif kind-par-kind en
   réutilisant `/v1/calculationadd` tel quel (plus proche de l'intention documentée dans le README,
   mais nécessite de vérifier le partage `sheet_Inputs`/`sheet_Ref`), ou autre ?
3. `README_EXPORT.md` (§4) : le réécrire pour refléter le code une fois corrigé, ou l'utiliser comme
   cahier des charges pour re-concevoir le code (feuilles `Donnees_Completes`, "Kinds:" de
   traçabilité, etc.) ?
