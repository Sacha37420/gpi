"""`tabuler_surfaces` : une colonne de surface par classe, sur des cartes réelles.

Aucune géométrie n'est fabriquée à la main. La première couche est un
quadrillage **dérivé** de la France réelle (Natural Earth) par l'opération
`grille` du lot 2, déjà testée — même patron que
`test_mapping_refonte_operations_naires.py`. La seconde couche est Natural
Earth lui-même, dont les attributs réels (`CONTINENT`, `ADMIN`) fournissent
les classes.

Les seules valeurs d'attribut réécrites le sont dans deux tests qui portent
précisément sur le traitement des valeurs : la collision de noms de colonnes
et la classe des valeurs manquantes. Les géométries, elles, ne sont jamais
touchées.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pytest

from aide_cartes import ctx_naire, ctx_unaire, frame_de, geree
from aiw.errors import MappingError
from aiw.mapping.carte_geree import CarteGeree
from aiw.mapping.operations_naires import (
    CLASSE_SANS_VALEUR,
    PLAFOND_CLASSES,
    get,
)
from aiw.mapping.operations_unaires import get as get_unaire
from aiw.mapping.primitives.extent import Extent

_DONNEES = Path(__file__).resolve().parent / "donnees"
_SHP = _DONNEES / "ne_110m_admin_0_countries.shp"


@pytest.fixture(scope="module")
def travail(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("travail")


@pytest.fixture(scope="module")
def pays_4326(travail: Path) -> CarteGeree:
    return geree(
        gpd.read_file(str(_SHP)), travail, layer_id="pays_4326", crs="EPSG:4326", declare=True
    )


@pytest.fixture(scope="module")
def pays(travail: Path) -> CarteGeree:
    """Les 177 pays reels, reprojetes : `tabuler_surfaces` mesure des aires et
    refuse un CRS non projete."""
    return geree(
        gpd.read_file(str(_SHP)).to_crs("EPSG:3857"), travail, layer_id="pays", crs="EPSG:3857"
    )


@pytest.fixture
def france(pays: CarteGeree, tmp_path: Path) -> CarteGeree:
    entrees = frame_de(pays)
    frame = entrees[entrees["ADMIN"] == "France"].reset_index(drop=True)
    assert len(frame) == 1, "garde-fou : la fixture doit isoler exactement une entite reelle"
    return geree(frame, tmp_path, layer_id="france", crs="EPSG:3857", schema=pays.schema)


@pytest.fixture
def quadrillage(france: CarteGeree, tmp_path: Path) -> CarteGeree:
    """Une grille reelle sur l'emprise de la France, par l'operation `grille`
    du lot 2 : plusieurs cellules, certaines recoupant des pays, d'autres non."""
    minx, miny, maxx, maxy = france.emprise()
    emprise = Extent(bounds=(minx, miny, maxx, maxy), crs=str(france.crs), origin="couche france")
    resultat = get_unaire("grille").run(
        ctx_unaire(france, {"maille_m": (maxx - minx) / 4}, emprise=emprise)
    )
    assert resultat.report["n_cellules"] > 1, "garde-fou : la grille doit avoir plusieurs cellules"
    return geree(
        resultat.frame, tmp_path, layer_id="quadrillage", crs="EPSG:3857",
        schema=resultat.schema,
    )


@pytest.fixture
def carte(tmp_path: Path):
    """Fabrique de cartes gerees derivees, toutes dans le CRS de travail.

    Les tests de cette famille construisent plusieurs couches intermediaires a
    partir de resultats d'operations deja testees ; elles passent par le vrai
    constructeur, donc par des sous-cartes ecrites sur disque."""

    def fabrique(frame, schema, layer_id: str) -> CarteGeree:
        return geree(frame, tmp_path, layer_id=layer_id, crs="EPSG:3857", schema=schema)

    return fabrique


def _tabuler(a: CarteGeree, b: CarteGeree, **params):
    return get("tabuler_surfaces").run(ctx_naire(a, b, params))


# ============================================================================ forme du resultat


def test_une_colonne_par_classe_distincte(quadrillage: CarteGeree, pays: CarteGeree) -> None:
    resultat = _tabuler(quadrillage, pays, champ_classe="CONTINENT")
    attendues = set(resultat.report["colonnes_par_classe"].values())
    assert attendues, "garde-fou : le test ne verifie rien si aucune colonne n'est creee"
    assert attendues <= set(resultat.frame.columns)
    assert resultat.report["n_classes"] == len(attendues)


def test_chaque_classe_a_sa_colonne_sur_toutes_les_entites(
    quadrillage: CarteGeree, pays: CarteGeree
) -> None:
    """**Le test qui compte.** Une classe absente d'une entite donnee produit
    quand meme sa colonne, a 0 -- jamais une valeur manquante, et jamais une
    colonne absente pour certaines lignes.

    C'est la garantie que l'inventaire des valeurs distinctes est fait sur
    **toute** la seconde couche avant le moindre calcul de surface. Le jour ou
    le tuilage sera cable, c'est exactement ce qui empechera une valeur
    presente dans une seule tuile de manquer aux autres lignes.
    """
    resultat = _tabuler(quadrillage, pays, champ_classe="CONTINENT")
    colonnes = list(resultat.report["colonnes_par_classe"].values())

    # Une grille sur la France ne touche pas l'Oceanie : la colonne existe
    # quand meme, a zero, sur chaque entite.
    jamais_touchees = [c for c in colonnes if float(resultat.frame[c].sum()) == 0.0]
    assert jamais_touchees, "garde-fou : le test suppose au moins une classe sans intersection"
    for colonne in colonnes:
        assert resultat.frame[colonne].notna().all(), f"{colonne} porte une valeur manquante"
        assert len(resultat.frame[colonne]) == quadrillage.n_entites


def test_les_surfaces_sont_coherentes_avec_une_intersection(
    quadrillage: CarteGeree, france: CarteGeree
) -> None:
    """La somme des surfaces d'une classe unique retombe sur l'aire de
    l'intersection calculee par l'operation `intersection`, deja testee."""
    resultat = _tabuler(quadrillage, france, champ_classe="CONTINENT")
    colonne = next(iter(resultat.report["colonnes_par_classe"].values()))
    par_tabulation = float(resultat.frame[colonne].sum())

    croisement = get("intersection").run(ctx_naire(quadrillage, france))
    par_intersection = float(croisement.frame.geometry.area.sum())

    assert par_tabulation == pytest.approx(par_intersection, rel=1e-6)


# ============================================================================ l'union, pas la somme


def test_deux_entites_de_meme_classe_s_unissent_au_lieu_de_s_additionner(
    quadrillage: CarteGeree, france: CarteGeree, carte
) -> None:
    """Le piege central : deux entites de B portant la **meme** valeur et se
    recouvrant ne doivent pas compter deux fois leur zone commune.

    La seconde couche est la France **et** son tampon, toutes deux etiquetees
    pareil. Le tampon contient la France : l'aire par classe doit donc valoir
    celle du tampon seul, jamais la somme des deux.
    """
    import pandas as pd

    tampon = get_unaire("tampon").run(ctx_unaire(france, {"distance_m": 50_000}))
    empile = pd.concat([frame_de(france), tampon.frame], ignore_index=True)
    empile["CONTINENT"] = "Europe"
    couple = carte(
        gpd.GeoDataFrame(empile, geometry=frame_de(france).geometry.name, crs=frame_de(france).crs),
        france.schema,
        "france_et_tampon",
    )

    resultat = _tabuler(quadrillage, couple, champ_classe="CONTINENT")
    colonne = resultat.report["colonnes_par_classe"]["Europe"]
    par_tabulation = float(resultat.frame[colonne].sum())

    seul_tampon = carte(tampon.frame, france.schema, "tampon")
    reference = get("intersection").run(ctx_naire(quadrillage, seul_tampon))
    aire_tampon = float(reference.frame.geometry.area.sum())

    assert par_tabulation == pytest.approx(aire_tampon, rel=1e-6)
    aire_france = float(frame_de(france).geometry.area.sum())
    assert par_tabulation < aire_tampon + aire_france, "la zone commune a ete comptee deux fois"


def test_dupliquer_une_entite_ne_change_rien(
    quadrillage: CarteGeree, pays: CarteGeree, carte
) -> None:
    """**La propriete sur laquelle repose la surete sous le decoupage.**

    L'accumulateur est une union de geometries, donc idempotent : une meme
    entite de B rencontree deux fois -- ce qui arrive des que le voisinage
    charge par le pilote couvre plusieurs sous-cartes -- donne exactement le
    meme resultat. Un accumulateur qui additionnerait des aires, lui,
    exigerait une deduplication prealable.
    """
    import pandas as pd

    avant = _tabuler(quadrillage, pays, champ_classe="CONTINENT")
    double = gpd.GeoDataFrame(
        pd.concat([frame_de(pays), frame_de(pays)], ignore_index=True),
        geometry=frame_de(pays).geometry.name,
        crs=frame_de(pays).crs,
    )
    apres = _tabuler(
        quadrillage, carte(double, pays.schema, "pays_x2"), champ_classe="CONTINENT"
    )

    assert set(avant.report["colonnes_par_classe"]) == set(apres.report["colonnes_par_classe"])
    for colonne in avant.report["colonnes_par_classe"].values():
        assert float(apres.frame[colonne].sum()) == pytest.approx(
            float(avant.frame[colonne].sum()), rel=1e-9
        )


# ============================================================================ les refus


def test_refuse_au_dela_du_plafond_en_donnant_le_compte_reel(
    quadrillage: CarteGeree, pays: CarteGeree
) -> None:
    """177 pays, pour un plafond de 50 : le refus porte le compte reel, il ne
    tronque pas a 50 colonnes."""
    with pytest.raises(MappingError, match=r"177 valeurs distinctes"):
        _tabuler(quadrillage, pays, champ_classe="ADMIN")


def test_le_plafond_est_bas_a_dessein() -> None:
    assert PLAFOND_CLASSES == 50


def test_refuse_deux_valeurs_qui_donnent_la_meme_colonne(
    quadrillage: CarteGeree, pays: CarteGeree, carte
) -> None:
    """Accents, casse et ponctuation sont normalises : deux valeurs qui s'y
    confondent font refuser en les nommant toutes les deux, plutot que de
    suffixer en silence."""
    frame = frame_de(pays).copy()
    frame.loc[frame["ADMIN"] == "France", "CONTINENT"] = "Zone A"
    frame.loc[frame["ADMIN"] == "Spain", "CONTINENT"] = "zone-a"
    ambigu = carte(frame, pays.schema, "ambigu")

    with pytest.raises(MappingError, match=r"la meme colonne"):
        _tabuler(quadrillage, ambigu, champ_classe="CONTINENT")


def test_refuse_un_crs_non_projete(quadrillage: CarteGeree, pays_4326: CarteGeree) -> None:
    """Une surface en degres carres n'a aucun sens : le refus vient de
    `require_metric`, partage avec les autres operations metriques."""
    with pytest.raises(MappingError):
        _tabuler(pays_4326, pays_4326, champ_classe="CONTINENT")


def test_refuse_un_champ_de_classe_inconnu(
    quadrillage: CarteGeree, pays: CarteGeree
) -> None:
    with pytest.raises(MappingError, match=r"Champs réels"):
        _tabuler(quadrillage, pays, champ_classe="COLONNE_INEXISTANTE")


# ============================================================================ valeurs manquantes


def test_les_valeurs_manquantes_forment_une_classe_nommee(
    quadrillage: CarteGeree, pays: CarteGeree, carte
) -> None:
    """Les ecarter ferait mentir la couverture : un polygone couvert par une
    donnee non renseignee parait alors non couvert. La classe existe, elle est
    nommee, et sa surface se lit."""
    frame = frame_de(pays).copy()
    frame.loc[frame["ADMIN"] == "France", "CONTINENT"] = None
    lacunaire = carte(frame, pays.schema, "lacunaire")

    resultat = _tabuler(quadrillage, lacunaire, champ_classe="CONTINENT")
    correspondance = resultat.report["colonnes_par_classe"]
    assert CLASSE_SANS_VALEUR in correspondance
    colonne = correspondance[CLASSE_SANS_VALEUR]
    assert float(resultat.frame[colonne].sum()) > 0, (
        "la France sans attribut recoupe le quadrillage : sa surface doit se lire"
    )


# ============================================================================ le rapport


def test_le_rapport_porte_la_couverture_et_son_unite(
    quadrillage: CarteGeree, pays: CarteGeree
) -> None:
    """Le taux de couverture est le vrai livrable du rapport : il dit d'un coup
    si les deux couches se parlent, ce qu'aucune colonne de surface ne montre."""
    rapport = _tabuler(quadrillage, pays, champ_classe="CONTINENT").report
    assert rapport["unite_surface"] == "m2"
    assert 0.0 <= rapport["couverture_min"] <= rapport["couverture_mediane"]
    assert rapport["couverture_mediane"] <= rapport["couverture_max"]
    assert rapport["couverture_max"] <= 1.0 + 1e-6, (
        "des classes disjointes ne peuvent pas couvrir plus que l'aire de l'entite"
    )
    assert rapport["n_sommes_superieures_a_l_aire"] == 0


def test_le_recouvrement_entre_classes_se_compte_sans_etre_refuse(
    france: CarteGeree,
    carte,
) -> None:
    """Des classes qui se recouvrent entre elles ne sont pas une panne : c'est
    une propriete de la donnee. Elle se compte et s'avertit, parce qu'un
    lecteur qui additionnerait les colonnes depasserait 100 %.

    **La cible est la France elle-meme, et non le quadrillage.** Le detecteur
    compare la somme des surfaces a l'aire de **l'entite ciblee** : sur une
    cellule de grille, deux classes superposees couvrant chacune un cinquieme
    de la cellule ne font toujours que deux cinquiemes, et rien ne depasse.
    En ciblant la France, qui est entierement contenue dans son propre tampon,
    la somme vaut exactement deux fois son aire -- le depassement est garanti
    par la geometrie, pas par un choix de valeurs.
    """
    import pandas as pd

    tampon = get_unaire("tampon").run(ctx_unaire(france, {"distance_m": 50_000}))
    empile = pd.concat([frame_de(france), tampon.frame], ignore_index=True)
    empile["CONTINENT"] = ["dedans", "autour"]
    superposees = carte(
        gpd.GeoDataFrame(empile, geometry=frame_de(france).geometry.name, crs=frame_de(france).crs),
        france.schema,
        "superposees",
    )

    resultat = _tabuler(france, superposees, champ_classe="CONTINENT")
    assert resultat.report["n_sommes_superieures_a_l_aire"] == 1
    assert resultat.report["couverture_max"] == pytest.approx(2.0, rel=1e-6), (
        "la France est couverte une fois par elle-meme et une fois par son tampon"
    )
    assert any("se recouvrent entre elles" in a for a in resultat.warnings)
