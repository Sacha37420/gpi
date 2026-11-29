"""La cartographie, refondue autour d'objets — et la famille exposee au serveur MCP.

Les trois outils `map_*` (`map_status`, `map_chantier_construire`,
`map_chantier_executer`) passent par `chantier.py` de ce paquet. Le paquet est
lui-meme en deux couches, et ne pas les confondre evite d'aller chercher une
fonction au mauvais etage :

- **`aiw.mapping`** (ce niveau) — les objets qui portent leurs garanties
  (`Chantier`, `CarteGeree`, `CarteVecteur`, `CarteRaster`, `gardes/`…) et qui
  composent le socle sans le reecrire ;
- **`aiw.mapping.primitives`** — le socle reemploye tel quel : lecteurs,
  lignee, extent, raster, primitives d'operations. Aucune connaissance du
  serveur MCP, du portail de validation ni du `Runtime` : il recoit des
  chemins deja rendus par un gardien, exactement comme `aiw/analysis/`.

**Les deux roles a ne pas confondre** dans cette couche-ci, parce que tout le reste en decoule :

- `CarteGeree` (`carte_geree.py`) **possede** une couche sans la charger. Elle
  la mesure, la decoupe si elle est lourde, ecrit ses sous-cartes dans le
  dossier de travail, et decide a chaque pas de ce qui entre en memoire. C'est
  le seul objet qui construise une `CarteVecteur` ;
- `CarteVecteur` (`carte_vecteur.py`) est une couche **deja chargee**. Sa
  construction est verrouillee, et le verrou n'est pas une precaution de
  style : qui peut en batir une peut charger un fichier entier sans que
  personne ait mesure sa taille, ce qui est exactement le defaut que cette
  refonte ferme.

Les trois familles d'operations — `operations_unaires`, `operations_naires`,
`operations_attributaires` — recoivent le gestionnaire **et** le morceau du
pas, declarent leur portee, et ne decident jamais de charger quoi que ce soit.

Reference normative : `to_do/to_do_map/to_do_map_refonte.md`. La synthese des
sept dossiers d'analyse et les arbitrages tranches par l'utilisateur vivent
dans `to_do/to_do_map/synthese_dossiers_analyse.md`.
"""

from __future__ import annotations
