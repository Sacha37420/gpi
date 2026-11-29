"""Module « Bilan thermique » : simulation thermique d'un bâtiment du parc.

Le cœur de calcul (`solver`, `building_solver`, `shadow`, `geometry`) est repris
du dépôt `bilan-thermique` et ne dépend pas de Django ; `building_solver` y est
étendu au lot 5, et `simulation` (lot 5, sans Django lui aussi) en fait le
calcul d'une étude : deux passes, intégrales, flux par triangle. Le reste
(`jobs`, `cleanup`) fait le lien avec les modèles `Thermal*` de pyabcd.
"""
