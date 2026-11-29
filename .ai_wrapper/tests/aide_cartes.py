"""Fabriques de cartes et de contextes pour les tests de `mapping_refonte`.

**Pourquoi ce module existe plutôt qu'un `CarteVecteur(...)` dans chaque
fixture.** Une `CarteVecteur` est déjà chargée, et sa construction est
verrouillée : seul `CarteGeree` la bâtit. Un test qui court-circuiterait ce
verrou n'éprouverait que lui-même — il passerait sur un chemin que la
production n'emprunte plus. Les fabriques ci-dessous passent donc par les
vrais constructeurs, et ce qu'elles rendent est ce que le chantier manipule.

**Le dossier de travail est un `tmp_path`.** Les sous-cartes sont des fichiers
réels, écrits et relus : c'est ce qui rend les tests de parcours — chargement,
déchargement, pic de mémoire — vérifiables plutôt que simulés.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aiw.mapping.attributs import TableAttributs
from aiw.mapping.carte_geree import CarteGeree
from aiw.mapping.crs import CodeEPSG
from aiw.mapping.operations_attributaires import ContexteAttributaire
from aiw.mapping.operations_naires import ContexteNaire
from aiw.mapping.operations_unaires import ContexteUnaire
from aiw.mapping.primitives.extent import Extent
from aiw.security.paths import WorkspaceGuard

DONNEES = Path(__file__).resolve().parent / "donnees"


def schema_texte(frame: Any) -> list[dict[str, Any]]:
    """Le schéma d'une frame, tous champs en `texte` — suffisant pour les
    tests qui n'éprouvent pas la lecture de types."""
    return [
        {"name": str(c), "source_name": str(c), "type": "texte", "n_missing": 0}
        for c in frame.columns
        if c != frame.geometry.name
    ]


def geree(
    frame: Any,
    dossier: Path,
    *,
    layer_id: str = "carte",
    crs: str = "EPSG:2154",
    declare: bool = False,
    schema: list[dict[str, Any]] | None = None,
    types: dict[str, str] | None = None,
    role: str = "donnee",
    lineage: Any = None,
) -> CarteGeree:
    """Une carte gérée bâtie sur une frame en mémoire.

    `declare` distingue un CRS **déclaré** (celui d'une source qu'on n'a pas
    reprojetée) d'un CRS **de travail** : plusieurs opérations refusent le
    premier, et c'est exactement ce que certains tests éprouvent.
    """
    schema_reel = schema if schema is not None else schema_texte(frame)
    return CarteGeree.depuis_frame(
        frame,
        gardien_travail=WorkspaceGuard(dossier),
        prefixe=layer_id,
        layer_id=layer_id,
        display_path=f"{layer_id}.gpkg",
        crs=CodeEPSG.declare(crs) if declare else CodeEPSG.travail(crs),
        schema=schema_reel,
        table=TableAttributs.depuis_schema(schema_reel, types),
        role=role,
        lineage=lineage,
    )


def geree_depuis_fichier(
    chemin: Path,
    dossier: Path,
    *,
    layer_id: str = "carte",
    working_crs: str = "EPSG:2154",
    seuil_octets: int | None = None,
    types: dict[str, str] | None = None,
    **extra: Any,
) -> CarteGeree:
    """Une carte gérée lue depuis un fichier, par le vrai chemin de lecture.

    `seuil_octets=0` force la branche lourde : c'est ainsi qu'un test éprouve
    le découpage sur un fichier trop petit pour le déclencher de lui-même.
    """
    if seuil_octets is not None:
        extra["seuil_octets"] = seuil_octets
    return CarteGeree.depuis_fichier(
        chemin,
        gardien_travail=WorkspaceGuard(dossier),
        prefixe=layer_id,
        layer_id=layer_id,
        display_path=chemin.name,
        working_crs=working_crs,
        types_attributs=types,
        **extra,
    )


def frame_de(carte: CarteGeree) -> Any:
    """Les entités d'une carte gérée, telles qu'elles sont rangées.

    Sans recollage : c'est la lecture brute des sous-cartes, dans l'ordre des
    tuiles. Pour une carte non découpée — le cas de la plupart des fixtures —
    c'est exactement l'ordre d'origine, ce sur quoi une comparaison
    entité par entité peut s'appuyer.
    """
    return carte.charger(carte.emprise()).frame


def entiere(carte: CarteGeree) -> Any:
    """La frame complète d'une carte gérée, morceaux recollés — ce sur quoi un
    test assertionne quand il parle du résultat et non du parcours."""
    return carte.pour_ecriture().frame


# ------------------------------------------------------------------- contextes


def ctx_unaire(carte: CarteGeree, params: dict[str, Any] | None = None, *,
               emprise: Extent | None = None) -> ContexteUnaire:
    """Le contexte d'un pas unaire, morceau chargé sur l'emprise entière.

    Charger tout ici est légitime **et limité aux tests d'opération** : ils
    éprouvent ce que l'opération calcule, pas la façon dont le pilote la
    promène. Le parcours a ses propres tests, qui mesurent le pic de
    chargement — ce que celui-ci ne saurait pas faire.
    """
    return ContexteUnaire(
        carte=carte,
        morceau=carte.charger(carte.emprise()),
        params=dict(params or {}),
        emprise=emprise,
    )


def ctx_naire(a: CarteGeree, b: CarteGeree,
              params: dict[str, Any] | None = None) -> ContexteNaire:
    """Le contexte d'un pas n-aire, les deux morceaux chargés en entier."""
    return ContexteNaire(
        a=a,
        b=b,
        morceau_a=a.charger(a.emprise()),
        morceau_b=b.charger(b.emprise()),
        params=dict(params or {}),
    )


def ctx_attributaire(carte: CarteGeree,
                     params: dict[str, Any] | None = None) -> ContexteAttributaire:
    """Le contexte d'un pas attributaire, morceau chargé sur l'emprise entière."""
    return ContexteAttributaire(
        carte=carte,
        morceau=carte.charger(carte.emprise()),
        params=dict(params or {}),
    )


__all__ = [
    "DONNEES",
    "ctx_attributaire",
    "ctx_naire",
    "ctx_unaire",
    "entiere",
    "frame_de",
    "geree",
    "geree_depuis_fichier",
    "schema_texte",
]
