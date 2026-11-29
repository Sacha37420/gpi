"""Emprises : elles se **designent**, elles ne se saisissent pas.

C'est l'interdit n2 rendu structurel. Un modele produit sans effort quatre
nombres plausibles pour n'importe quel territoire, et rien, une fois la requete
partie, ne distingue une emprise recopiee de memoire d'une emprise calculee sur
la donnee. La forme du parametre est donc le dernier endroit ou la question
« d'ou viennent ces quatre nombres ? » se pose encore.

Trois facons de designer une emprise, et une seule qui laisse le modele ecrire
des nombres :

* `{"from_layer": "<layer_id>"}` -- l'emprise **calculee** sur une couche deja
  presente dans l'execution. C'est la voie normale, et elle ne coute rien : la
  couche connait son emprise, elle l'a mesuree en s'ecrivant ;
* `{"from_feature": {"layer": ..., "field": ..., "value": ...}}` -- l'emprise des
  entites d'une couche dont un champ vaut une valeur. Le champ est verifie
  contre le schema reellement lu, et une valeur qui ne correspond a rien est un
  refus, jamais une emprise vide qui rendrait une couche vide ;
* `{"literal": [minx, miny, maxx, maxy], "origine": "utilisateur"}` -- des
  nombres, donc un **litteral** : il est inscrit comme tel dans la lignee, et
  la fenetre de validation les affiche tous les quatre. Sans `origine`, c'est
  refuse.

L'emprise rendue porte toujours son CRS. Une emprise sans CRS est un quadruplet
de nombres qui peut designer n'importe ou sur Terre, et c'est exactement le
genre d'ambiguite qui produit une carte fausse et credible.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ...errors import LayerError, MappingError
from . import crs as crs_module
from .lineage import read_declared

#: Les trois designations admises. Liste fermee : une quatrieme forme serait une
#: quatrieme facon de faire entrer des coordonnees.
EXTENT_MODES: tuple[str, ...] = ("from_layer", "from_feature", "literal")

_EXTENT_HINT = (
    "Une emprise se designe : {\"from_layer\": \"<couche>\"} pour celle d'une couche de "
    "l'execution, {\"from_feature\": {...}} pour celle d'entites choisies par un champ. "
    "Des nombres ecrits a la main demandent {\"literal\": [...], \"origine\": "
    "\"utilisateur\"} et sont affiches a la validation."
)


@dataclass
class Extent:
    """Une emprise et ce qu'on peut en dire : d'ou elle vient, dans quel CRS."""

    bounds: tuple[float, float, float, float]
    crs: str
    #: Ce que la fenetre de validation et la lignee affichent : « couche
    #: communes », « entites de communes ou insee_com = 75056 », « litteral ».
    origin: str
    #: Present seulement quand des nombres ont ete ecrits a la main.
    literal: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "bounds": [round(float(v), 3) for v in self.bounds],
            "crs": self.crs,
            "origin": self.origin,
        }

    def label(self) -> str:
        """Emprise telle qu'un humain la lit dans une fenetre de validation."""
        minx, miny, maxx, maxy = self.bounds
        return f"{minx:.3f}, {miny:.3f}, {maxx:.3f}, {maxy:.3f} ({self.crs}) -- {self.origin}"

def resolve_extent(
    raw: Any,
    *,
    working_crs: str,
    layer_bounds: Callable[[str], tuple[tuple[float, float, float, float], str]],
    feature_bounds: Callable[
        [str, str, Any], tuple[tuple[float, float, float, float], str, int]
    ],
    etape: str,
) -> Extent | None:
    """Transforme une designation d'emprise en emprise, ou refuse.

    `layer_bounds` et `feature_bounds` sont fournis par l'appelant : ce module
    ne construit aucun chemin et n'ouvre aucun fichier. Rendre `None` quand rien
    n'est demande est volontaire -- c'est a l'appelant de decider si une emprise
    est obligatoire pour ce flux-la.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise MappingError(
            f"`extent` doit etre un objet, pas {type(raw).__name__}.", hint=_EXTENT_HINT
        )

    modes = [mode for mode in EXTENT_MODES if mode in raw]
    if len(modes) != 1:
        raise MappingError(
            f"`extent` doit porter exactement une designation parmi "
            f"{', '.join(EXTENT_MODES)} (recu : {', '.join(sorted(raw)) or 'rien'}).",
            hint=_EXTENT_HINT,
        )
    mode = modes[0]

    if mode == "from_layer":
        nom = str(raw["from_layer"] or "").strip()
        if not nom:
            raise MappingError("`extent.from_layer` est vide.", hint=_EXTENT_HINT)
        bornes, code = layer_bounds(nom)
        return Extent(bounds=bornes, crs=code, origin=f"couche {nom}")

    if mode == "from_feature":
        return _from_feature(raw["from_feature"], feature_bounds)

    return _literal(raw, working_crs=working_crs, etape=etape)


def _from_feature(
    raw: Any,
    feature_bounds: Callable[
        [str, str, Any], tuple[tuple[float, float, float, float], str, int]
    ],
) -> Extent:
    """Emprise des entites d'une couche dont un champ vaut une valeur."""
    if not isinstance(raw, dict):
        raise MappingError(
            "`extent.from_feature` doit porter `layer`, `field` et `value`.",
            hint=_EXTENT_HINT,
        )
    manquants = [cle for cle in ("layer", "field", "value") if cle not in raw]
    if manquants:
        raise MappingError(
            f"`extent.from_feature` : {', '.join(manquants)} manque(nt).", hint=_EXTENT_HINT
        )

    couche = str(raw["layer"] or "").strip()
    champ = str(raw["field"] or "").strip()
    valeur = raw["value"]
    bornes, code, compte = feature_bounds(couche, champ, valeur)
    if compte == 0:
        # Une emprise vide rendrait une couche vide, et une couche vide passe
        # inapercue sur une carte : c'est un refus, pas un resultat.
        raise LayerError(
            f"Aucune entite de la couche '{couche}' n'a {champ} = {valeur!r}. L'emprise "
            "serait vide, et une requete sur une emprise vide rend une couche vide que "
            "rien ne distinguerait d'un service muet.",
            hint="Une valeur se lit dans la donnee, elle ne se suppose pas : demande a "
            "l'utilisateur celle qui designe l'entite voulue.",
        )
    return Extent(
        bounds=bornes, crs=code, origin=f"{compte} entite(s) de {couche} ou {champ} = {valeur!r}"
    )


def _literal(raw: dict[str, Any], *, working_crs: str, etape: str) -> Extent:
    """Quatre nombres ecrits a la main : acceptes, mais comptes et affiches."""
    valeurs, litteral = read_declared(
        raw,
        champ="extent",
        cle="literal",
        etape=etape,
        quoi="Une emprise donnee en nombres",
    )
    if not isinstance(valeurs, (list, tuple)) or len(valeurs) != 4:
        raise MappingError(
            f"`extent.literal` doit porter quatre nombres [minx, miny, maxx, maxy] "
            f"(recu : {valeurs!r}).",
            hint=_EXTENT_HINT,
        )
    try:
        bornes = tuple(float(v) for v in valeurs)
    except (TypeError, ValueError) as exc:
        raise MappingError(
            f"`extent.literal` ne porte pas quatre nombres : {valeurs!r}.", hint=_EXTENT_HINT
        ) from exc
    if bornes[0] >= bornes[2] or bornes[1] >= bornes[3]:
        raise MappingError(
            f"Emprise vide ou retournee : {list(bornes)}. Attendu minx < maxx et "
            "miny < maxy.",
            hint=_EXTENT_HINT,
        )

    code = crs_module.normalize_code(
        raw.get("crs") or working_crs, quoi="Le CRS de l'emprise litterale"
    )
    litteral["valeur"] = {"bounds": list(bornes), "crs": code}
    return Extent(
        bounds=(bornes[0], bornes[1], bornes[2], bornes[3]),
        crs=code,
        origin="litteral, declare par l'utilisateur",
        literal=litteral,
    )


__all__ = ["EXTENT_MODES", "Extent", "resolve_extent"]
