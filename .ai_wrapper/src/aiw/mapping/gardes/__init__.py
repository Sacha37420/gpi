"""Les quatre gardes du to_do §2.2 — infrastructure, pas traitement.

Chaque garde est un **verificateur reutilisable**, pas un test isole : les
quatre modules de ce paquet exposent des fonctions pures que
`tests/test_mapping_refonte_gardes.py` exerce, aujourd'hui sur des fixtures
fabriquees (aucun outil ni aucune classe `Carte` reelle n'existe encore au
lot 0), et que les lots suivants exerceront sur le code reel a mesure qu'il
s'ecrit.

- `schema` — garde n1 : introspection des schemas MCP.
- `hierarchie` — garde n2 : introspection de la hierarchie de classes.
- `chemins` — garde n3 : aucun chemin sans gardien, aucun travail dans le
  projet.
- `empreinte` — garde n4 : le graphe execute est celui qui a ete affiche.
"""

from __future__ import annotations
