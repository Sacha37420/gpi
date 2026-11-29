"""Les 10 transformations attributaires, sur des cartes réelles.

Les communes françaises (`points_communes.geojson`, huit entités, un champ
`population` numérique avec une valeur manquante volontaire sur Rennes) pour
les opérations de champ simples ; les pays de Natural Earth (177 entités
réelles, `POP_EST` numérique, sans valeur manquante) pour `classifier`,
`normaliser` et `trier_limiter`, qui ont besoin d'une distribution plus large
qu'un jeu de huit valeurs.

Deux fixtures fabriquées à la main, pour isoler un refus précis qu'aucun
fichier réel ne présente (to_do §3.4) : une couche à valeur constante pour le
refus de `normaliser` en minmax (diviser par zéro), reprise du même principe
que le CRS non métrique fabriqué au lot 2.

Deux exclusions assumées, documentées dans `operations_attributaires.py` et
dans le registre du to_do : `echantillonner` (orphelin des trois familles,
dossier C) et `jointure_attributaire` (hors du périmètre de dix opérations de
la mission de ce lot, malgré le registre du lot 3 qui l'anticipait ici) ne
sont testées que par leur absence du catalogue.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point

from aide_cartes import ctx_attributaire, frame_de, geree, geree_depuis_fichier
from aiw.errors import MappingError
from aiw.mapping.carte_geree import CarteGeree
from aiw.mapping.operations_attributaires import (
    get,
    operations_attributaires,
)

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


@pytest.fixture
def communes(tmp_path: Path) -> CarteGeree:
    return geree_depuis_fichier(
        _COMMUNES, tmp_path, layer_id="communes", working_crs="EPSG:2154"
    )


@pytest.fixture
def constante(tmp_path: Path) -> CarteGeree:
    """Trois entités fabriquées, valeur identique partout -- isole le refus
    de `normaliser` en minmax (diviser par zéro), qu'aucun fichier réel de
    `tests/donnees/` ne présente."""
    frame = gpd.GeoDataFrame(
        {"valeur": [5.0, 5.0, 5.0]},
        geometry=[Point(0, 0), Point(1, 1), Point(2, 2)],
        crs="EPSG:2154",
    )
    schema = [{"name": "valeur", "source_name": "valeur", "type": "reel", "n_missing": 0}]
    return geree(frame, tmp_path, layer_id="constante", schema=schema)


def test_le_catalogue_porte_les_dix_operations() -> None:
    assert set(operations_attributaires()) == {
        "ajouter_champ",
        "set_champ",
        "champ_calcule",
        "renommer_champ",
        "supprimer_champ",
        "caster_champ",
        "classifier",
        "normaliser",
        "filter_attributs",
        "trier_limiter",
    }


def test_echantillonner_et_jointure_attributaire_ne_sont_pas_dans_ce_catalogue() -> None:
    """Deux exclusions assumées, pas des oublis -- voir la docstring du module
    et le registre du to_do (§ lot 4) pour le motif de chacune."""
    assert "echantillonner" not in operations_attributaires()
    assert "jointure_attributaire" not in operations_attributaires()


def test_operation_inconnue_liste_les_operations_reelles() -> None:
    with pytest.raises(MappingError, match="ajouter_champ"):
        get("ne_existe_pas")


# ============================================================================ ajouter_champ


def test_ajouter_champ_cree_un_champ_constant_et_l_enregistre_comme_litteral(
    communes: CarteGeree,
) -> None:
    resultat = get("ajouter_champ").run(
        ctx_attributaire(communes, {"nom": "categorie", "valeur": "urbain"})
    )
    assert (resultat.frame["categorie"] == "urbain").all()
    assert resultat.report == {"champ": "categorie", "valeur": "urbain", "n_features": 8}
    assert resultat.literals == [
        {
            "champ": "ajouter_champ.categorie",
            "valeur": "urbain",
            "origine": "litteral",
            "etape": "ajouter_champ",
        }
    ]
    assert any("littéral" in w for w in resultat.warnings)


def test_ajouter_champ_refuse_un_champ_deja_present(communes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="existe déjà"):
        get("ajouter_champ").run(
            ctx_attributaire(communes, {"nom": "population", "valeur": 0})
        )


def test_ajouter_champ_refuse_un_nom_vide(communes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="vide"):
        get("ajouter_champ").run(ctx_attributaire(communes, {"nom": "  ", "valeur": 1}))


# ============================================================================ set_champ


def test_set_champ_ecrase_et_compte_les_valeurs_perdues(communes: CarteGeree) -> None:
    distinctes_avant = int(frame_de(communes)["population"].nunique(dropna=True))
    resultat = get("set_champ").run(
        ctx_attributaire(communes, {"champ": "population", "valeur": 0})
    )
    assert (resultat.frame["population"] == 0).all()
    assert resultat.report["n_valeurs_distinctes_perdues"] == distinctes_avant
    assert resultat.literals[0]["origine"] == "litteral"
    assert resultat.literals[0]["etape"] == "set_champ"


def test_set_champ_refuse_un_champ_inconnu(communes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="Champs réels"):
        get("set_champ").run(
            ctx_attributaire(communes, {"champ": "invente", "valeur": 0})
        )


# ============================================================================ champ_calcule


def test_champ_calcule_combine_des_champs_existants(communes: CarteGeree) -> None:
    resultat = get("champ_calcule").run(
        ctx_attributaire(
            communes, {"nom": "population_double", "expression": "population * 2"}
        )
    )
    entrees = frame_de(communes)
    manquantes_avant = int(entrees["population"].isna().sum())
    assert resultat.report["n_manquantes"] == manquantes_avant
    presentes = resultat.frame["population_double"].notna()
    assert (
        resultat.frame.loc[presentes, "population_double"]
        == entrees.loc[presentes, "population"] * 2
    ).all()
    assert resultat.literals == []


def test_champ_calcule_refuse_la_geometrie(communes: CarteGeree) -> None:
    nom_geometrie = frame_de(communes).geometry.name
    with pytest.raises(MappingError, match="colonne"):
        get("champ_calcule").run(
            ctx_attributaire(
                communes, {"nom": "x", "expression": f"{nom_geometrie} * 2"}
            )
        )


# ============================================================================ renommer_champ


def test_renommer_champ_renomme_jusque_dans_le_fichier_produit(communes: CarteGeree) -> None:
    """Le défaut d'origine : `apres = 'hab'` annoncé, `population` écrit. Le
    nouveau nom doit être celui que l'export affiche (`source_name`)."""
    resultat = get("renommer_champ").run(
        ctx_attributaire(communes, {"champ": "population", "nouveau_nom": "hab"})
    )
    assert "hab" in resultat.frame.columns
    assert "population" not in resultat.frame.columns
    entree = next(c for c in resultat.schema if c["name"] == "hab")
    assert entree["source_name"] == "hab"
    assert resultat.report["nom_producteur"] == "population"
    assert resultat.report["nom_dans_le_fichier"] == "hab"
    assert any("sera écrit 'hab'" in w for w in resultat.warnings)


def test_renommer_champ_interne_seulement_conserve_le_nom_du_producteur(
    communes: CarteGeree,
) -> None:
    resultat = get("renommer_champ").run(
        ctx_attributaire(
            communes, {"champ": "population", "nouveau_nom": "hab", "a_l_export": False}
        )
    )
    entree = next(c for c in resultat.schema if c["name"] == "hab")
    assert entree["source_name"] == "population"
    assert resultat.report["nom_dans_le_fichier"] == "population"
    assert any("Renommage interne seulement" in w for w in resultat.warnings)


def test_renommer_champ_refuse_deux_proprietes_du_meme_nom_dans_le_fichier(
    communes: CarteGeree, tmp_path: Path
) -> None:
    """Renommer `population` en `hab` en interne seulement, puis un autre champ
    en `population` : le fichier aurait deux propriétés `population`."""
    interne = get("renommer_champ").run(
        ctx_attributaire(
            communes, {"champ": "population", "nouveau_nom": "hab", "a_l_export": False}
        )
    )
    schema = interne.schema
    autre = next(c["name"] for c in schema if c["name"] != "hab")
    affiches = {c["source_name"] for c in schema}
    assert "population" in affiches  # le producteur, toujours affiché pour `hab`

    carte = geree(interne.frame, tmp_path, layer_id="apres_renommage", schema=schema)
    with pytest.raises(MappingError, match="s'écrit déjà 'population'"):
        get("renommer_champ").run(
            ctx_attributaire(carte, {"champ": autre, "nouveau_nom": "population"})
        )


def test_renommer_champ_refuse_une_collision(communes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="existe déjà"):
        get("renommer_champ").run(
            ctx_attributaire(communes, {"champ": "population", "nouveau_nom": "nom"})
        )


# ============================================================================ supprimer_champ


def test_supprimer_champ_retire_et_liste_ce_qui_part(communes: CarteGeree) -> None:
    resultat = get("supprimer_champ").run(
        ctx_attributaire(communes, {"champs": ["population"]})
    )
    assert "population" not in resultat.frame.columns
    assert resultat.report["supprimes"] == ["population"]
    assert resultat.report["restants"] == 1


def test_supprimer_champ_refuse_de_tout_retirer(communes: CarteGeree) -> None:
    with pytest.raises(MappingError, match="sans attributs"):
        get("supprimer_champ").run(
            ctx_attributaire(communes, {"champs": ["population", "nom"]})
        )


# ============================================================================ caster_champ


def test_caster_champ_reel_vers_entier_sans_perte(communes: CarteGeree) -> None:
    resultat = get("caster_champ").run(
        ctx_attributaire(communes, {"champ": "population", "type": "entier"})
    )
    assert resultat.report["n_conversions_ratees"] == 0
    assert str(resultat.frame["population"].dtype) == "Int64"


def test_caster_champ_compte_les_conversions_ratees(communes: CarteGeree) -> None:
    """`nom` porte du texte non numérique : toutes les conversions échouent,
    et le compte doit le dire plutôt que produire des zéros silencieux."""
    resultat = get("caster_champ").run(
        ctx_attributaire(communes, {"champ": "nom", "type": "entier"})
    )
    assert resultat.report["n_conversions_ratees"] == communes.n_entites
    assert resultat.frame["nom"].isna().all()
    assert any("n'ont pas pu être" in w for w in resultat.warnings)


# ============================================================================ classifier


def test_classifier_quantiles_calcule_ses_bornes(pays: CarteGeree) -> None:
    resultat = get("classifier").run(
        ctx_attributaire(pays, {"champ": "POP_EST", "methode": "quantiles", "n_classes": 4})
    )
    assert resultat.report["methode"] == "quantiles"
    assert len(resultat.report["bornes"]) >= 2
    assert resultat.literals == []
    assert not any("littéral" in w for w in resultat.warnings)


def test_classifier_manuel_exige_l_origine(pays: CarteGeree) -> None:
    with pytest.raises(MappingError, match="origine"):
        get("classifier").run(
            ctx_attributaire(
                pays, {"champ": "POP_EST", "methode": "manuel", "bornes": [0, 1, 2]}
            )
        )


def test_classifier_manuel_avec_origine_est_un_litteral(pays: CarteGeree) -> None:
    bornes = {"valeurs": [0, 1_000_000, 50_000_000, 2_000_000_000], "origine": "utilisateur"}
    resultat = get("classifier").run(
        ctx_attributaire(pays, {"champ": "POP_EST", "methode": "manuel", "bornes": bornes})
    )
    assert resultat.report["methode"] == "manuel"
    assert resultat.report["n_classes"] == 3
    assert resultat.literals[0]["origine"] == "utilisateur"
    assert any("littéraux" in w for w in resultat.warnings)


# ============================================================================ normaliser


def test_normaliser_minmax_ramene_entre_zero_et_un(pays: CarteGeree) -> None:
    resultat = get("normaliser").run(
        ctx_attributaire(pays, {"champ": "POP_EST", "methode": "minmax"})
    )
    colonne = resultat.frame["POP_EST_minmax"].dropna()
    assert colonne.min() == pytest.approx(0.0)
    assert colonne.max() == pytest.approx(1.0)
    assert resultat.report["reperes"].keys() == {"min", "max"}


def test_normaliser_centre_reduit_rend_ses_reperes(pays: CarteGeree) -> None:
    resultat = get("normaliser").run(
        ctx_attributaire(pays, {"champ": "POP_EST", "methode": "centre_reduit"})
    )
    assert resultat.report["reperes"].keys() == {"moyenne", "ecart_type"}


def test_normaliser_refuse_si_toutes_les_valeurs_sont_identiques(
    constante: CarteGeree,
) -> None:
    with pytest.raises(MappingError, match="identiques"):
        get("normaliser").run(
            ctx_attributaire(constante, {"champ": "valeur", "methode": "minmax"})
        )


# ============================================================================ filter_attributs


def test_filter_attributs_exclut_les_valeurs_manquantes(communes: CarteGeree) -> None:
    resultat = get("filter_attributs").run(
        ctx_attributaire(communes, {"expression": "population > 0"})
    )
    assert resultat.report["n_avant"] == 8
    assert resultat.report["n_apres"] == 7
    assert resultat.frame["population"].notna().all()


def test_filter_attributs_rend_une_couche_vide_et_le_signale(communes: CarteGeree) -> None:
    resultat = get("filter_attributs").run(
        ctx_attributaire(communes, {"expression": "population > 999999999"})
    )
    assert resultat.report["n_apres"] == 0
    assert any("vide" in w for w in resultat.warnings)


def test_filter_attributs_refuse_la_geometrie(communes: CarteGeree) -> None:
    nom_geometrie = frame_de(communes).geometry.name
    with pytest.raises(MappingError, match="colonne"):
        get("filter_attributs").run(
            ctx_attributaire(communes, {"expression": f"{nom_geometrie} == {nom_geometrie}"})
        )


# ============================================================================ trier_limiter


def test_trier_limiter_garde_les_n_premieres_par_ordre_decroissant(pays: CarteGeree) -> None:
    resultat = get("trier_limiter").run(
        ctx_attributaire(pays, {"champ": "POP_EST", "n": 5, "sens": "desc"})
    )
    assert len(resultat.frame) == 5
    valeurs = resultat.frame["POP_EST"].tolist()
    assert valeurs == sorted(valeurs, reverse=True)


def test_trier_limiter_ordre_ascendant(pays: CarteGeree) -> None:
    resultat = get("trier_limiter").run(
        ctx_attributaire(pays, {"champ": "POP_EST", "n": 3, "sens": "asc"})
    )
    valeurs = resultat.frame["POP_EST"].tolist()
    assert valeurs == sorted(valeurs)
