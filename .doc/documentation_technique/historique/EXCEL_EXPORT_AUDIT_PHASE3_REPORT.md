# Audit export Excel — Phase 3 : validation du cycle export → réimport hors kind_id=-1

**Statut : deux bugs réels trouvés, non corrigés, à trancher avec l'utilisateur.** Réf. demande du
2026-08-04 : "traiter le cas du réimport en dehors du kind_id=-1 [...] vérifier qu'en dehors de ce
cas le réimport devrait fonctionner". Fait suite à `EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md`/
`PHASE2_REPORT.md` (qui portaient sur `kind_id=-1`, non concerné ici).

## Méthode

Pour chaque kind 1 à 9, sur `bench_small` (`group_id=5`) : export réel (`Excel_writter(kind_id=k,
group_id=5)`, chemin de production actuel), réimport via le **vrai point d'entrée**
`POST /v1/calculationadd` (`upload_excel`, `django.test.Client`, authentification JWT mockée, sous
un `kind_id` **temporaire** dédié pour ne jamais toucher les définitions réelles), puis recalcul
des indicateurs avec `ExcelCalculator` (le moteur historique, toujours utilisé par
import/export — cf. `PHASE4_REPORT.md` de `to_do_calculate.md`) une fois avec les définitions
**originales** du kind, une fois avec les définitions **réimportées**, sur le même bâtiment réel —
comparaison valeur par valeur (tolérance 1e-9), par **nom** d'indicateur (les `excel_simple_name`
changent nécessairement au réimport). Toute l'opération DB (y compris l'éventuel `ALTER TABLE` de
`_get_buildings_to_recalculate`) est exécutée dans une transaction annulée à la fin — aucune
écriture persistée, aucune donnée réelle touchée.

## Résultat par kind

| Kind | Parsing (`ExcelReader.extand_all`) | Indicateurs OK | Constat |
|---|---|---|---|
| 1 (Canicule) | **Échoue** (exception) | — | Bug A ci-dessous |
| 2 (Carbone) | OK | 4/4 identiques | — |
| 3 (Consommations) | OK | 4/4 identiques | — |
| 4 (Fortes pluies) | OK | 5/6 identiques | Bug B ci-dessous |
| 5 (Inondation débordement) | OK | 8/8 identiques | — |
| 6 (Inondation ruissellement) | OK | 6/6 identiques | — |
| 7 (RGA) | OK | 12/12 identiques | — |
| 8 (Administrative) | OK | 0/1 identique | Bug B ci-dessous |
| 9 (Biodiversité) | OK | 6/6 identiques | — |

**6 kinds sur 9 (2, 3, 5, 6, 7, 9) réimportent parfaitement** — aucune divergence de valeur, aucun
indicateur perdu ou apparu. Pour ces kinds, le réimport fonctionne comme attendu.

**2 bugs réels trouvés sur les 3 kinds restants**, tous deux dans du code non modifié par les
Phases 1-2 (donc pré-existants, pas des régressions introduites par les correctifs kind_id=-1) :

## Bug A — `ExcelSimplifier.py:27` : `NameError`, bloque totalement le réimport du kind 1

```python
def simplify_arg(self):
    for x in self.trees :
        if isinstance(self.trees[x],str) :
            ref = self.type_reference(self.trees[x])
            if ref=="locale" :
                self.trees[x]=sheet_name+"!"+self.trees[x].replace("$","")  # sheet_name jamais défini
```

`sheet_name` n'est défini nulle part dans `simplify_arg` (seulement comme paramètre d'une méthode
différente, `_simplify_arg`, ligne 32). Déclenché quand une formule racine (une entrée entière de
`self.trees`, pas un sous-argument) se réduit à une référence **locale sans préfixe de feuille**
(ex. une plage `A25:C33` sans `nom_feuille!` devant). Reproduit concrètement sur le kind 1 : la
cellule `sheet_data!D115` contient `=A25:C33` (repérage d'une table de correspondance nommée,
`sheet_data!A115="/VAR_main_5"`) — le seul cas sur les 9 kinds où ce motif apparaît.

**Réimport de kind_id=1 impossible tel quel aujourd'hui, y compris via l'interface de production
actuelle** (rien à voir avec `kind_id=-1`). Le correctif est mécanique et sans ambiguïté :
utiliser `x.split("!")[0]` comme feuille courante, exactement le motif déjà utilisé une ligne plus
bas pour la branche `dict` (`self._simplify_arg(self.trees[x]["arguments"],x.split("!")[0])`).
**Non appliqué** — `ExcelSimplifier.py` fait partie des fichiers que `to_do_excel_export.md`
demandait explicitement de ne pas modifier sans confirmation.

## Bug B — corruption silencieuse des plages larges à l'export (pré-existant, PAS lié à kind_id=-1)

Reproduit sur kind 4 et kind 8, confirmé sur l'export lui-même (avant même le réimport) :

**Kind 8** — formule indicateur originale : `SUM(sheet_hidden!A2:L2)` (12 cellules, A à L).
Formule réellement écrite dans le fichier exporté (`sheet_indicators!A2`) :
```
=(4-(3*(SUM(sheet_hidden!E2:C2)/12)))
```
`sheet_hidden!E2:C2` — un ordre **inversé** et surtout **3 cellules au lieu de 12**. Résultat :
indicateur non calculable au réimport (`not_calculated`, dépendance manquante) ; recalcul direct
sur le fichier exporté donnerait de toute façon une valeur fausse (somme sur 3 cellules au lieu de
12, y compris dans Excel lui-même — ce n'est pas un problème de réimport, le fichier exporté est
déjà faux).

**Kind 4** — formule originale : `... + SUM(sheet_hidden!I2:L2) ...` (4 cellules, I à L). Exportée
en `... + SUM(sheet_hidden!C2:G2) ...` (5 cellules, C à G). Résultat : valeur divergente
(`COTATION Complétude des données fortes pluies` : original `1.3333...`, réimporté `0.9166...`).

**Cause racine** (`formula_generator.py::_replace_cell_references`, non modifié par les Phases
1-2) : pour une plage `Sheet!A2:L2`, le code résout **indépendamment** la cellule de début (`A2`)
et la cellule de fin (`L2`) vers leurs nouvelles positions dans le classeur exporté, puis
reconstruit une plage "tout ce qu'il y a entre les deux nouvelles positions". Cette reconstruction
suppose implicitement que les 12 cellules d'origine (A à L) occupent des colonnes **contiguës et
dans le même ordre relatif** dans la feuille de sortie. Or l'attribution des colonnes de sortie
(`DatasCalculatedWritter._process_by_kind_id`, `col = 1; for data in datas_by_kind[kind_id]: ...`)
suit l'ordre des lignes retournées par la base, sans rapport avec les regroupements en plage des
formules qui les référencent — rien ne garantit la contiguïté, et le cas ne se produit que quand
une formule référence une plage large (≥ 3-4 cellules) plutôt que des cellules individuelles.

**Portée : bug de production actuel, indépendant de `kind_id=-1`.** Concerne potentiellement
n'importe quel kind dont une formule (indicateur, default, ou donnée calculée) référence une plage
Excel de plusieurs cellules — pas seulement au réimport, l'export lui-même produit déjà un
fichier `.xlsx` avec une formule fausse, ouvrable et calculable dans Excel, silencieusement
incorrecte. 2 des 9 kinds actuels confirmés touchés (4 et 8) sur ce seul test ; les 6 autres
(2,3,5,6,7,9) n'ont pas révélé le problème sur ce test — soit ils n'ont pas de plage large dans une
formule d'indicateur, soit leur ordre de colonnes est resté contigu par coïncidence pour ce cas
précis (pas vérifié exhaustivement sur toutes leurs `datas`/`indicators`, seulement sur les
indicateurs finaux comparés).

**Piste de correctif (non appliquée)** : au lieu de reconstruire une syntaxe de plage Excel
`Sheet!A2:L2` en résolvant seulement les deux bornes, développer la plage en cellules individuelles
au moment de la génération de formule et résoudre chacune séparément (ex.
`SUM(Sheet!A2,Sheet!B2,...,Sheet!L2)`) — même principe que le correctif déjà validé côté
compilateur SQL pour un problème analogue (`sql_compiler/expression_compiler.py::_expand_range_leaves`,
cf. `to_do_calculate.md` Phase 2). Nécessite une utilitaire de type `range_to_cells` déjà présent
ailleurs dans le code (`ExcelReader.range_to_cells`, `sql_compiler`) à adapter côté écriture.

## Ce qui n'a pas été fait

Ni le Bug A ni le Bug B n'ont été corrigés — les deux touchent des fichiers hors du périmètre
initial de l'audit `kind_id=-1` (`ExcelSimplifier.py` explicitement signalé comme à confirmer avant
modification par `to_do_excel_export.md` ; `formula_generator.py::_replace_cell_references` est un
bug de production pré-existant qui déborde largement le sujet initial). Aucune modification de
code dans cette phase — uniquement des scripts de test jetables (transaction annulée, rien de
persisté).
