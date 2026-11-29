"""Les 8 transformations n-aires géométriques, sur des cartes réelles.

Aucune géométrie n'est fabriquée à la main dans ce fichier : la seconde
couche des tests d'overlay (`quadrillage`) est un jeu **dérivé** d'une
entité réelle (la France, extraite de Natural Earth) par l'opération
`grille` du lot 2, déjà testée -- exactement comme
`test_densifier_ajoute_des_sommets` (lot 2) chaîne `tampon` puis
`densifier`. Les jointures se testent sur des communes et des centroïdes de
pays réels (`centroide`, lot 2, appliqué à Natural Earth).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import geopandas as gpd
import pytest

from aide_cartes import ctx_naire, ctx_unaire, frame_de, geree, geree_depuis_fichier
from aiw.errors import MappingError
from aiw.mapping.carte_geree import CarteGeree
from aiw.mapping.operations_naires import (
    ContexteNaire,
    get,
    operations_naires,
)
from aiw.mapping.operations_unaires import get as get_unaire
from aiw.mapping.primitives.extent import Extent

_DONNEES = Path(__file__).resolve().parent / "donnees"
_SHP = _DONNEES / "ne_110m_admin_0_countries.shp"
_COMMUNES = _DONNEES / "points_communes.geojson"


@pytest.fixture(scope="module")
def travail(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("travail")


@pytest.fixture(scope="module")
def pays(travail: Path) -> CarteGeree:
    return geree(
        gpd.read_file(str(_SHP)), travail, layer_id="pays", crs="EPSG:4326", declare=True
    )


@pytest.fixture(scope="module")
def pays_projetes(travail: Path) -> CarteGeree:
    """Les memes 177 pays, reprojetes en EPSG:3857 -- necessaire pour les
    operations qui exigent un CRS metrique (jointure_plus_proche, grille)."""
    return geree(
        gpd.read_file(str(_SHP)).to_crs("EPSG:3857"),
        travail,
        layer_id="pays_projetes",
        crs="EPSG:3857",
    )


@pytest.fixture
def communes(tmp_path: Path) -> CarteGeree:
    return geree_depuis_fichier(
        _COMMUNES, tmp_path, layer_id="communes", working_crs="EPSG:2154"
    )


@pytest.fixture
def communes_3857(communes: CarteGeree, tmp_path: Path) -> CarteGeree:
    """Les memes communes, reprojetees pour rejoindre `pays_projetes` (le CRS
    de travail d'une execution est fixe : deux couches a joindre doivent
    partager le meme)."""
    return geree(
        frame_de(communes).to_crs("EPSG:3857"),
        tmp_path,
        layer_id="communes_3857",
        crs="EPSG:3857",
        schema=communes.schema,
    )


@pytest.fixture
def france(pays_projetes: CarteGeree, tmp_path: Path) -> CarteGeree:
    entrees = frame_de(pays_projetes)
    frame = entrees[entrees["ADMIN"] == "France"].reset_index(drop=True)
    assert len(frame) == 1, "garde-fou : la fixture doit isoler exactement une entite reelle"
    return geree(
        frame, tmp_path, layer_id="france", crs="EPSG:3857", schema=pays_projetes.schema
    )


@pytest.fixture
def quadrillage(france: CarteGeree, tmp_path: Path) -> CarteGeree:
    """Une grille reelle sur l'emprise de la France, produite par
    l'operation `grille` du lot 2 -- pas une geometrie fabriquee a la main :
    un jeu derive d'une entite reelle par une operation deja testee, avec
    plusieurs cellules qui recoupent la France et d'autres qui n'y touchent
    pas (utile pour `filter_spatial`/`decouper`/les recouvrements)."""
    minx, miny, maxx, maxy = france.emprise()
    emprise = Extent(
        bounds=(minx, miny, maxx, maxy), crs=str(france.crs), origin="couche france"
    )
    largeur = maxx - minx
    resultat = get_unaire("grille").run(
        ctx_unaire(france, {"maille_m": largeur / 4}, emprise=emprise)
    )
    assert resultat.report["n_cellules"] > 1, "garde-fou : la grille doit avoir plusieurs cellules"
    return geree(
        resultat.frame, tmp_path, layer_id="quadrillage", crs="EPSG:3857",
        schema=resultat.schema,
    )


@pytest.fixture
def centroides_pays(pays_projetes: CarteGeree, tmp_path: Path) -> CarteGeree:
    """Les centroides reels des 177 pays -- `centroide`, lot 2, sur Natural Earth."""
    resultat = get_unaire("centroide").run(ctx_unaire(pays_projetes))
    return geree(
        resultat.frame, tmp_path, layer_id="centroides_pays", crs="EPSG:3857",
        schema=resultat.schema,
    )


# ============================================================================ catalogue


def test_le_catalogue_porte_les_neuf_operations() -> None:
    """Neuf depuis `tabuler_surfaces` : le catalogue est ferme, donc son
    inventaire se compare a une liste ecrite, jamais a un compte."""
    assert set(operations_naires()) == {
        "decouper", "intersection", "difference", "difference_symetrique", "union",
        "filter_spatial", "jointure_spatiale", "jointure_plus_proche", "tabuler_surfaces",
    }


def test_get_refuse_une_operation_inconnue() -> None:
    with pytest.raises(MappingError, match="Opération inconnue"):
        get("inexistante")


def test_contexte_naire_porte_exactement_deux_cartes_nommees() -> None:
    """Point dur de la mission : le contexte porte deux cartes nommees, pas
    une liste de cardinalite variable -- verifie sur le type lui-meme.

    Quatre champs depuis le pilote : les deux **gestionnaires**, qui repondent
    des faits globaux, et les deux **morceaux** charges pour le pas courant.
    La cardinalite reste deux, et c'est ce que ce test garde."""
    noms = {f.name for f in dataclasses.fields(ContexteNaire)}
    assert noms == {"a", "b", "morceau_a", "morceau_b", "params"}


# ============================================================================ decouper


def test_decouper_restreint_au_masque(france: CarteGeree, quadrillage: CarteGeree) -> None:
    resultat = get("decouper").run(ctx_naire(quadrillage, france))
    assert resultat.report["n_apres"] <= resultat.report["n_avant"]
    aire_apres = float(resultat.frame.geometry.area.sum())
    aire_france = float(frame_de(france).geometry.area.sum())
    assert aire_apres == pytest.approx(aire_france, rel=1e-6)


def test_decouper_signale_une_couche_vide(
    france: CarteGeree, quadrillage: CarteGeree, tmp_path: Path
) -> None:
    """Isole la reserve `empty_warning` : un masque sans aucun recoupement
    rend une couche vide, jamais une erreur -- cas qu'aucun fichier reel ne
    presente seul, construit en decoupant la France par une cellule qui ne
    la touche pas."""
    hors_france = get("filter_spatial").run(
        ctx_naire(quadrillage, france, {"predicat": "disjoint"})
    )
    assert hors_france.report["n_apres"] > 0, "garde-fou : il doit exister une cellule hors France"
    cellule_hors_france = geree(
        hors_france.frame.iloc[[0]].reset_index(drop=True),
        tmp_path,
        layer_id="cellule_hors_france",
        crs="EPSG:3857",
        schema=hors_france.schema,
    )
    resultat = get("decouper").run(ctx_naire(france, cellule_hors_france))
    assert resultat.report["n_apres"] == 0
    assert any("vide" in w for w in resultat.warnings)


# ============================================================================ overlay


def test_intersection_couvre_exactement_la_france(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    resultat = get("intersection").run(ctx_naire(quadrillage, france))
    aire_apres = float(resultat.frame.geometry.area.sum())
    aire_france = float(frame_de(france).geometry.area.sum())
    assert aire_apres == pytest.approx(aire_france, rel=1e-6)
    assert any("decoupe les entites" in w for w in resultat.warnings)


def test_union_couvre_au_moins_la_grille(france: CarteGeree, quadrillage: CarteGeree) -> None:
    resultat = get("union").run(ctx_naire(quadrillage, france))
    aire_union = float(resultat.frame.geometry.area.sum())
    aire_grille = float(frame_de(quadrillage).geometry.area.sum())
    # La France est entierement dans l'emprise de la grille (c'est elle qui
    # l'a fixee) : l'union ne peut donc pas depasser l'aire de la grille.
    assert aire_union == pytest.approx(aire_grille, rel=1e-6)


def test_difference_retire_la_france_de_la_grille(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    resultat = get("difference").run(ctx_naire(quadrillage, france))
    aire_difference = float(resultat.frame.geometry.area.sum())
    aire_grille = float(frame_de(quadrillage).geometry.area.sum())
    aire_france = float(frame_de(france).geometry.area.sum())
    assert aire_difference == pytest.approx(aire_grille - aire_france, rel=1e-6)


def test_difference_symetrique_egale_l_union_moins_l_intersection(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    symetrique = get("difference_symetrique").run(ctx_naire(quadrillage, france))
    union = get("union").run(ctx_naire(quadrillage, france))
    intersection = get("intersection").run(ctx_naire(quadrillage, france))
    aire_symetrique = float(symetrique.frame.geometry.area.sum())
    aire_attendue = float(union.frame.geometry.area.sum()) - float(
        intersection.frame.geometry.area.sum()
    )
    assert aire_symetrique == pytest.approx(aire_attendue, rel=1e-6)


# ============================================================================ filter_spatial


def test_filter_spatial_intersects_retient_un_sous_ensemble(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    resultat = get("filter_spatial").run(
        ctx_naire(quadrillage, france, {"predicat": "intersects"})
    )
    assert 0 < resultat.report["n_apres"] < resultat.report["n_avant"]


def test_filter_spatial_disjoint_est_le_complement_exact(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    touchent = get("filter_spatial").run(
        ctx_naire(quadrillage, france, {"predicat": "intersects"})
    )
    disjointes = get("filter_spatial").run(
        ctx_naire(quadrillage, france, {"predicat": "disjoint"})
    )
    assert touchent.report["n_apres"] + disjointes.report["n_apres"] == quadrillage.n_entites


# ============================================================================ jointure_spatiale


def test_jointure_spatiale_refuse_les_correspondances_multiples_sans_agregation(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    """La France (une entite) recoupe plusieurs cellules de la grille :
    plusieurs correspondances reelles, pas fabriquees."""
    with pytest.raises(MappingError, match="correspondent a plusieurs"):
        get("jointure_spatiale").run(
            ctx_naire(france, quadrillage, {"predicat": "intersects"})
        )


def test_jointure_spatiale_agrege_les_correspondances_multiples(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    resultat = get("jointure_spatiale").run(
        ctx_naire(
            france, quadrillage,
            {"predicat": "intersects", "agregations": {"cellule": "compte"}},
        )
    )
    assert resultat.report["n_correspondances_multiples"] > 0
    assert resultat.report["n_apres"] == 1
    assert resultat.report["taux_correspondance"] == 1.0


def test_jointure_spatiale_refuse_le_predicat_disjoint(
    france: CarteGeree, quadrillage: CarteGeree
) -> None:
    with pytest.raises(MappingError, match="n'a pas de sens"):
        get("jointure_spatiale").run(
            ctx_naire(france, quadrillage, {"predicat": "disjoint"})
        )


# ============================================================================ jointure_plus_proche


def test_jointure_plus_proche_exige_un_crs_metrique(pays: CarteGeree) -> None:
    with pytest.raises(MappingError, match="mesure en metres"):
        get("jointure_plus_proche").run(ctx_naire(pays, pays, {"distance_max_m": 1000.0}))


def test_jointure_plus_proche_associe_chaque_commune_a_un_pays(
    communes_3857: CarteGeree, centroides_pays: CarteGeree
) -> None:
    resultat = get("jointure_plus_proche").run(
        ctx_naire(
            communes_3857, centroides_pays, {"distance_max_m": 3_000_000.0}
        )
    )
    assert resultat.report["n_correspondances"] == communes_3857.n_entites
    assert resultat.report["distance_max_observee"] is not None


def test_jointure_plus_proche_sans_voisin_dans_le_rayon_avertit(
    communes_3857: CarteGeree, centroides_pays: CarteGeree
) -> None:
    resultat = get("jointure_plus_proche").run(
        ctx_naire(communes_3857, centroides_pays, {"distance_max_m": 1.0})
    )
    assert resultat.report["n_correspondances"] == 0
    assert any("aucun voisin" in w for w in resultat.warnings)
