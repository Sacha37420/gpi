"""Le `Chantier` (to_do §4.3, lot 5 — première moitié) : orchestration, texte,
empreinte — sur des fichiers réels, jamais des fixtures fabriquées par
geopandas/rasterio (to_do §3.4).

`points_communes.geojson` (huit communes françaises réelles) porte la plupart
des scénarios : un chantier complet enchaîne `centroide` puis `tampon`, tel que
la mission le suggère. `copernicus_dem_wbm_n48_e002.tif` sert au seul scénario
raster (une source exportée telle quelle, sans étape — le raster n'entre pas
encore dans les trois familles de transformations, arbitrage n°3).

`AIW_HOME` est isolé dans chaque test (autouse) : `construire()` appelle
`travail.resoudre_dossier_travail()`, qui peut retomber sur
`mapping_scratch_root()`, dérivé d'`aiw_home()`.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from aiw.errors import LayerError, MappingError
from aiw.mapping.chantier import (
    Chantier,
    EtapeChantier,
    SortieChantier,
    SourceRaster,
    SourceVecteur,
    construire,
    corps_chantier,
    executer,
    verifier_avant_execution,
)
from aiw.security.paths import WorkspaceGuard

_DONNEES = Path(__file__).resolve().parent / "donnees"
_COMMUNES = _DONNEES / "points_communes.geojson"
_WBM = _DONNEES / "copernicus_dem_wbm_n48_e002.tif"

_CRS_FRANCE = "EPSG:2154"
_CHEMIN_HORS_TEST = Path("/tmp/jamais-ecrit-x.gpkg")


@pytest.fixture(autouse=True)
def aiw_home_isole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sans ceci, le repli du dossier de travail écrirait dans le vrai
    `~/.aiw` de la machine qui exécute la suite."""
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))


@pytest.fixture
def espace(tmp_path: Path) -> Path:
    dossier = tmp_path / "espace_utilisateur"
    dossier.mkdir()
    return dossier


def _source_communes() -> SourceVecteur:
    return SourceVecteur(nom="communes", chemin=_COMMUNES, display_path="points_communes.geojson")


def _chantier_centroide_tampon(destination: Path) -> Chantier:
    """L'exemple suggéré par la mission : `centroide` puis `tampon`, chaîné."""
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


# ===================================================== validation de la forme


def test_famille_inconnue_est_refusee() -> None:
    with pytest.raises(MappingError, match="Famille d'étape inconnue"):
        EtapeChantier(nom_sortie="x", famille="bizarre", operation="tampon", entrees=("a",))


def test_nom_d_etape_deja_utilise_par_une_source_est_refuse() -> None:
    etape = EtapeChantier(
        nom_sortie="communes", famille="unaire", operation="centroide", entrees=("communes",)
    )
    sortie = SortieChantier(layer_id="communes", chemin=_CHEMIN_HORS_TEST, display_path="x.gpkg")
    with pytest.raises(LayerError, match="déjà utilisé"):
        Chantier(
            working_crs=_CRS_FRANCE, sources=(_source_communes(),), etapes=(etape,), sortie=sortie
        )


def test_arite_incorrecte_est_refusee() -> None:
    """Une opération n-aire exige exactement deux entrées nommées (lot 3) :
    une seule doit être refusée à la construction, pas à mi-parcours."""
    etape = EtapeChantier(
        nom_sortie="x", famille="naire", operation="intersection", entrees=("communes",)
    )
    sortie = SortieChantier(layer_id="x", chemin=_CHEMIN_HORS_TEST, display_path="x.gpkg")
    with pytest.raises(MappingError, match="attendue"):
        Chantier(
            working_crs=_CRS_FRANCE, sources=(_source_communes(),), etapes=(etape,), sortie=sortie
        )


def test_entree_inconnue_est_refusee_en_listant_les_cartes_disponibles() -> None:
    etape = EtapeChantier(
        nom_sortie="x", famille="unaire", operation="centroide", entrees=("fantome",)
    )
    sortie = SortieChantier(layer_id="x", chemin=_CHEMIN_HORS_TEST, display_path="x.gpkg")
    with pytest.raises(LayerError, match="inconnue à ce point") as exc:
        Chantier(
            working_crs=_CRS_FRANCE, sources=(_source_communes(),), etapes=(etape,), sortie=sortie
        )
    assert "communes" in str(exc.value)


def test_carte_raster_en_entree_d_une_operation_vectorielle_est_refusee() -> None:
    source_raster = SourceRaster(
        nom="masque_eau",
        chemin=_WBM,
        display_path="wbm.tif",
        spec={"type_donnee": "categoriel"},
        max_pixels=50_000_000,
        max_bytes=200 * 1024 * 1024,
        default_resampling={"continu": "bilinear", "categoriel": "nearest"},
    )
    etape = EtapeChantier(
        nom_sortie="x", famille="unaire", operation="centroide", entrees=("masque_eau",)
    )
    sortie = SortieChantier(layer_id="x", chemin=_CHEMIN_HORS_TEST, display_path="x.gpkg")
    with pytest.raises(MappingError, match="carte raster"):
        Chantier(
            working_crs=_CRS_FRANCE, sources=(source_raster,), etapes=(etape,), sortie=sortie
        )


def test_emprise_sur_une_operation_qui_n_en_a_pas_besoin_est_refusee() -> None:
    etape = EtapeChantier(
        nom_sortie="centres",
        famille="unaire",
        operation="centroide",
        entrees=("communes",),
        emprise={"from_layer": "communes"},
    )
    sortie = SortieChantier(layer_id="centres", chemin=_CHEMIN_HORS_TEST, display_path="x.gpkg")
    with pytest.raises(MappingError, match="ne prend pas d'emprise"):
        Chantier(
            working_crs=_CRS_FRANCE, sources=(_source_communes(),), etapes=(etape,), sortie=sortie
        )


def test_sortie_inconnue_est_refusee() -> None:
    sortie = SortieChantier(layer_id="fantome", chemin=_CHEMIN_HORS_TEST, display_path="x.gpkg")
    with pytest.raises(LayerError, match="absent du chantier"):
        Chantier(working_crs=_CRS_FRANCE, sources=(_source_communes(),), sortie=sortie)


def test_working_crs_non_metrique_est_refuse() -> None:
    sortie = SortieChantier(layer_id="communes", chemin=_CHEMIN_HORS_TEST, display_path="x.geojson")
    with pytest.raises(Exception, match="CRS de travail"):
        Chantier(working_crs="EPSG:4326", sources=(_source_communes(),), sortie=sortie)


def test_chantier_sans_source_est_refuse() -> None:
    sortie = SortieChantier(layer_id="x", chemin=_CHEMIN_HORS_TEST, display_path="x.gpkg")
    with pytest.raises(MappingError, match="au moins une source"):
        Chantier(working_crs=_CRS_FRANCE, sources=(), sortie=sortie)


# ============================================ construction reelle, bout en bout


def test_construire_calcule_reellement_avant_toute_ecriture_chez_l_utilisateur(
    espace: Path,
) -> None:
    guard = WorkspaceGuard(espace)
    destination = espace / "zones.gpkg"
    chantier = _chantier_centroide_tampon(destination)

    construit = construire(chantier, guard, project_dir=None)

    # Les cartes sont reelles : les centroides d'un point sont ce point,
    # le tampon en releve huit, un par commune.
    assert construit.cartes["centres"].n_entites == 8
    assert construit.cartes["zones"].n_entites == 8
    zones = construit.cartes["zones"]
    assert zones.charger(zones.emprise()).geometry_types == ["Polygon"]

    # Le fichier existe deja -- dans le dossier de travail, jamais chez
    # l'utilisateur : c'est la resolution retenue au §2.1 de la synthese.
    assert construit.chemin_travail.exists()
    assert construit.chemin_travail != destination
    assert not destination.exists()

    assert len(construit.empreinte) == 16
    int(construit.empreinte, 16)


def test_corps_chantier_fusionne_les_trois_gabarits_dans_l_ordre(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    destination = espace / "zones.gpkg"
    chantier = _chantier_centroide_tampon(destination)
    construit = construire(chantier, guard, project_dir=None)

    texte = corps_chantier(construit)

    position_sources = texte.index("Sources")
    position_etapes = texte.index("Étapes")
    position_sortie = texte.index("Sortie")
    assert position_sources < position_etapes < position_sortie

    assert "points_communes.geojson" in texte
    assert "centroide(communes) -> centres" in texte
    assert "tampon(centres) -> zones" in texte
    assert "n_geometries_nulles" in texte or "n_features" in texte  # l'effet chiffre reel
    assert "zones.gpkg" in texte
    assert "GeoPackage" in texte or "Format recommand" in texte  # ce que .gpkg coute (Ecrivain.verifier)


def test_corps_chantier_marque_les_valeurs_ecrites_a_la_main(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    destination = espace / "avec_champ.gpkg"
    etape = EtapeChantier(
        nom_sortie="etiquetees",
        famille="attributaire",
        operation="ajouter_champ",
        entrees=("communes",),
        params={"nom": "campagne", "valeur": "2026"},
    )
    sortie = SortieChantier(
        layer_id="etiquetees", chemin=destination, display_path="avec_champ.gpkg"
    )
    chantier = Chantier(
        working_crs=_CRS_FRANCE, sources=(_source_communes(),), etapes=(etape,), sortie=sortie
    )

    construit = construire(chantier, guard, project_dir=None)
    texte = corps_chantier(construit)

    assert "[!] valeur écrite par l'agent" in texte
    assert "2026" in texte


def test_corps_chantier_montre_la_lecture_de_chaque_source(espace: Path) -> None:
    """Ce que la lecture a décidé ou constaté -- entités, trajet du CRS -- doit
    se voir dans la fenêtre, pas seulement dans la lignée."""
    guard = WorkspaceGuard(espace)
    construit = construire(_chantier_centroide_tampon(espace / "zones.gpkg"), guard, project_dir=None)

    texte = corps_chantier(construit)

    assert f"CRS de travail : {_CRS_FRANCE}" in texte
    assert "Lecture de « communes » (points_communes.geojson)" in texte
    assert "entité(s) chargée(s)" in texte
    assert f"-> {_CRS_FRANCE}" in texte
    source = construit.structure["sources"][0]
    assert {"n_entites", "crs_trajet", "litteraux", "avertissements"} <= set(source)


def test_une_valeur_declaree_par_l_utilisateur_n_est_pas_attribuee_a_l_agent() -> None:
    from aiw.mapping.chantier import _ligne_litteral

    utilisateur = _ligne_litteral({"champ": "crs", "valeur": "EPSG:4326", "origine": "utilisateur"})
    agent = _ligne_litteral({"champ": "campagne", "valeur": "2026", "origine": "litteral"})

    assert "valeur déclarée par l'utilisateur" in utilisateur
    assert "valeur écrite par l'agent" in agent


def test_grille_resout_une_emprise_designee_par_from_layer(espace: Path) -> None:
    """Point dur n°2 : la désignation `{"from_layer": ...}` se résout contre
    le registre de cartes du chantier, sans que l'opération n'ait à le savoir."""
    guard = WorkspaceGuard(espace)
    destination = espace / "grille.gpkg"
    etape = EtapeChantier(
        nom_sortie="maillage",
        famille="unaire",
        operation="grille",
        entrees=("communes",),
        params={"maille_m": 50_000.0},
        emprise={"from_layer": "communes"},
    )
    sortie = SortieChantier(layer_id="maillage", chemin=destination, display_path="grille.gpkg")
    chantier = Chantier(
        working_crs=_CRS_FRANCE, sources=(_source_communes(),), etapes=(etape,), sortie=sortie
    )

    construit = construire(chantier, guard, project_dir=None)

    assert construit.cartes["maillage"].n_entites > 0
    assert construit.rapports_etapes[0]["report"]["emprise_origine"] == "couche communes"


def test_chantier_avec_etape_naire_apres_une_etape_unaire(espace: Path) -> None:
    """Deux familles chaînées : une `grille` (unaire) alimente une
    `jointure_spatiale` (naire) -- point dur n°1, les entrées se désignent
    par nom, à travers les familles."""
    guard = WorkspaceGuard(espace)
    destination = espace / "jointes.gpkg"
    etape_grille = EtapeChantier(
        nom_sortie="maillage",
        famille="unaire",
        operation="grille",
        entrees=("communes",),
        params={"maille_m": 50_000.0},
        emprise={"from_layer": "communes"},
    )
    etape_jointure = EtapeChantier(
        nom_sortie="jointes",
        famille="naire",
        operation="jointure_spatiale",
        entrees=("communes", "maillage"),
        params={"predicat": "intersects"},
    )
    sortie = SortieChantier(layer_id="jointes", chemin=destination, display_path="jointes.gpkg")
    chantier = Chantier(
        working_crs=_CRS_FRANCE,
        sources=(_source_communes(),),
        etapes=(etape_grille, etape_jointure),
        sortie=sortie,
    )

    construit = construire(chantier, guard, project_dir=None)

    assert construit.cartes["jointes"].n_entites == 8
    texte = corps_chantier(construit)
    assert "jointure_spatiale(communes + maillage) -> jointes" in texte


def test_chantier_avec_une_seule_source_raster_directement_exportee(espace: Path) -> None:
    """Aucune étape : la sortie est une source telle quelle -- valide, et
    couvre le chemin `CarteRaster` de bout en bout (`Ecrivain` le distingue
    déjà de `CarteVecteur` par type)."""
    guard = WorkspaceGuard(espace)
    destination = espace / "masque.tif"
    source = SourceRaster(
        nom="masque_eau",
        chemin=_WBM,
        display_path="copernicus_dem_wbm_n48_e002.tif",
        spec={"type_donnee": "categoriel", "nodata": {"valeur": 0, "origine": "utilisateur"}},
        max_pixels=50_000_000,
        max_bytes=200 * 1024 * 1024,
        default_resampling={"continu": "bilinear", "categoriel": "nearest"},
    )
    sortie = SortieChantier(layer_id="masque_eau", chemin=destination, display_path="masque.tif")
    chantier = Chantier(working_crs=_CRS_FRANCE, sources=(source,), sortie=sortie)

    construit = construire(chantier, guard, project_dir=None)
    resultat = executer(construit, construit.empreinte)

    assert destination.exists()
    assert resultat["n_bands"] == 1


# ==================================================================== executer


def test_executer_ecrit_reellement_le_fichier_chez_l_utilisateur(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    destination = espace / "zones.gpkg"
    chantier = _chantier_centroide_tampon(destination)
    construit = construire(chantier, guard, project_dir=None)

    resultat = executer(construit, construit.empreinte)

    assert destination.exists()
    assert resultat["chemin"] == str(destination)
    assert resultat["n_features"] == 8


def test_executer_refuse_si_la_structure_a_change_depuis_l_affichage(espace: Path) -> None:
    guard = WorkspaceGuard(espace)
    destination = espace / "zones.gpkg"
    chantier = _chantier_centroide_tampon(destination)
    construit = construire(chantier, guard, project_dir=None)
    empreinte_affichee = construit.empreinte

    # Simule une etape modifiee entre l'affichage (la fenetre qui montrerait
    # corps_chantier()) et l'execution -- exactement ce que l'interdit n9 vise.
    construit.structure["etapes"][1]["applied"]["distance_m"] = 999.0

    with pytest.raises(MappingError, match="Empreinte de chantier invalide"):
        executer(construit, empreinte_affichee)
    assert not destination.exists()


def test_verifier_avant_execution_mord_sur_une_structure_persistee_mutee(espace: Path) -> None:
    """**Le test explicitement demandé par la mission** : construire un
    chantier, calculer son empreinte, muter la structure PERSISTÉE (une
    copie -- ce qu'un futur mécanisme de persistance rendrait) entre
    l'affichage et l'exécution simulée, et vérifier que l'exécution est
    refusée. Même principe que `test_verifier_empreinte_leve_sur_toute_divergence`
    (`tests/test_mapping_refonte_gardes.py`), appliqué à un vrai `Chantier`."""
    guard = WorkspaceGuard(espace)
    destination = espace / "zones.gpkg"
    chantier = _chantier_centroide_tampon(destination)
    construit = construire(chantier, guard, project_dir=None)

    structure_persistee = copy.deepcopy(construit.structure)
    structure_persistee["etapes"][0]["operation"] = "tampon_falsifie"

    with pytest.raises(MappingError, match="Empreinte de chantier invalide"):
        verifier_avant_execution(structure_persistee, construit.empreinte)

    # Contre-epreuve (§2.2 du to_do : une garde se prouve aussi sur un cas
    # propre) : la structure d'origine, non mutee, reste acceptee.
    verifier_avant_execution(construit.structure, construit.empreinte)
