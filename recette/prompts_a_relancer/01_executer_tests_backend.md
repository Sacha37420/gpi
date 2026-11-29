# Prompt à relancer — exécuter les tests backend écrits

## Pourquoi ce prompt existe

10 fichiers de test ont été écrits (Lot A du plan, voir `recette/PLAN_TESTS.md`)
mais **jamais exécutés** : lancer une commande (`python test_x.py`) passe par
`command_run`, qui ouvre une fenêtre de validation sur la machine — non
disponible pendant la session où ils ont été écrits.

## Ce qu'il faut faire

Exécuter chacun des fichiers suivants et rapporter les échecs éventuels
(chaque script affiche `❌ N échec(s)` + liste, ou `✅ Toutes les vérifications
sont passées`, et sort avec un code de sortie non nul en cas d'échec) :

```
backend/pyabcd/api/v1/Utils/test_utils.py
backend/pyabcd/api/v1/Excel/test_excel_parser.py
backend/pyabcd/api/v1/Excel/test_excel_calculator.py
backend/pyabcd/api/v1/Excel/sql_compiler/test_expression_compiler.py
backend/pyabcd/api/v1/Excel/sql_compiler/test_kind_compiler.py
backend/pyabcd/api/v1/Excel/excel_writter/test_excel_writter_pure.py
backend/pyabcd/api/v1/IPMVP/test_ipmvp.py
backend/pyabcd/api/v1/test_batiments_pure.py
backend/pyabcd/api/v1/endpoints/buildings/test_buildings_pure.py
backend/pyabcd/api/v1/endpoints/maps/test_maps_pure.py
backend/pyabcd/api/v1/endpoints/mistral/test_mistral_pure.py
backend/pyabcd/api/v1/endpoints/values/test_value_resume.py
backend/pyabcd/api/v1/endpoints/async_dispatch/test_async_dispatch_pure.py
backend/pyabcd/api/v1/endpoints/real_performances/test_rp_degree_hours.py
backend/pyabcd/api/v1/endpoints/real_performances/test_rp_analysis_run.py
```

Plus les 2 déjà existants avant cette session (à exécuter aussi, pour
référence) :
```
backend/pyabcd/api/v1/Excel/sql_compiler/test_sql_compiler.py   # nécessite une vraie connexion Postgres avec les fonctions pyabcd.excel_* installées
backend/pyabcd/api/v1/Excel/test_formula_tree_builder.py
```

## Comment

- Depuis un terminal ayant l'environnement Python du backend (venv avec
  Django/DRF installés — `pip install -r backend/requirements.txt` si besoin) :
  `cd backend && python pyabcd/api/v1/Utils/test_utils.py`, etc., un par un ou
  via une petite boucle shell.
- Si tu (l'agent relancé) exécutes via `command_run` de la passerelle `aiw` :
  chaque appel `python3 <fichier>` demandera une validation individuelle (la
  validation d'un interpréteur ne se mémorise jamais, voir CLAUDE.md) —
  attends-toi à autant de fenêtres que de fichiers.
- Un test dont le module cible importe Django (`DJANGO_SETTINGS_MODULE` +
  `django.setup()` dans le fichier de test) nécessite que
  `pip install -e ".ai_wrapper[dev]"`-style install soit fait pour le backend
  (`pip install -r backend/requirements.txt`) — sans ça, `ModuleNotFoundError:
  django` (déjà rencontré une fois pendant la session précédente).
- Le test `test_async_dispatch_pure.py` contient une fonction explicitement
  documentée comme test d'intégration légère (passe par `task_store` avec une
  vraie DB) : elle échoue proprement par timeout de polling si aucune
  Postgres n'est joignable — ce n'est pas un bug du test, c'est attendu tant
  que le Lot B (ci-dessous) n'est pas mis en place.

## À rapporter

Pour chaque fichier : succès/échec, et le détail exact de chaque échec (le
script les liste déjà). Mettre à jour `recette/PLAN_TESTS.md` avec un ✅
d'exécution réelle (distinct du ✅ d'écriture déjà présent) une fois validé.
