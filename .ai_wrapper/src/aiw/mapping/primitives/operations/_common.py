"""Plomberie partagee par les familles du catalogue.

Trois choses y vivent, et elles y vivent une fois :

* **la reconstruction du schema** apres une operation qui change les colonnes.
  Le nom d'origine du producteur y survit -- c'est lui que les cartes et les
  exports affichent, et le perdre en cours de chaine reviendrait a rebaptiser
  les champs de quelqu'un d'autre ;
* **le compte avant / apres**, que la specification impose a la plupart des
  operations. Une operation qui ne dirait que « fait » ne serait pas
  verifiable : un filtre qui rend zero entite et un filtre qui n'en rend aucune
  parce que le champ etait vide se ressemblent beaucoup, sur une carte ;
* **le masque booleen** d'une expression, avec le refus qui va avec quand
  l'expression ne rend pas un booleen.
"""

from __future__ import annotations

from typing import Any

from ....errors import MappingError
from ....expressions import Dialect, evaluate_expression
from ..readers import field_type
from . import LayerRef


def schema_for(frame: Any, base: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Schema du resultat, noms d'origine repris de la couche d'entree.

    Reconstruit a partir des colonnes reellement presentes : ajouts,
    suppressions et renommages sont donc pris en compte sans que chaque
    operation ait a tenir sa propre comptabilite.
    """
    origines = {str(c["name"]): str(c["source_name"]) for c in base}
    nom_geometrie = frame.geometry.name
    sortie: list[dict[str, Any]] = []
    for colonne in frame.columns:
        if colonne == nom_geometrie:
            continue
        nom = str(colonne)
        sortie.append(
            {
                "name": nom,
                "source_name": origines.get(nom, nom),
                "type": field_type(frame[nom]),
                "n_missing": int(frame[nom].isna().sum()),
            }
        )
    return sortie


def counted(avant: int, apres: int, **extra: Any) -> dict[str, Any]:
    """Compte avant / apres, impose par la specification a la plupart des operations."""
    return {"n_avant": int(avant), "n_apres": int(apres), **extra}


def boolean_mask(expression: str, ref: LayerRef, dialect: Dialect) -> Any:
    """Masque booleen d'une expression, ou refus qui dit ce qui manque.

    Une expression qui rend des nombres au lieu d'un booleen -- `population`
    plutot que `population > 1000` -- selectionnerait par la verite de chaque
    nombre, donc tout sauf les zeros. Le resultat serait plausible et faux.
    """
    import numpy as np

    valeur = evaluate_expression(
        expression, ref.frame, dialect=dialect, columns=ref.columns()
    )
    tableau = np.asarray(valeur)
    if tableau.dtype != bool:
        raise MappingError(
            f"L'expression ne rend pas un booleen mais du {tableau.dtype} : elle ne peut "
            "pas servir de filtre. Ecris une comparaison, par exemple "
            "`population > 1000`.",
            hint=dialect.hint,
        )
    if tableau.shape != (len(ref.frame),):
        raise MappingError(
            "L'expression ne rend pas une valeur par entite : elle ne peut pas servir de "
            "filtre. Les fonctions qui reduisent une colonne a un nombre (`min(x)`, "
            "`max(x)`) ne conviennent pas ici.",
            hint=dialect.hint,
        )
    return tableau


def require_metric(ref: LayerRef, operation: str) -> None:
    """Refuse une mesure de longueur sur une couche qui n'est pas en metres.

    Le CRS de travail est projete par construction, donc ce refus ne devrait
    jamais se declencher. Il reste parce que le jour ou il se declencherait, un
    tampon de 500 « unites » aurait produit une carte fausse et presentable.
    """
    from .. import crs as crs_module

    details = crs_module.crs_details(ref.crs)
    if not crs_module.is_metric(details):
        raise MappingError(
            f"'{operation}' mesure en metres, et la couche '{ref.layer_id}' est en "
            f"{details['unit']} ({details['code']}). Le resultat n'aurait pas de sens.",
            hint="Le CRS de travail d'une execution est projete en metres ; celui-ci ne "
            "l'est pas.",
        )


def positive(valeur: Any, nom: str, *, strict: bool = True) -> float:
    """Nombre attendu positif, ou refus qui nomme le parametre."""
    try:
        nombre = float(valeur)
    except (TypeError, ValueError) as exc:
        raise MappingError(f"'{nom}' doit etre un nombre (recu : {valeur!r}).") from exc
    if strict and nombre <= 0:
        raise MappingError(f"'{nom}' doit etre strictement positif (recu : {nombre}).")
    if not strict and nombre < 0:
        raise MappingError(f"'{nom}' ne peut pas etre negatif (recu : {nombre}).")
    return nombre


def as_int(valeur: Any, nom: str, *, minimum: int = 1) -> int:
    """Entier attendu, ou refus qui nomme le parametre et sa borne."""
    try:
        nombre = int(valeur)
    except (TypeError, ValueError) as exc:
        raise MappingError(f"'{nom}' doit etre un entier (recu : {valeur!r}).") from exc
    if nombre < minimum:
        raise MappingError(f"'{nom}' doit valoir au moins {minimum} (recu : {nombre}).")
    return nombre


def geometry_report(frame: Any) -> dict[str, Any]:
    """Ce que la couche produite porte reellement comme geometries.

    Compte les manquantes et les vides plutot que de les taire : une operation
    de geometrie en fabrique regulierement -- une erosion qui vide un polygone
    etroit, une intersection qui ne se recoupe pas -- et elles ne se voient pas
    sur une carte, ou elles sont simplement absentes.
    """
    geometries = frame.geometry
    presentes = geometries[~geometries.isna()]
    return {
        "n_features": int(len(frame)),
        "n_geometries_nulles": int(geometries.isna().sum()),
        "n_geometries_vides": int(presentes.is_empty.sum()) if len(presentes) else 0,
        "types": sorted({g.geom_type for g in presentes if g is not None}),
    }


def empty_warning(frame: Any, operation: str) -> list[str]:
    """Une couche vide se dit : sur une carte, elle ne se voit pas."""
    if len(frame) == 0:
        return [
            f"'{operation}' rend une couche vide. Ce n'est pas une panne, mais une couche "
            "vide ne se distingue d'une couche absente sur aucune carte : verifie le "
            "critere avant de continuer."
        ]
    return []


__all__ = [
    "as_int",
    "boolean_mask",
    "counted",
    "empty_warning",
    "geometry_report",
    "positive",
    "require_metric",
    "schema_for",
]
