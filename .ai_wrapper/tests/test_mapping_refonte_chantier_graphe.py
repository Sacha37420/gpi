"""`chantier_graphe.graphe_depuis_structure` (arbitrage n°4, §4.3) : la
disposition d'un chantier, calculée sur la même structure canonique que le
texte et l'empreinte -- jamais une reconstruction séparée.

Sur le chantier réel de `test_mapping_refonte_chantier.py`
(`centroide` puis `tampon`, huit communes françaises réelles) : ce module ne
refait pas la couverture de `Chantier`/`construire()`, il vérifie seulement ce
que la disposition ajoute par-dessus une structure déjà correcte.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.mapping import chantier_graphe
from aiw.mapping.chantier import (
    Chantier,
    EtapeChantier,
    SortieChantier,
    SourceVecteur,
    construire,
)
from aiw.mapping.chantier_graphe import graphe_depuis_structure
from aiw.security.paths import WorkspaceGuard

_DONNEES = Path(__file__).resolve().parent / "donnees"
_COMMUNES = _DONNEES / "points_communes.geojson"
_CRS_FRANCE = "EPSG:2154"


@pytest.fixture(autouse=True)
def aiw_home_isole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))


@pytest.fixture
def espace(tmp_path: Path) -> Path:
    dossier = tmp_path / "espace_utilisateur"
    dossier.mkdir()
    return dossier


def _source_communes() -> SourceVecteur:
    return SourceVecteur(nom="communes", chemin=_COMMUNES, display_path="points_communes.geojson")


def _chantier_centroide_tampon(destination: Path) -> Chantier:
    etape_centroide = EtapeChantier(
        nom_sortie="centres", famille="unaire", operation="centroide", entrees=("communes",)
    )
    etape_tampon = EtapeChantier(
        nom_sortie="zones",
        famille="unaire",
        operation="tampon",
        entrees=("centres",),
        params={"distance_m": 500.0},
    )
    sortie = SortieChantier(layer_id="zones", chemin=destination, display_path="zones.gpkg")
    return Chantier(
        working_crs=_CRS_FRANCE,
        sources=(_source_communes(),),
        etapes=(etape_centroide, etape_tampon),
        sortie=sortie,
    )


def test_positionne_une_boite_par_source_etape_et_sortie(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    graphe = graphe_depuis_structure(construit.structure)

    assert graphe is not None
    ids = {noeud["id"] for noeud in graphe["noeuds"]}
    assert ids == {"communes", "centres", "zones", chantier_graphe._ID_SORTIE}


def test_relie_source_etapes_et_sortie_dans_l_ordre_du_chantier(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    graphe = graphe_depuis_structure(construit.structure)
    assert graphe is not None

    # Les points de chaque arête relient effectivement les deux boîtes visées
    # -- pas seulement leur nombre : une arête "correcte" mais mal routée
    # traverserait les boîtes qu'elle est censée éviter.
    par_id = {noeud["id"]: noeud for noeud in graphe["noeuds"]}
    assert len(graphe["aretes"]) == 3  # communes->centres, centres->zones, zones->sortie

    # Un chantier en haut_bas descend : chaque rang produit par
    # `flow.assigner_rangs` a un `y` strictement supérieur au précédent.
    y_communes = par_id["communes"]["y"]
    y_centres = par_id["centres"]["y"]
    y_zones = par_id["zones"]["y"]
    y_sortie = par_id[chantier_graphe._ID_SORTIE]["y"]
    assert y_communes < y_centres < y_zones < y_sortie


def test_les_formes_refletent_le_role_de_chaque_noeud(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    graphe = graphe_depuis_structure(construit.structure)
    assert graphe is not None
    par_id = {noeud["id"]: noeud for noeud in graphe["noeuds"]}

    assert par_id["communes"]["forme"] == "debut"
    assert par_id["centres"]["forme"] == "action"
    assert par_id["zones"]["forme"] == "action"
    assert par_id[chantier_graphe._ID_SORTIE]["forme"] == "fin"


def test_est_deterministe_sur_la_meme_structure(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    premier = graphe_depuis_structure(construit.structure)
    second = graphe_depuis_structure(construit.structure)

    assert premier == second


def test_une_sortie_exportee_sans_aucune_etape_reste_dessinable(espace: Path) -> None:
    """Chantier à zéro étape (source exportée telle quelle) : la sortie
    désigne directement le nom de la source -- pas celui d'une étape."""
    guard = WorkspaceGuard(espace)
    sortie = SortieChantier(
        layer_id="communes", chemin=espace / "communes.gpkg", display_path="communes.gpkg"
    )
    chantier = Chantier(
        working_crs=_CRS_FRANCE, sources=(_source_communes(),), etapes=(), sortie=sortie
    )
    construit = construire(chantier, guard, project_dir=None)

    graphe = graphe_depuis_structure(construit.structure)

    assert graphe is not None
    ids = {noeud["id"] for noeud in graphe["noeuds"]}
    assert ids == {"communes", chantier_graphe._ID_SORTIE}
    assert len(graphe["aretes"]) == 1


def test_une_structure_malformee_rend_none_plutot_que_de_lever() -> None:
    """Condition n°1 du §4.3 : un échec de dessin ne doit jamais empêcher la
    validation textuelle. `graphe_depuis_structure` ne doit donc jamais
    laisser remonter d'exception, quelle que soit l'entrée."""
    assert graphe_depuis_structure({}) is None
    assert graphe_depuis_structure({"sources": [], "etapes": [], "sortie": {}}) is None


def _tient(ligne: str) -> bool:
    from aiw.graphics import flow
    from aiw.graphics.svg import largeur_texte
    from aiw.graphics.theme import TAILLE_TEXTE

    return largeur_texte(ligne, TAILLE_TEXTE) <= flow.LARGEUR_NOEUD - 24


def test_aucune_ligne_ne_deborde_de_sa_boite(espace: Path) -> None:
    """Le défaut d'origine : le `report` entier dans une boîte de 190 px, ses
    lignes excédentaires recollées dans la dernière, qui débordait sur la
    boîte suivante. Chaque ligne de chaque boîte doit tenir, 4 lignes au plus."""
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    graphe = graphe_depuis_structure(construit.structure)
    assert graphe is not None
    for noeud in graphe["noeuds"]:
        assert 1 <= len(noeud["lignes"]) <= 4, noeud
        for ligne in noeud["lignes"]:
            assert _tient(ligne), (noeud["id"], ligne)


def test_une_boite_d_etape_resume_au_lieu_de_recopier_le_report(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    graphe = graphe_depuis_structure(construit.structure)
    assert graphe is not None
    zones = " ".join(next(n for n in graphe["noeuds"] if n["id"] == "zones")["lignes"])
    assert "tampon" in zones
    assert "distance_m = 500" in zones
    assert "entités" in zones
    assert "sous_cartes_visitees" not in zones  # le détail reste dans le texte


def test_un_nom_de_fichier_sans_espace_se_coupe_dans_la_boite() -> None:
    lignes = chantier_graphe.lignes_bornees("TRACC_Q50_GWL15_mailles_voronoi_densifiees.geojson — .geojson")
    assert all(_tient(ligne) for ligne in lignes)
    assert "".join(lignes).replace(" ", "").startswith("TRACC_Q50_GWL15_mailles")


def test_un_libelle_trop_long_se_termine_par_une_ellipse() -> None:
    lignes = chantier_graphe.lignes_bornees("mot " * 200)
    assert len(lignes) == 4
    assert lignes[-1].endswith("…")
    assert all(_tient(ligne) for ligne in lignes)


def test_un_chantier_plus_grand_que_le_plafond_de_graphicsconfig_rend_none(
    espace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un chantier légitime ne dépassera pas 120 noeuds en pratique, mais le
    refus de `flow.check_graphe` doit se dégrader en `None`, pas en exception,
    au même titre qu'une structure malformée."""
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    class _PlafondMinuscule:
        max_noeuds = 1
        max_aretes = 1

    monkeypatch.setattr(chantier_graphe, "GraphicsConfig", lambda: _PlafondMinuscule())

    assert graphe_depuis_structure(construit.structure) is None
