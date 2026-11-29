# Historique de conception

Rapports de chantier rédigés pendant le développement, conservés parce que le code y
renvoie : ils expliquent **pourquoi** le moteur de calcul SQL et l'export Excel sont
faits ainsi, et quels bugs ont été trouvés en chemin. Ils décrivent l'état du code à
leur date et ne sont plus tenus à jour. Pour l'état actuel, lisez le code et les
documents numérotés du dossier parent.

Ces fichiers vivaient dans `backend/pyabcd/scripts/` jusqu'au 2026-11-26. Ils en sont
sortis pour ne plus être copiés dans l'image de l'API. Un commentaire de code qui cite
l'un d'eux par son seul nom (`cf. PHASE2_REPORT.md`) renvoie ici.

## Moteur de calcul SQL (`api/v1/Excel/sql_compiler/`)

| Rapport | Objet |
|---|---|
| [PHASE0_BASELINE_REPORT.md](PHASE0_BASELINE_REPORT.md) | Mesures de référence et jeu de données « golden » avant tout changement |
| [PHASE1_REPORT.md](PHASE1_REPORT.md) | Gains rapides indépendants du moteur de formules |
| [PHASE2_REPORT.md](PHASE2_REPORT.md) | Compilateur AST JSON → SQL, bibliothèque `excel_sql_functions.sql` |
| [PHASE3_REPORT.md](PHASE3_REPORT.md) | Validation de parité (1 254 600 comparaisons) et bascule progressive |
| [PHASE4_REPORT.md](PHASE4_REPORT.md) | Bascule par défaut de tous les kinds sur le moteur SQL (2026-08-04) |

## Export et réimport Excel (`api/v1/Excel/excel_writter/`)

| Rapport | Objet |
|---|---|
| [EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md) | Analyse de l'export multi-kind (`kind_id = -1`), constats classés par sévérité |
| [EXCEL_EXPORT_AUDIT_PHASE2_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE2_REPORT.md) | Correctifs de l'écriture multi-kind et validation |
| [EXCEL_EXPORT_AUDIT_PHASE3_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE3_REPORT.md) | Cycle export → réimport par kind : bugs A et B |
| [EXCEL_EXPORT_AUDIT_PHASE4_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE4_REPORT.md) | Correctifs A et B ; découverte du bug C |
| [EXCEL_EXPORT_AUDIT_PHASE5_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE5_REPORT.md) | Cause racine du bug C (ordre d'écriture des indicateurs) |
| [EXCEL_EXPORT_AUDIT_PHASE6_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE6_REPORT.md) | Détail des erreurs de réimport |
| [EXCEL_EXPORT_AUDIT_PHASE7_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE7_REPORT.md) | Opérateur `^`, `AVERAGE`, `ABS` |
| [EXCEL_EXPORT_AUDIT_PHASE8_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE8_REPORT.md) | Chaîne formulaire offline → réimport JSON |
| [EXCEL_EXPORT_AUDIT_PHASE9_REPORT.md](EXCEL_EXPORT_AUDIT_PHASE9_REPORT.md) | Fonction `RSQ` ; vérification des bâtiments potentiels (`_POT`) |

Les rapports citent des fichiers `to_do_*.md` de pilotage qui ne sont plus dans le
dépôt : ces renvois sont historiques.
