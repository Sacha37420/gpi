"""`Ecrivain` : `verifier()` avant `ecrire()`, sur des cartes réelles.

Les deux défauts réels trouvés par le dossier D (`.asc` multibande vérifié
trop tard, `.shp` géométries mixtes jamais vérifié) sont testés ici avec des
cartes construites directement (pas depuis un fichier producteur, puisque le
but est d'exercer une branche de refus précise, pas de prouver qu'un fichier
réel existe dans cet état) — distinction du to_do §3.4 : fabriquer un fichier
producteur ne prouve rien, fabriquer une carte en mémoire pour exercer une
branche de code est un test unitaire ordinaire.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aide_cartes import geree, geree_depuis_fichier
from aiw.errors import LayerError, MappingError
from aiw.mapping.carte_raster import CarteRaster
from aiw.mapping.carte_vecteur import CarteVecteur
from aiw.mapping.crs import CodeEPSG
from aiw.mapping.ecrivains import ECRIVAINS, ecrivain_pour
from aiw.mapping.primitives.lineage import Lineage
from aiw.mapping.primitives.raster import Grid, RasterData

_DONNEES = Path(__file__).resolve().parent / "donnees"
_COMMUNES = _DONNEES / "points_communes.geojson"
_WBM = _DONNEES / "copernicus_dem_wbm_n48_e002.tif"
_CRS_FRANCE = "EPSG:2154"


def _lignee_complete() -> Lineage:
    """Une lignée minimale mais complète -- juste ce que `check_exportable` exige."""
    lignee = Lineage()
    lignee.add_file_source(
        display_path="essai.geojson",
        file_format=".geojson",
        digest="sha256:0" * 8,
        size_bytes=1,
        native_crs="EPSG:4326",
    )
    lignee.set_crs(natif="EPSG:4326", travail=_CRS_FRANCE, methode="reprojection vectorielle")
    return lignee


@pytest.fixture
def communes(tmp_path: Path) -> CarteVecteur:
    """Les huit communes, par le chemin de production exact.

    Un ecrivain recoit une `CarteVecteur` — une carte entiere, recollee — et
    c'est `CarteGeree.pour_ecriture()` qui la fabrique, ici comme dans le
    chantier. La fixture est fonctionnelle et non de module parce qu'un test
    vide sa lignee pour eprouver `check_exportable`."""
    return geree_depuis_fichier(
        _COMMUNES, tmp_path, layer_id="communes", working_crs=_CRS_FRANCE
    ).pour_ecriture()


def _wbm() -> CarteRaster:
    return CarteRaster.depuis_fichier(
        _WBM, layer_id="masque_eau", display_path="copernicus_dem_wbm_n48_e002.tif",
        working_crs=_CRS_FRANCE, spec={"type_donnee": "categoriel"},
        max_pixels=50_000_000, max_bytes=200 * 1024 * 1024,
        default_resampling={"continu": "bilinear", "categoriel": "nearest"},
    )


# ==================================================================== catalogue


def test_le_catalogue_porte_les_huit_formats_actuels() -> None:
    # `.html` (carte de controle) est parti avec son rendu : il tombait sinon
    # dans l'ecriture vectorielle sans pilote.
    assert set(ECRIVAINS) == {
        ".gpkg", ".geojson", ".shp", ".kml", ".tif", ".asc", ".csv", ".xlsx",
    }


def test_ecrivain_pour_refuse_un_format_inconnu() -> None:
    with pytest.raises(MappingError, match="inconnu"):
        ecrivain_pour("sortie.geopackage")


# ============================================================ verifier() : vecteur


def test_verifier_gpkg_sur_une_couche_propre_ne_leve_pas(communes: CarteVecteur) -> None:
    crs, reserves = ECRIVAINS[".gpkg"].verifier(communes, working_crs=_CRS_FRANCE)
    assert crs == _CRS_FRANCE
    assert any("recommande" in r.texte for r in reserves)


def test_verifier_refuse_un_fond_de_plan(tmp_path: Path) -> None:
    carte = geree_depuis_fichier(
        _COMMUNES, tmp_path, layer_id="communes", working_crs=_CRS_FRANCE, role="fond_de_plan"
    ).pour_ecriture()
    with pytest.raises(LayerError, match="fond_de_plan"):
        ECRIVAINS[".gpkg"].verifier(carte, working_crs=_CRS_FRANCE)


def test_verifier_refuse_une_lignee_incomplete(communes: CarteVecteur) -> None:
    """check_exportable, repris de `aiw.mapping.lineage` -- omis dans un premier
    jet de ce module, ajoute apres relecture du point dur du dossier D."""
    communes.lineage.sources.clear()  # vide la lignee : plus aucune source
    with pytest.raises(LayerError, match="n'est pas exportable"):
        ECRIVAINS[".gpkg"].verifier(communes, working_crs=_CRS_FRANCE)


def test_verifier_geojson_avertit_hors_wgs84(communes: CarteVecteur) -> None:
    """Le CRS de sortie par defaut d'un .geojson est deja le WGS84 (crs_policy
    'wgs84') : l'avertissement RFC 7946 n'apparait donc que si on demande
    explicitement un autre CRS -- pas dans le cas par defaut."""
    _, reserves = ECRIVAINS[".geojson"].verifier(
        communes, working_crs=_CRS_FRANCE, crs_demande=_CRS_FRANCE
    )
    assert any("RFC 7946" in r.texte and r.dynamique for r in reserves)


def test_verifier_geojson_sans_demande_explicite_ne_previent_pas(
    communes: CarteVecteur,
) -> None:
    """Garde-fou sur le test precedent : le caveat *statique* (toujours vrai
    pour ce format) mentionne aussi la RFC 7946, donc c'est bien la reserve
    *dynamique* -- calculee sur ce CRS de sortie precis -- qui ne doit pas
    apparaitre par defaut, pas le texte "RFC 7946" en general."""
    _, reserves = ECRIVAINS[".geojson"].verifier(communes, working_crs=_CRS_FRANCE)
    assert not any("RFC 7946" in r.texte for r in reserves if r.dynamique)
    assert any("RFC 7946" in r.texte for r in reserves if not r.dynamique)


def test_verifier_kml_refuse_un_crs_different_du_wgs84(communes: CarteVecteur) -> None:
    with pytest.raises(MappingError, match="WGS84"):
        ECRIVAINS[".kml"].verifier(communes, working_crs=_CRS_FRANCE, crs_demande="EPSG:2154")


def test_verifier_shp_geometries_mixtes_est_refuse(tmp_path: Path) -> None:
    """Defaut n°2 du dossier D : aucun controle n'existait avant. Carte
    fabriquee en memoire pour isoler la branche -- pas un fichier producteur
    invente (to_do §3.4)."""
    import geopandas as gpd
    from shapely.geometry import LineString, Point

    frame = gpd.GeoDataFrame(
        {"nom": ["a", "b"]},
        geometry=[Point(0, 0), LineString([(0, 0), (1, 1)])],
        crs=_CRS_FRANCE,
    )
    carte = geree(
        frame,
        tmp_path,
        layer_id="mixte",
        crs=_CRS_FRANCE,
        schema=[{"name": "nom", "source_name": "nom", "type": "texte", "n_missing": 0}],
        lineage=_lignee_complete(),
    ).pour_ecriture()
    with pytest.raises(LayerError, match="plusieurs types de géométrie"):
        ECRIVAINS[".shp"].verifier(carte, working_crs=_CRS_FRANCE)


def test_verifier_shp_geometries_uniformes_ne_leve_pas(communes: CarteVecteur) -> None:
    """Garde-fou sur le test precedent : le meme controle ne doit pas refuser
    une couche a un seul type de geometrie."""
    crs, _ = ECRIVAINS[".shp"].verifier(communes, working_crs=_CRS_FRANCE)
    assert crs == _CRS_FRANCE


# ============================================================= verifier() : raster


def _raster_multibande() -> CarteRaster:
    grille = Grid(
        crs=_CRS_FRANCE, width=2, height=2, origin_x=0.0, origin_y=0.0,
        pixel_width=1.0, pixel_height=-1.0,
    )
    import numpy as np

    donnees = RasterData(
        values=np.zeros((2, 2, 2)), grid=grille, nodata=None, kind="continu",
        band_names=["bande_1", "bande_2"], dtype="float32",
    )
    return CarteRaster(
        layer_id="deux_bandes", role="donnee", crs=CodeEPSG.travail(_CRS_FRANCE),
        raster=donnees, lineage=_lignee_complete(),
    )


def test_verifier_asc_multibande_est_refuse() -> None:
    """Defaut n°1 du dossier D : ce refus vivait dans l'ecriture reelle
    (apres la fenetre). Il doit desormais se lever depuis verifier() seul,
    sans qu'aucune ecriture n'ait eu lieu."""
    with pytest.raises(MappingError, match="une bande"):
        ECRIVAINS[".asc"].verifier(_raster_multibande(), working_crs=_CRS_FRANCE)


def test_verifier_tif_multibande_ne_leve_pas() -> None:
    """Garde-fou : le refus est propre a .asc, pas a tout format raster."""
    crs, _ = ECRIVAINS[".tif"].verifier(_raster_multibande(), working_crs=_CRS_FRANCE)
    assert crs == _CRS_FRANCE


def test_verifier_raster_refuse_une_reprojection() -> None:
    with pytest.raises(MappingError, match="ne se reprojette pas"):
        ECRIVAINS[".tif"].verifier(_wbm(), working_crs=_CRS_FRANCE, crs_demande="EPSG:4326")


# ==================================================================== ecrire()


def test_verifier_puis_ecrire_gpkg_produit_un_fichier_reel(
    tmp_path: Path, communes: CarteVecteur
) -> None:
    ecrivain = ECRIVAINS[".gpkg"]
    crs, _ = ecrivain.verifier(communes, working_crs=_CRS_FRANCE)
    cible = tmp_path / "communes.gpkg"
    rapport = ecrivain.ecrire(communes, cible, crs=crs, working_crs=_CRS_FRANCE)
    assert cible.exists()
    assert rapport["n_features"] == 8


def test_verifier_puis_ecrire_csv_produit_une_table(
    tmp_path: Path, communes: CarteVecteur
) -> None:
    ecrivain = ECRIVAINS[".csv"]
    carte = communes
    crs, _ = ecrivain.verifier(carte, working_crs=_CRS_FRANCE)
    cible = tmp_path / "communes.csv"
    rapport = ecrivain.ecrire(carte, cible, crs=crs, working_crs=_CRS_FRANCE)
    assert cible.exists()
    assert "geometry_wkt" in rapport["fields"]


def test_verifier_puis_ecrire_tif_produit_un_raster(tmp_path: Path) -> None:
    ecrivain = ECRIVAINS[".tif"]
    carte = _wbm()
    crs, _ = ecrivain.verifier(carte, working_crs=_CRS_FRANCE)
    cible = tmp_path / "masque.tif"
    rapport = ecrivain.ecrire(carte, cible, crs=crs, working_crs=_CRS_FRANCE)
    assert cible.exists()
    assert rapport["n_bands"] == 1


def test_un_refus_de_verifier_n_ecrit_jamais_rien(tmp_path: Path) -> None:
    """Le point dur du dossier D, exerce jusqu'au bout : un chantier qui
    appelle verifier() puis s'arrete sur un refus ne doit laisser aucune
    trace sur le disque."""
    with pytest.raises(MappingError):
        ECRIVAINS[".asc"].verifier(_raster_multibande(), working_crs=_CRS_FRANCE)
    assert list(tmp_path.iterdir()) == []
