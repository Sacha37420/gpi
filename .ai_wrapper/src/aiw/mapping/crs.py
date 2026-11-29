"""`CodeEPSG` : le type qui rend l'interdit n°2 structurel (to_do §3.2).

« Un CodeEPSG qui ne se construit que depuis une lecture ou une déclaration
d'utilisateur rend l'interdit n°2 structurel. » Ce module ne réimplémente
aucune logique de validation : il enveloppe `aiw.mapping.crs`, qui lit déjà
la base EPSG de `pyproj` plutôt que de rien réciter de mémoire — c'est ce
module-là, réel et déjà correct, que le dossier B recommandait de réemployer
tel quel.

Trois origines, jamais une quatrième :

- `lecture` — un code lu dans un fichier réel (`.prj`, l'en-tête d'un GeoTIFF).
- `travail` — le CRS de travail de l'exécution, déjà validé par
  `working_crs_details()` (projeté, en mètres) : ni lu dans ce fichier-ci, ni
  une déclaration fraîche de l'agent pour cet appel précis.
- `utilisateur` — une déclaration explicite, faite parce que le fichier ne
  disait rien.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import MappingError
from .primitives import crs as _crs_reel

ORIGINES_CODE_EPSG: tuple[str, ...] = ("lecture", "travail", "utilisateur")

_HINT = (
    "Un code EPSG ne s'ecrit jamais de memoire : CodeEPSG.depuis_lecture() pour un code lu "
    "dans un fichier, CodeEPSG.travail() pour le CRS de l'execution, CodeEPSG.declare() pour "
    "une declaration explicite de l'utilisateur."
)


@dataclass(frozen=True, eq=False)
class CodeEPSG:
    """Un code EPSG, avec l'origine dont il se réclame. Toujours les deux.

    `CodeEPSG("EPSG:2154")` seul échoue par construction (`TypeError` :
    `origine` n'a pas de valeur par défaut) — c'est le critère de livraison du
    dossier B (synthèse, garde G.3). Les trois constructeurs nommés
    (`depuis_lecture`, `travail`, `declare`) sont le chemin normal ; rien
    n'empêche formellement `CodeEPSG(code=..., origine=...)` en direct, mais
    la garde n°1 (schéma MCP) refuse déjà qu'un outil expose un paramètre qui
    permettrait de le faire depuis l'extérieur.
    """

    code: str
    origine: str

    def __post_init__(self) -> None:
        normalise = _crs_reel.normalize_code(self.code, quoi="Le code EPSG")
        object.__setattr__(self, "code", normalise)
        if self.origine not in ORIGINES_CODE_EPSG:
            raise MappingError(
                f"Origine de CodeEPSG inconnue : {self.origine!r}. Attendu : "
                f"{', '.join(ORIGINES_CODE_EPSG)}.",
                hint=_HINT,
            )

    @classmethod
    def depuis_lecture(cls, code: str) -> CodeEPSG:
        """Un code lu dans un fichier réel (`.prj`, en-tête GeoTIFF, flux distant)."""
        return cls(code=code, origine="lecture")

    @classmethod
    def travail(cls, code: str) -> CodeEPSG:
        """Le CRS de travail de l'exécution — déjà validé ailleurs (projeté, en mètres)."""
        return cls(code=code, origine="travail")

    @classmethod
    def declare(cls, code: str) -> CodeEPSG:
        """Une déclaration explicite de l'utilisateur, faite parce que rien ne se lisait."""
        return cls(code=code, origine="utilisateur")

    def details(self) -> dict[str, object]:
        """Ce que la base EPSG de `pyproj` dit de ce code : nom, unité, domaine."""
        return _crs_reel.crs_details(self.code)

    def __str__(self) -> str:
        return self.code

    def __eq__(self, autre: object) -> bool:
        """Égalité par la **valeur du code seul**, `origine` exclue.

        Deux couches dans le même EPSG:2154 sont dans le même système,
        indépendamment de la façon dont chacune l'a appris (l'une l'a lu dans
        un `.prj`, l'autre a hérité du CRS de travail) : `origine` est une
        métadonnée de provenance pour la lignée, jamais un trait du système
        de coordonnées lui-même.
        """
        if not isinstance(autre, CodeEPSG):
            return NotImplemented
        return self.code == autre.code

    def __hash__(self) -> int:
        return hash(self.code)


__all__ = ["ORIGINES_CODE_EPSG", "CodeEPSG"]
