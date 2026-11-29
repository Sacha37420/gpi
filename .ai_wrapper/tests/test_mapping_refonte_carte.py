"""`CarteGeree` et `CarteRaster` : construction depuis des fichiers réels.

**Côté vecteur, l'entrée est `CarteGeree`** : `CarteVecteur` ne se construit
plus directement, et c'est délibéré (voir la docstring de `carte_vecteur`).
Les assertions qui portent sur une couche chargée passent donc par
`charger()`, qui est le seul chemin vers elle.


Sur des fichiers réels, pas des fixtures fabriquées par geopandas/rasterio
(to_do §3.4 : « une fixture fabriquée par la bibliothèque qu'on enveloppe ne
prouve rien sur les fichiers que l'utilisateur apporte »).

- `points_communes.geojson` — fixture déjà présente dans le dépôt (huit
  communes françaises réelles, WGS84, un champ `population` avec une valeur
  manquante volontaire sur Rennes). Sert aux tests de chargement réussi :
  toutes les communes tiennent dans le domaine du Lambert 93.
- Le shapefile Natural Earth (domaine public, 177 pays, 168 champs
  producteur, sans `.cpg`) est commité dans `tests/donnees/`. Il sert à un
  test différent : ce fichier couvre le monde entier, Antarctique comprise
  (jusqu'à -90°), et **aucun CRS projeté standard n'a un domaine qui va
  jusqu'au pôle** — vérifié en exécutant la suite : EPSG:3857 (Web Mercator,
  85,06°) le refuse encore. C'est un vrai cas où le garde-fou de domaine
  doit se déclencher, pas un défaut à contourner.
- Le masque catégoriel Copernicus DEM (domaine public, sans `nodata`
  déclaré, tuile sur Paris) est commité pour les tests raster.
- Le DEM continu (46 Mo) n'est, lui, pas commité — trop gros pour un dépôt
  git. Le test qui l'utilise se saute proprement si le fichier n'est pas
  présent localement (`.aiw-downloads/`, hors du dépôt).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.mapping.carte_geree import CarteGeree
from aiw.mapping.carte_raster import CarteRaster
from aiw.mapping.carte_vecteur import CarteVecteur
from aiw.mapping.crs import CodeEPSG
from aiw.security.paths import WorkspaceGuard

_DONNEES = Path(__file__).resolve().parent / "donnees"
_COMMUNES = _DONNEES / "points_communes.geojson"
_SHP_MONDIAL = _DONNEES / "ne_110m_admin_0_countries.shp"
_WBM = _DONNEES / "copernicus_dem_wbm_n48_e002.tif"
_DEM_NON_COMMITE = (
    Path(__file__).resolve().parents[2]
    / ".aiw-downloads"
    / "Copernicus_DSM_COG_10_N48_00_E002_00_DEM.tif"
)

_CRS_FRANCE = "EPSG:2154"


def _sidecars_shp(chemin: Path) -> dict[str, Path]:
    return {
        suffixe: voisin
        for suffixe in (".dbf", ".shx", ".prj")
        if (voisin := chemin.with_suffix(suffixe)).exists()
    }


def _charger_communes(dossier: Path, **kwargs: object) -> CarteGeree:
    parametres: dict[str, object] = {
        "gardien_travail": WorkspaceGuard(dossier),
        "prefixe": "communes",
        "layer_id": "communes",
        "display_path": "points_communes.geojson",
        "working_crs": _CRS_FRANCE,
    }
    parametres.update(kwargs)
    return CarteGeree.depuis_fichier(_COMMUNES, **parametres)  # type: ignore[arg-type]


# ================================================================ CarteGeree


def test_depuis_fichier_reel_charge_les_communes(tmp_path: Path) -> None:
    carte = _charger_communes(tmp_path)
    assert carte.n_entites == 8
    assert carte.crs == CodeEPSG.travail(_CRS_FRANCE)
    assert set(carte.colonnes()) >= {"nom", "population"}
    assert carte.charger(carte.emprise()).geometry_types == ["Point"]


def test_une_petite_couche_n_est_pas_decoupee(tmp_path: Path) -> None:
    """Huit points ne justifient aucune grille : la branche legere les range
    en une sous-carte, et le dit."""
    carte = _charger_communes(tmp_path)
    assert carte.est_decoupee is False
    assert len(carte.sous_cartes) == 1
    assert carte.sous_cartes[0].chemin.exists()


def test_columns_est_un_alias_exact_de_colonnes(tmp_path: Path) -> None:
    """Ajouté au lot 4 : `_common.boolean_mask` appelle `ref.columns()` par
    duck-typing (nom exact de `LayerRef.columns()`) -- sans cet alias,
    `filter_attributs` (operations_attributaires.py) lèverait `AttributeError`
    en réutilisant cette fonction telle quelle."""
    carte = _charger_communes(tmp_path)
    morceau = carte.charger(carte.emprise())
    assert morceau.columns() == morceau.colonnes()
    assert morceau.frame.geometry.name not in morceau.columns()


def test_lignee_porte_la_source_reelle(tmp_path: Path) -> None:
    carte = _charger_communes(tmp_path)
    assert len(carte.lineage.sources) == 1
    source = carte.lineage.sources[0]
    assert source["kind"] == "fichier"
    assert source["reference"] == "points_communes.geojson"
    assert source["digest"].startswith("sha256:")
    assert carte.lineage.crs["travail"] == _CRS_FRANCE
    assert carte.lineage.crs["natif"] == "EPSG:4326"
    assert "reprojection" in carte.lineage.crs["methode"]


def test_identifiant_d_origine_est_assigne_une_fois(tmp_path: Path) -> None:
    """L'identifiant que la refusion emploiera : pose a la lecture, avant
    toute decoupe, et unique par entite d'origine."""
    import geopandas as gpd

    from aiw.mapping.carte_geree import CHAMP_ID_ORIGINE

    carte = _charger_communes(tmp_path)
    frame = gpd.read_file(str(carte.sous_cartes[0].chemin))
    assert CHAMP_ID_ORIGINE in frame.columns
    assert frame[CHAMP_ID_ORIGINE].nunique() == carte.n_entites


def test_role_inconnu_est_refuse(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="Rôle de couche inconnu"):
        _charger_communes(tmp_path, role="invente")


def test_refuser_si_fond_de_plan_est_muet_sur_une_couche_de_donnees(tmp_path: Path) -> None:
    carte = _charger_communes(tmp_path)
    carte.refuser_si_fond_de_plan(operation="tampon")  # ne doit pas lever


def test_refuser_si_fond_de_plan_leve_sans_rien_charger(tmp_path: Path) -> None:
    """Le refus se lit sur le role, pas sur les pixels : un fond de plan se
    refuse sans qu'aucune sous-carte n'entre en memoire."""
    carte = _charger_communes(tmp_path, role="fond_de_plan")
    with pytest.raises(Exception, match="fond de plan"):
        carte.refuser_si_fond_de_plan(operation="tampon")
    assert carte.n_chargees == 0


def test_valeur_manquante_reste_manquante(tmp_path: Path) -> None:
    """Rennes porte une population nulle dans le fichier reel : elle doit le
    rester, jamais etre comblee (to_do, garanties d'entree)."""
    import pandas as pd

    carte = _charger_communes(tmp_path)
    colonne = next(c["name"] for c in carte.schema if c["source_name"] == "population")
    frame = carte.charger(carte.emprise()).frame
    assert pd.isna(frame.loc[frame["nom"] == "Rennes", colonne]).all()


def test_une_carte_vecteur_ne_se_construit_pas_directement() -> None:
    """Le verrou, verifie sur lui-meme. Qui peut construire une `CarteVecteur`
    peut charger un fichier entier sans que personne ait mesure sa taille --
    c'est exactement ce que la refonte ferme."""
    import geopandas as gpd

    from aiw.mapping.primitives.lineage import Lineage

    frame = gpd.GeoDataFrame(geometry=gpd.points_from_xy([0], [0]), crs="EPSG:2154")
    with pytest.raises(Exception, match="ne se construit pas directement"):
        CarteVecteur(
            layer_id="clandestine",
            role="donnee",
            crs=CodeEPSG.travail("EPSG:2154"),
            frame=frame,
            schema=[],
            lineage=Lineage(),
        )


def test_un_fichier_mondial_deborde_de_tout_crs_projete_standard(tmp_path: Path) -> None:
    """Cas reel, pas fabrique : ce shapefile couvre l'Antarctique jusqu'au pole,
    et aucun CRS projete standard n'a un domaine qui va jusque-la. Le garde-fou
    de domaine doit refuser plutot que produire une reprojection fausse."""
    with pytest.raises(Exception, match="domaine de validite"):
        CarteGeree.depuis_fichier(
            _SHP_MONDIAL,
            gardien_travail=WorkspaceGuard(tmp_path),
            prefixe="pays",
            layer_id="pays",
            display_path="ne_110m_admin_0_countries.shp",
            working_crs="EPSG:3857",  # le plus permissif des CRS projetes standard
            sidecars=_sidecars_shp(_SHP_MONDIAL),
        )


# =============================================================== CarteRaster


def _charger_wbm(**kwargs: object) -> CarteRaster:
    parametres: dict[str, object] = {
        "layer_id": "masque_eau",
        "display_path": "copernicus_dem_wbm_n48_e002.tif",
        "working_crs": _CRS_FRANCE,
        "spec": {"type_donnee": "categoriel"},
        "max_pixels": 50_000_000,
        "max_bytes": 200 * 1024 * 1024,
        "default_resampling": {"continu": "bilinear", "categoriel": "nearest"},
    }
    parametres.update(kwargs)
    return CarteRaster.depuis_fichier(_WBM, **parametres)  # type: ignore[arg-type]


def test_depuis_fichier_reel_charge_le_masque_categoriel() -> None:
    carte = _charger_wbm(
        spec={"type_donnee": "categoriel", "nodata": {"valeur": 0, "origine": "utilisateur"}}
    )
    assert carte.kind == "categoriel"
    assert carte.n_bands == 1
    assert carte.crs == CodeEPSG.travail(_CRS_FRANCE)


def test_raster_sans_nodata_declare_avertit_reellement() -> None:
    carte = _charger_wbm()  # pas de nodata declare dans spec
    assert any("nodata" in w for w in carte.warnings)
    assert carte.raster.nodata is None


@pytest.mark.skipif(
    not _DEM_NON_COMMITE.exists(),
    reason="DEM continu (46 Mo) non commite -- present seulement sur la machine de dev",
)
def test_depuis_fichier_reel_charge_le_dem_continu() -> None:
    carte = CarteRaster.depuis_fichier(
        _DEM_NON_COMMITE,
        layer_id="altitude",
        display_path="Copernicus_DSM_COG_10_N48_00_E002_00_DEM.tif",
        working_crs=_CRS_FRANCE,
        spec={"type_donnee": "continu"},
        max_pixels=50_000_000,
        max_bytes=200 * 1024 * 1024,
        default_resampling={"continu": "bilinear", "categoriel": "nearest"},
    )
    assert carte.kind == "continu"
    assert carte.n_bands == 1


def test_role_inconnu_est_refuse_cote_raster() -> None:
    with pytest.raises(Exception, match="Rôle de couche inconnu"):
        _charger_wbm(role="invente")
