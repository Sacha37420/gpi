"""Transversalité : les résultats du Bilan thermique et de la Performance
réelle, nommés une fois pour toutes et projetés dans le parc comme valeurs
d'entrée des méthodes de calcul Excel.

Cadrage, décisions et risques : `to_dotransversalite.md` à la racine du dépôt.

Cinq modules, dont les deux premiers sont **purs** — ni Django, ni base, ni
réglage — précisément parce qu'ils portent les règles qu'il faut pouvoir
vérifier sans serveur :

- `catalogue.py`  — la liste des noms réservés : nom affiché, colonne, unité,
                    type, source, échelle, règle d'agrégation. **Source unique**
                    pour le refus à l'import, la projection, l'aide affichée
                    dans le formulaire et la documentation ;
- `agregation.py` — les six règles d'échelle (somme, max, min, moyenne, ratio
                    de sommes, pire cas textuel) et la couverture ;
- `extraction.py` — lit `tb_result` et les tables `rp_*`, rend des valeurs par
                    bâtiment. Aucune écriture (lot 3) ;
- `projection.py` — écrit `{groupe}inputs` par la porte, tient la provenance,
                    déclenche le recalcul ciblé (lot 3) ;
- `test_transversalite.py` — `SimpleTestCase`, enregistrés dans
                    `backend/run_pure_tests.py`.

**Un nom réservé n'est jamais une sortie, toujours une entrée.** Aucune méthode
de calcul ne peut le produire — ni comme indicateur (`{groupe}indicators`), ni
comme valeur par défaut (`{groupe}default`) ; toute méthode peut le lire, et la
valeur est posée par la projection, jamais saisie.

**Une ligne de `{groupe}inputs` est toujours une section.** L'échelle n'est donc
pas une propriété de la ligne mais de la **colonne** : le catalogue dit, pour
chaque nom, s'il porte la valeur du bâtiment ou celle du site. Une section
reçoit la valeur de son bâtiment (reprise à l'identique : le calcul thermique
est fait à l'échelle du bâtiment, et aucune clé de répartition n'existe), et
celle de son site dans une colonne de nom distinct.

**Vide ne veut pas dire zéro**, et c'est le piège central de ce module : dans le
compilateur SQL, `pyabcd.excel_to_float('')` rend `0.0` (contexte arithmétique).
Un bâtiment sans étude thermique serait donc lu « 0 kWh » et non « inconnu ».
D'où, dans le catalogue, les colonnes de couverture et de date, l'avertissement
inscrit dans l'aide de **chaque** entrée, et la règle tenue par `agregation` :
une absence rend `None`, jamais `0`.
"""
