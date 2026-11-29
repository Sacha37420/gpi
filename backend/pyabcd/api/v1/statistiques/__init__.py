# -*- coding: utf-8 -*-
"""Le calcul statistique du parc, **pur** : ni base, ni réseau, ni Django.

Même parti que `display/` : ce qui décide de ce qu'est « mauvais », de ce qu'est
« incomplet » et de qui sont « les pires » se vérifie sans PostgreSQL, et c'est
`run_pure_tests.py` qui l'exerce.

Les endpoints — `endpoints/statistics/` — lisent la base, appellent ces
fonctions, et rendent le résultat. Ils ne recalculent rien de ce qui est ici.
"""
