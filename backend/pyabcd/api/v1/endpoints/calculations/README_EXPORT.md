# Export Excel des données calculées — Documentation technique

> Réécrit le 2026-08-04 pour refléter fidèlement le code actuel après audit et correctifs — voir
> `.doc/documentation_technique/historique/EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md` (analyse détaillée, écarts constatés
> avec l'ancienne version de ce document) et `EXCEL_EXPORT_AUDIT_PHASE2_REPORT.md` (correctifs et
> validation). L'ancienne version de ce fichier décrivait une conception (feuilles
> `Donnees_Completes`/`Metadonnees_Detaillees`, noms `indicators{kind_id}{kind_name}`, ligne de
> traçabilité "Kinds: 1,2"…) qui n'a jamais correspondu au code livré — l'historique git montre que
> les deux ont divergé dès le tout premier commit (2026-07-02), sans lien d'évolution entre eux.

## Vue d'ensemble

Cette fonctionnalité exporte les données d'un groupe de bâtiments et d'un ou plusieurs types de
calcul (`kind`) vers un classeur Excel : les valeurs d'entrée (`inputs`) du groupe, et les formules
Excel reproduisant le calcul (valeurs par défaut, données intermédiaires, indicateurs) telles
qu'un tableur peut les recalculer lui-même.

- **Point d'entrée** : `GET /v1/calculationexport?kind_id={kind_id}&group_id={group_id}`
  (`calculation_export.py`, vue `export_excel`).
- **Moteur** : `Excel_writter` (`excel_writter/Excel_writter.py`) et son package de writers
  spécialisés (`excel_writter/inputs/`, `excel_writter/datas/`, `excel_writter/Indicators/`).
- **Deux modes**, au comportement très différent — voir §"Modes d'export" ci-dessous.

## Modes d'export

### Mode kind spécifique (`kind_id` > 0) — fonctionnel, utilisé en production

`Excel_writter(kind_id=<entier>, ...)` ne charge que les `inputs`/`datas`/`indicators` de ce
`kind_id`. Feuilles produites (noms non suffixés) :

| Feuille | Contenu |
|---|---|
| `sheet_Ref` | Ligne 1 : noms d'input. Ligne 2 : types réunis. Ligne 3 : aides réunies. |
| `sheet_Inputs` | Ligne 1 : noms d'input. Lignes suivantes : une ligne par bâtiment du groupe (valeurs réelles de `{tablename}inputs`). |
| `sheet_data` | Données fixes (constantes, indépendantes des inputs) et métadonnées d'affichage (labels, en-têtes de tableaux de correspondance), positionnées comme dans le classeur Excel d'origine du kind. |
| `sheet_Defaults` | Une colonne par input ayant une formule de valeur par défaut ("Validation" dans les données d'origine) ; ligne 1 = en-tête, une ligne par bâtiment en dessous, formule Excel calculant le défaut à partir de `sheet_Inputs`/`sheet_data`. |
| `sheet_hidden` | Données calculées non-défaut (intermédiaires de calcul), même structure. |
| `sheet_indicators` | Indicateurs finaux, même structure. |

C'est le mode utilisé par le frontend en production.

### Mode tous les kinds (`kind_id = -1`) — **bloqué côté API, non réimportable**

`Excel_writter(kind_id=None, ...)` charge tous les kinds ensemble. **Ce mode est actuellement
refusé par l'API** (`calculation_export.py:72-76` renvoie une erreur 400) — il n'a jamais été
activé en production. Le moteur d'écriture (`Excel_writter` et ses writers) sait produire un
classeur multi-kind structurellement correct (validé, cf. `EXCEL_EXPORT_AUDIT_PHASE2_REPORT.md`),
mais deux limites restent volontairement non levées :

1. **`calculation_export.py` ne traduit pas `kind_id=-1` en `kind_id=None`** avant d'appeler
   `Excel_writter` — lever seulement le blocage produirait un classeur vide. À corriger avant toute
   réactivation.
2. **Aucun mécanisme de réimport n'existe pour ce mode.** Le seul point d'entrée de réimport,
   `POST /v1/calculationadd` (`calculation_add.py`, vue `upload_excel`), est conçu pour un seul
   `kind_id` par appel (un seul `input_sheet`, un seul `indicator_sheet`, un `kind_id` unique
   dérivé du nom du fichier uploadé) — il ne sait pas répartir un classeur multi-kind entre
   plusieurs `kind_id`. Voir `EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md` §3 pour le détail.

Si ce mode est un jour réactivé, feuilles produites (noms suffixés par `kind_id`, une feuille par
kind pour chaque catégorie, sauf inputs/référence mutualisés) :

| Feuille | Contenu |
|---|---|
| `sheet_Ref` | **Unique, mutualisée entre tous les kinds** — un input partagé (même nom simplifié) par plusieurs kinds n'apparaît qu'une fois. |
| `sheet_Inputs` | **Unique, mutualisée** — mêmes règles. |
| `sheet_data_{kind_id}` | Données fixes + métadonnées de CE kind uniquement. |
| `sheet_Defaults_{kind_id}` | Valeurs par défaut de CE kind. **Une feuille distincte par kind est nécessaire** : deux kinds peuvent avoir une formule de valeur par défaut différente pour un input de même nom (ex. `isolationthermiquedesmurs` : `"Aucune"` pour le kind 1, `"ITE"` pour le kind 6 — vérifié en base). |
| `sheet_hidden_{kind_id}` | Données calculées non-défaut de CE kind. |
| `sheet_indicators_{kind_id}` | Indicateurs de CE kind. |

La mutualisation de `sheet_Inputs`/`sheet_Ref` est délibérée (éviter les doublons d'un même input
partagé par plusieurs kinds), mais implique que le réimport — s'il est construit un jour — devra
tenir compte du fait qu'une seule feuille d'inputs référence plusieurs `kind_id` à la fois.

## Génération des formules (`FormulaGenerator`)

`excel_writter/formula_generator.py` convertit un AST JSON (`{"function": ..., "arguments": [...]}`)
en texte de formule Excel. **Même format d'AST que le compilateur SQL**
(`sql_compiler/expression_compiler.py`, cf. `to_do_calculate.md`) — les deux moteurs partagent la
même structure récursive, générée/stockée par le même chemin d'origine (`datas`/`indicators` en
base).

- Résolution de cellule qualifiée par `kind_id` : en mode multi-kind, une même adresse brute
  (`excel_simple_name`) peut désigner des champs différents selon le kind (chaque kind vient d'un
  classeur Excel d'origine distinct qui réutilise les mêmes adresses) — la résolution tente
  d'abord une clé qualifiée par kind avant de retomber sur la clé nue (mode kind unique, ou nom
  réellement partagé entre kinds).
- Parenthésage minimal : chaque nœud ne parenthèse que ce qui est nécessaire à sa propre priorité
  d'opérateur (voir commentaire de `_build_formula_from_ast`) — évite les formules
  disproportionnées sur les calculs profondément imbriqués (tables de correspondance
  `VLOOKUP`-like exprimées en `IF`/`AND` chaînés, cf. kind Canicule).

## Métadonnées (table `metadatas`)

Cellules d'affichage constantes (labels, en-têtes, valeurs orphelines — pas des `datas`, pas de
formule) capturées à l'import (`calculation_add.py::_save_metadata`) avec leur `kind_id`, leur
feuille et position d'origine. Réintégrées à l'export dans `sheet_data`/`sheet_data_{kind_id}`, à
la position relative correspondante. En mode multi-kind, le regroupement se fait par
`(kind_id, feuille)`, jamais par le seul nom de feuille — plusieurs kinds partagent le même nom de
feuille d'origine (ex. `sheet_Data` utilisé par 6 des 9 kinds) sans que leurs métadonnées ne se
mélangent.

## Réimport (`POST /v1/calculationadd`)

Fonctionne uniquement pour un export **kind spécifique** (`kind_id` > 0) réexporté puis modifié :
```
POST /v1/calculationadd
- file: le classeur .xlsx
- input_sheet: "sheet_Inputs"
- indicator_sheet: "sheet_indicators"
- header_rows: 1
```
`ExcelReader` (`ExcelReader.py`) lit `input_sheet`/`indicator_sheet`, puis suit les références des
formules de proche en proche (`extand_all`) pour découvrir `sheet_Ref`/`sheet_data`/`sheet_hidden`
sans que leurs noms soient passés en paramètre. Tout ce qui est découvert est réécrit sous **un
seul** `kind_id` (dérivé du nom du fichier uploadé, table `kind`) — voir `calculation_add.py`. Ce
mécanisme ne sait pas et n'est pas censé traiter un classeur multi-kind.

## Historique

- `.doc/documentation_technique/historique/EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md` — analyse détaillée du mode
  `kind_id=-1` (méthode, constats, écarts avec l'ancienne version de ce document).
- `.doc/documentation_technique/historique/EXCEL_EXPORT_AUDIT_PHASE2_REPORT.md` — correctifs appliqués à
  `excel_writter/` et validation sur export réel.
