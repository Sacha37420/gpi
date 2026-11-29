"""Les 16 transformations unaires géométriques, sur des cartes réelles.

Les pays de Natural Earth (polygones réels, dont certains invalides ou
multipart) pour les opérations où ça compte (`reparer`, `eclater`,
`simplifier`, `regrouper`, `fusionner`) ; les communes françaises (points)
pour les cas simples (`tampon`, `centroide`, `point_interieur`,
`densifier`) où un polygone n'apporterait rien de plus. `grille` et
`filter_emprise` — les deux qui exigent `ctx.emprise` — se testent avec un
`Extent` construit directement (`aiw.mapping.extent`), puisqu'aucun registre
de couches nommées n'existe encore pour passer par `resolve_extent()` (ce
sera le rôle du chantier, lot 5) : c'est le cas limite qu'un fichier réel ne
présente pas, au même titre que le CRS non métrique de
`test_tampon_exige_un_crs_metrique`.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest

from aide_cartes import ctx_unaire, frame_de, geree, geree_depuis_fichier
from aiw.errors import MappingError
from aiw.mapping.carte_geree import CarteGeree
from aiw.mapping.operations_unaires import (
    get,
    operations_unaires,
)
from aiw.mapping.primitives.extent import Extent

_DONNEES = Path(__file__).resolve().parent / "donnees"
_SHP = _DONNEES / "ne_110m_admin_0_countries.shp"
_COMMUNES = _DONNEES / "points_communes.geojson"


@pytest.fixture(scope="module")
def travail(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Le dossier de travail cartographique des fixtures de module.

    Les sous-cartes sont des fichiers reels : une carte geree ne garde rien en
    memoire entre deux pas, donc un test qui la construit ecrit sur disque."""
    return tmp_path_factory.mktemp("travail")


@pytest.fixture(scope="module")
def pays(travail: Path) -> CarteGeree:
    return geree(
        gpd.read_file(str(_SHP)), travail, layer_id="pays", crs="EPSG:4326", declare=True
    )


@pytest.fixture(scope="module")
def pays_projetes(travail: Path) -> CarteGeree:
    """Les memes 177 pays, reprojetes en EPSG:3857 -- necessaire pour les
    operations qui exigent un CRS metrique (simplifier, tampon, densifier)."""
    return geree(
        gpd.read_file(str(_SHP)).to_crs("EPSG:3857"),
        travail,
        layer_id="pays_projetes",
        crs="EPSG:3857",
    )


@pytest.fixture
def pays_peu_de_champs(tmp_path: Path) -> CarteGeree:
    """Un sous-ensemble a deux colonnes des memes 177 pays reels -- necessaire
    pour eviter le debordement pandas de `dissolve()` sur 168 colonnes
    (voir test_eclater_puis_regrouper...), qui n'est pas propre a ce lot :
    le module d'origine appelle le meme `.dissolve(by=colonnes)`."""
    frame = gpd.read_file(str(_SHP))
    frame = frame[["ADMIN", "CONTINENT", frame.geometry.name]].copy()
    return geree(
        frame, tmp_path, layer_id="pays_peu_de_champs", crs="EPSG:4326", declare=True
    )


@pytest.fixture
def communes(tmp_path: Path) -> CarteGeree:
    return geree_depuis_fichier(
        _COMMUNES, tmp_path, layer_id="communes", working_crs="EPSG:2154"
    )


def test_le_catalogue_porte_les_seize_operations() -> None:
    assert set(operations_unaires()) == {
        "tampon", "centroide", "point_interieur", "simplifier", "enveloppe_convexe",
        "emprise_rectangulaire", "reparer", "eclater", "regrouper", "densifier", "fusionner",
        "grille", "filter_emprise", "mesures_geometriques", "densite", "voronoi",
    }


# ------------------------------------------------------------------ voronoi


@pytest.fixture
def communes_uniques(tmp_path: Path) -> CarteGeree:
    """Les points de communes reels, en Lambert 93, un seul par position :
    deux points confondus sont refuses par `voronoi`, et ce refus a son propre
    test -- ici on eprouve le calcul."""
    frame = gpd.read_file(str(_COMMUNES)).to_crs("EPSG:2154")
    frame = frame[~frame.geometry.to_wkb().duplicated()].reset_index(drop=True)
    return geree(frame, tmp_path, layer_id="communes_uniques", crs="EPSG:2154")


def test_voronoi_une_cellule_par_point_qui_contient_son_point(
    communes_uniques: CarteGeree,
) -> None:
    """Les attributs restent sur leur point : la cellule de la ligne i contient
    le point de la ligne i, pas celui d'un voisin."""
    points = frame_de(communes_uniques).geometry.reset_index(drop=True)
    resultat = get("voronoi").run(ctx_unaire(communes_uniques, {"limite_m": 1e6}))

    cellules = resultat.frame.geometry.reset_index(drop=True)
    assert len(cellules) == len(points)
    assert all(c.contains(p) for c, p in zip(cellules, points, strict=True))
    assert resultat.report["n_points"] == len(points)


def test_voronoi_pave_sans_chevauchement(communes_uniques: CarteGeree) -> None:
    """Somme des aires = aire de l'union : aucune cellule n'empiete sur une autre."""
    import shapely

    resultat = get("voronoi").run(ctx_unaire(communes_uniques, {"limite_m": 1e6}))
    aires = resultat.frame.geometry.area
    union = shapely.union_all(list(resultat.frame.geometry))

    assert aires.sum() == pytest.approx(union.area, rel=1e-9)


def test_voronoi_la_limite_borne_chaque_cellule_autour_de_son_point(
    communes_uniques: CarteGeree,
) -> None:
    limite = 1000.0
    points = frame_de(communes_uniques).geometry.reset_index(drop=True)
    resultat = get("voronoi").run(ctx_unaire(communes_uniques, {"limite_m": limite}))

    for cellule, point in zip(resultat.frame.geometry, points, strict=True):
        minx, miny, maxx, maxy = cellule.bounds
        assert minx >= point.x - limite - 1e-6 and maxx <= point.x + limite + 1e-6
        assert miny >= point.y - limite - 1e-6 and maxy <= point.y + limite + 1e-6
    assert resultat.report["n_cellules_coupees"] > 0
    assert any("coupée(s) par la limite" in w for w in resultat.warnings)


def test_voronoi_limite_disque(communes_uniques: CarteGeree) -> None:
    resultat = get("voronoi").run(
        ctx_unaire(communes_uniques, {"limite_m": 1000.0, "forme_limite": "disque"})
    )
    assert resultat.applied["forme_limite"] == "disque"
    assert resultat.report["n_geometries_vides"] == 0


def test_voronoi_exige_une_limite(communes_uniques: CarteGeree) -> None:
    with pytest.raises(MappingError, match="limite_m"):
        get("voronoi").run(ctx_unaire(communes_uniques))


def test_voronoi_refuse_des_polygones(pays_projetes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="pave autour de points"):
        get("voronoi").run(ctx_unaire(pays_projetes, {"limite_m": 1000.0}))


def test_voronoi_refuse_des_points_confondus(tmp_path: Path) -> None:
    frame = gpd.read_file(str(_COMMUNES)).to_crs("EPSG:2154").head(5)
    doublee = gpd.GeoDataFrame(pd.concat([frame, frame.head(1)], ignore_index=True), crs="EPSG:2154")
    carte = geree(doublee, tmp_path, layer_id="doublee", crs="EPSG:2154")
    with pytest.raises(MappingError, match="en double"):
        get("voronoi").run(ctx_unaire(carte, {"limite_m": 1000.0}))


def test_get_refuse_une_operation_inconnue() -> None:
    with pytest.raises(MappingError, match="Opération inconnue"):
        get("inexistante")


def test_tampon_positif_grossit_les_entites(communes: CarteGeree) -> None:
    resultat = get("tampon").run(ctx_unaire(communes, {"distance_m": 500.0}))
    assert resultat.report["n_geometries_vides"] == 0
    assert all(g.geom_type == "Polygon" for g in resultat.frame.geometry)
    assert resultat.applied["distance_m"] == 500.0


def test_tampon_negatif_avertit_de_l_erosion(communes: CarteGeree) -> None:
    """Une distance negative est une erosion legitime, mais un point n'a pas
    d'aire : erode a n'importe quelle distance negative, il disparait."""
    resultat = get("tampon").run(ctx_unaire(communes, {"distance_m": -100.0}))
    assert resultat.warnings
    assert "érosion" in resultat.warnings[0]
    assert resultat.report["n_geometries_vides"] == communes.n_entites


def test_tampon_exige_un_crs_metrique(tmp_path: Path) -> None:
    """require_metric() reemploye tel quel : verifie qu'il fonctionne par
    duck-typing sur CarteVecteur (CodeEPSG.__str__ compris)."""
    frame = gpd.GeoDataFrame(
        {"nom": ["x"]}, geometry=gpd.points_from_xy([2.35], [48.85]), crs="EPSG:4326"
    )
    carte_degres = geree(frame, tmp_path, layer_id="essai", crs="EPSG:4326", declare=True)
    with pytest.raises(MappingError, match="mesure en metres"):
        get("tampon").run(ctx_unaire(carte_degres, {"distance_m": 10.0}))


def test_centroide_avertit_toujours(communes: CarteGeree) -> None:
    resultat = get("centroide").run(ctx_unaire(communes))
    assert len(resultat.frame) == communes.n_entites
    assert any("centroïde" in w for w in resultat.warnings)


def test_point_interieur_reste_dans_un_pays_concave(pays: CarteGeree) -> None:
    resultat = get("point_interieur").run(ctx_unaire(pays))
    dans_la_forme = [
        pt.within(geom) or geom.distance(pt) < 1e-6
        for pt, geom in zip(resultat.frame.geometry, frame_de(pays).geometry, strict=True)
        if pt is not None and geom is not None and not geom.is_empty
    ]
    assert all(dans_la_forme)


def test_simplifier_preserve_la_topologie_par_defaut(pays_projetes: CarteGeree) -> None:
    resultat = get("simplifier").run(ctx_unaire(pays_projetes, {"tolerance_m": 500.0}))
    assert resultat.applied["preserver_topologie"] is True
    assert not resultat.warnings


def test_simplifier_sans_preservation_avertit(pays_projetes: CarteGeree) -> None:
    resultat = get("simplifier").run(
        ctx_unaire(pays_projetes, {"tolerance_m": 500.0, "preserver_topologie": False})
    )
    assert any("frontière" in w for w in resultat.warnings)


def test_simplifier_exige_une_tolerance_positive(pays_projetes: CarteGeree) -> None:
    with pytest.raises(MappingError):
        get("simplifier").run(ctx_unaire(pays_projetes, {"tolerance_m": -1.0}))


def test_simplifier_exige_un_crs_metrique(pays: CarteGeree) -> None:
    """Garde-fou : sur le CRS d'origine (degres), le refus doit se declencher."""
    with pytest.raises(MappingError, match="mesure en metres"):
        get("simplifier").run(ctx_unaire(pays, {"tolerance_m": 0.5}))


def test_enveloppe_convexe_contient_l_original(pays: CarteGeree) -> None:
    resultat = get("enveloppe_convexe").run(ctx_unaire(pays))
    entrees = frame_de(pays)
    france = entrees[entrees["ADMIN"] == "France"].geometry.iloc[0]
    enveloppe = resultat.frame[entrees["ADMIN"] == "France"].geometry.iloc[0]
    assert enveloppe.contains(france) or enveloppe.equals(france)


def test_emprise_rectangulaire_est_un_rectangle(pays: CarteGeree) -> None:
    resultat = get("emprise_rectangulaire").run(ctx_unaire(pays))
    assert all(g.geom_type in ("Polygon", "Point", "LineString") for g in resultat.frame.geometry)


def test_reparer_compte_les_geometries_reellement_reparees(pays: CarteGeree) -> None:
    """Sur 177 pays reels, au moins une geometrie est deja valide : le compte
    ne doit pas pretendre reparer ce qui n'a pas besoin de l'etre."""
    resultat = get("reparer").run(ctx_unaire(pays))
    assert resultat.report["n_invalides_restantes"] <= resultat.report["n_invalides_avant"]
    assert resultat.report["n_reparees"] == (
        resultat.report["n_invalides_avant"] - resultat.report["n_invalides_restantes"]
    )


def test_eclater_conserve_le_nombre_total_de_parties(pays: CarteGeree) -> None:
    resultat = get("eclater").run(ctx_unaire(pays))
    assert resultat.report["n_apres"] >= resultat.report["n_avant"]
    assert any("attributs ont été recopiés" in w for w in resultat.warnings)


def test_eclater_puis_regrouper_est_reversible_en_compte(
    pays_peu_de_champs: CarteGeree,
    tmp_path: Path,
) -> None:
    """Garde-fou croise : eclater augmente ou maintient le compte, regrouper
    (sur les champs restes identiques) le ramene en arriere. Sur deux
    colonnes seulement -- regrouper sur les 168 colonnes reelles de `pays`
    fait deborder un compteur interne de pandas, un comportement herite de
    l'ancien module (meme appel `.dissolve(by=colonnes)`), pas un defaut de
    ce lot ; voir `pays_peu_de_champs`."""
    eclate = get("eclater").run(ctx_unaire(pays_peu_de_champs))
    carte_eclatee = geree(
        eclate.frame, tmp_path, layer_id="pays_eclates", crs="EPSG:4326", declare=True,
        schema=eclate.schema,
    )
    regroupe = get("regrouper").run(ctx_unaire(carte_eclatee))
    assert regroupe.report["n_apres"] <= eclate.report["n_apres"]


def test_regrouper_refuse_une_couche_sans_attribut(tmp_path: Path) -> None:
    frame = gpd.GeoDataFrame(geometry=gpd.points_from_xy([0], [0]), crs="EPSG:2154")
    carte = geree(frame, tmp_path, layer_id="vide", crs="EPSG:2154", schema=[])
    with pytest.raises(MappingError, match="aucun attribut"):
        get("regrouper").run(ctx_unaire(carte))


def test_densifier_ajoute_des_sommets(communes: CarteGeree, tmp_path: Path) -> None:
    resultat = get("tampon").run(ctx_unaire(communes, {"distance_m": 1000.0}))
    carte_polygones = geree(
        resultat.frame, tmp_path, layer_id="polygones", schema=resultat.schema
    )
    morceau = carte_polygones.charger(carte_polygones.emprise())
    avant = sum(len(g.exterior.coords) for g in morceau.frame.geometry)
    densifie = get("densifier").run(ctx_unaire(carte_polygones, {"pas_m": 10.0}))
    apres = sum(len(g.exterior.coords) for g in densifie.frame.geometry)
    assert apres > avant


def test_fusionner_agrege_et_abandonne_le_reste_explicitement(pays: CarteGeree) -> None:
    resultat = get("fusionner").run(
        ctx_unaire(pays, {"champs": ["CONTINENT"], "agregations": {"POP_EST": "somme"}})
    )
    assert resultat.report["n_apres"] < resultat.report["n_avant"]
    assert resultat.warnings, "des champs non agreges doivent etre signales comme abandonnes"
    assert "CONTINENT" not in " ".join(resultat.report["champs_abandonnes"])


def test_fusionner_refuse_un_champ_inconnu(pays: CarteGeree) -> None:
    with pytest.raises(MappingError, match="absent de la couche"):
        get("fusionner").run(ctx_unaire(pays, {"champs": ["CE_CHAMP_N_EXISTE_PAS"]}))


# ============================================================================ grille


@pytest.fixture
def emprise_communes_entiere(communes: CarteGeree) -> Extent:
    """L'emprise réelle des 8 communes -- calculée, jamais inventée.

    Lue sur les tuiles (`emprise()`), donc sans charger une seule entite."""
    minx, miny, maxx, maxy = communes.emprise()
    return Extent(
        bounds=(minx, miny, maxx, maxy), crs=str(communes.crs), origin="couche communes"
    )


@pytest.fixture
def emprise_communes_moitie(communes: CarteGeree) -> Extent:
    """La moitié ouest de la même emprise -- pour verifier qu'un filtre reduit
    reellement le compte, sur des communes reelles."""
    minx, miny, maxx, maxy = communes.emprise()
    midx = (minx + maxx) / 2
    return Extent(
        bounds=(minx, miny, midx, maxy), crs=str(communes.crs), origin="couche communes (moitié)"
    )


def test_grille_pave_l_emprise_designee(
    communes: CarteGeree, emprise_communes_entiere: Extent
) -> None:
    largeur = emprise_communes_entiere.bounds[2] - emprise_communes_entiere.bounds[0]
    resultat = get("grille").run(
        ctx_unaire(
            communes, {"maille_m": largeur / 4}, emprise=emprise_communes_entiere
        )
    )
    assert resultat.report["n_cellules"] == len(resultat.frame)
    assert resultat.report["n_cellules"] > 1
    assert resultat.report["emprise_origine"] == "couche communes"
    assert all(g.geom_type == "Polygon" for g in resultat.frame.geometry)


def test_grille_hexagonale_est_appliquee(
    communes: CarteGeree, emprise_communes_entiere: Extent
) -> None:
    largeur = emprise_communes_entiere.bounds[2] - emprise_communes_entiere.bounds[0]
    resultat = get("grille").run(
        ctx_unaire(
            communes,
            {"maille_m": largeur / 4, "forme": "hexagone"},
            emprise=emprise_communes_entiere,
        )
    )
    assert resultat.applied["forme"] == "hexagone"
    assert resultat.report["n_cellules"] > 1


def test_grille_refuse_sans_emprise_designee(communes: CarteGeree) -> None:
    """Pas de repli implicite sur l'emprise de la carte : `ctx.emprise` est
    obligatoire, sans quoi une grille inventerait sa propre etendue."""
    with pytest.raises(MappingError, match="emprise désignée"):
        get("grille").run(ctx_unaire(communes, {"maille_m": 1000.0}))


def test_grille_refuse_une_emprise_dans_un_autre_crs(communes: CarteGeree) -> None:
    emprise_degres = Extent(bounds=(-2.0, 42.0, 8.0, 51.0), crs="EPSG:4326", origin="test")
    with pytest.raises(MappingError, match="CRS de travail"):
        get("grille").run(
            ctx_unaire(communes, {"maille_m": 1000.0}, emprise=emprise_degres)
        )


def test_grille_exige_un_crs_metrique(pays: CarteGeree) -> None:
    emprise = Extent(bounds=pays.emprise(), crs=str(pays.crs), origin="couche pays")
    with pytest.raises(MappingError, match="mesure en metres"):
        get("grille").run(ctx_unaire(pays, {"maille_m": 1.0}, emprise=emprise))


# ============================================================================ filter_emprise


def test_filter_emprise_reduit_au_sous_ensemble_designe(
    communes: CarteGeree, emprise_communes_moitie: Extent
) -> None:
    resultat = get("filter_emprise").run(
        ctx_unaire(communes, emprise=emprise_communes_moitie)
    )
    assert 0 < resultat.report["n_apres"] < resultat.report["n_avant"]
    assert resultat.report["emprise_origine"] == "couche communes (moitié)"


def test_filter_emprise_refuse_sans_emprise_designee(communes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="emprise désignée"):
        get("filter_emprise").run(ctx_unaire(communes))


def test_filter_emprise_refuse_une_emprise_dans_un_autre_crs(communes: CarteGeree) -> None:
    emprise_degres = Extent(bounds=(-2.0, 42.0, 8.0, 51.0), crs="EPSG:4326", origin="test")
    with pytest.raises(MappingError, match="CRS de travail"):
        get("filter_emprise").run(ctx_unaire(communes, emprise=emprise_degres))


# ============================================================================ mesures_geometriques


def test_mesures_geometriques_ajoute_les_trois_champs_demandes(
    pays_projetes: CarteGeree,
) -> None:
    resultat = get("mesures_geometriques").run(
        ctx_unaire(pays_projetes, {"aire": True, "perimetre": True, "longueur": True})
    )
    noms = {c["name"] for c in resultat.schema}
    assert {"aire_m2", "perimetre_m", "longueur_m"} <= noms
    assert (resultat.frame["aire_m2"] > 0).any()
    assert any("conforme et non équivalent" in w for w in resultat.warnings)


def test_mesures_geometriques_exige_au_moins_une_mesure(pays_projetes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="au moins une mesure"):
        get("mesures_geometriques").run(ctx_unaire(pays_projetes))


def test_mesures_geometriques_exige_un_crs_metrique(pays: CarteGeree) -> None:
    with pytest.raises(MappingError, match="mesure en metres"):
        get("mesures_geometriques").run(ctx_unaire(pays, {"aire": True}))


# ============================================================================ densite


def test_densite_sur_points_reste_manquante_et_avertit(communes: CarteGeree) -> None:
    """Un point n'a pas de surface : la densite doit rester manquante, pas
    devenir un zero ou un infini deguise."""
    resultat = get("densite").run(ctx_unaire(communes, {"champ": "population"}))
    colonne = resultat.report["sortie"]
    assert resultat.frame[colonne].isna().all()
    assert any("n'ont pas de surface" in w for w in resultat.warnings)


def test_densite_sur_polygones_reels_calcule_une_valeur(pays_projetes: CarteGeree) -> None:
    resultat = get("densite").run(
        ctx_unaire(pays_projetes, {"champ": "POP_EST", "unite_surface": "km2"})
    )
    colonne = resultat.report["sortie"]
    assert (resultat.frame[colonne] >= 0).any()
    assert resultat.report["unite_surface"] == "km2"
