"""`spec.hors_domaine` : l'utilisateur accepte un CRS un peu au-dela de son domaine publie.

Le cas d'origine : la grille SAFRAN de Meteo-France est definie en Lambert II
etendu, Corse comprise, alors que la base EPSG borne ce systeme a la France
continentale. Sans declaration, le refus reste entier ; avec, il cede sous
`HORS_DOMAINE_MAX_DEG` seulement, et la declaration entre dans la lignee.

Aucune coordonnee n'est recitee : chaque point est place **relativement au
domaine que pyproj publie** pour le CRS teste.
"""

from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import Point

from aiw.errors import CrsError, MappingError
from aiw.mapping.primitives import crs as crs_module
from aiw.mapping.primitives.readers import _to_working_crs

_TRAVAIL = "EPSG:27572"
_DOMAINE = crs_module.crs_details(_TRAVAIL)["area_of_use"]
_MILIEU_LON = (_DOMAINE["west"] + _DOMAINE["east"]) / 2
_MILIEU_LAT = (_DOMAINE["south"] + _DOMAINE["north"]) / 2

_ACCEPTE = {"accepte": True, "origine": "utilisateur"}


def _points_debordant_au_sud(de_combien_deg: float) -> gpd.GeoDataFrame:
    """Un point au centre du domaine, un autre `de_combien_deg` sous sa borne sud."""
    return gpd.GeoDataFrame(
        {"n": [1, 2]},
        geometry=[
            Point(_MILIEU_LON, _MILIEU_LAT),
            Point(_MILIEU_LON, _DOMAINE["south"] - de_combien_deg),
        ],
        crs=crs_module.WGS84,
    )


def test_sans_declaration_le_debordement_est_refuse_et_la_declaration_proposee() -> None:
    with pytest.raises(CrsError) as exc:
        _to_working_crs(_points_debordant_au_sud(1.0), crs_module.WGS84, _TRAVAIL, {})
    message = str(exc.value)
    assert "sud de 1.000 deg" in message
    assert "hors_domaine" in message
    assert "ne le declare pas de toi-meme" in message


def test_avec_declaration_le_debordement_passe_et_se_trace() -> None:
    frame, trajet, avertissements, litteraux = _to_working_crs(
        _points_debordant_au_sud(1.0), crs_module.WGS84, _TRAVAIL, {"hors_domaine": _ACCEPTE}
    )

    assert len(frame) == 2
    assert trajet["travail"] == _TRAVAIL
    assert any("ACCEPTE par declaration de l'utilisateur" in a for a in avertissements)
    assert litteraux == [
        {
            "champ": "hors_domaine",
            "valeur": f"{_TRAVAIL} accepte hors domaine (sud de 1.000 deg)",
            "origine": "utilisateur",
            "etape": "load_file",
        }
    ]


def test_au_dela_de_la_marge_la_declaration_ne_couvre_plus_rien() -> None:
    au_dela = crs_module.HORS_DOMAINE_MAX_DEG + 1.0
    with pytest.raises(CrsError, match="n'est plus un bord"):
        _to_working_crs(
            _points_debordant_au_sud(au_dela), crs_module.WGS84, _TRAVAIL, {"hors_domaine": _ACCEPTE}
        )


def test_au_dela_de_la_marge_le_refus_ne_propose_pas_la_declaration() -> None:
    au_dela = crs_module.HORS_DOMAINE_MAX_DEG + 1.0
    with pytest.raises(CrsError) as exc:
        _to_working_crs(_points_debordant_au_sud(au_dela), crs_module.WGS84, _TRAVAIL, {})
    assert "hors_domaine" not in str(exc.value)


def test_une_declaration_sans_origine_utilisateur_est_refusee() -> None:
    with pytest.raises(MappingError, match="origine"):
        _to_working_crs(
            _points_debordant_au_sud(1.0),
            crs_module.WGS84,
            _TRAVAIL,
            {"hors_domaine": {"accepte": True, "origine": "agent"}},
        )


def test_une_acceptation_qui_n_est_pas_true_est_refusee() -> None:
    with pytest.raises(MappingError, match="doit valoir true"):
        _to_working_crs(
            _points_debordant_au_sud(1.0),
            crs_module.WGS84,
            _TRAVAIL,
            {"hors_domaine": {"accepte": "oui", "origine": "utilisateur"}},
        )


def test_dans_le_domaine_aucune_declaration_n_est_tracee() -> None:
    dedans = gpd.GeoDataFrame(
        {"n": [1]}, geometry=[Point(_MILIEU_LON, _MILIEU_LAT)], crs=crs_module.WGS84
    )
    _, _, avertissements, litteraux = _to_working_crs(
        dedans, crs_module.WGS84, _TRAVAIL, {"hors_domaine": _ACCEPTE}
    )
    assert litteraux == []
    assert not any("ACCEPTE" in a for a in avertissements)


def test_le_raster_ne_propose_pas_une_declaration_qu_il_ne_sait_pas_honorer() -> None:
    details = crs_module.crs_details(_TRAVAIL)
    emprise = (_MILIEU_LON, _DOMAINE["south"] - 1.0, _MILIEU_LON, _MILIEU_LAT)
    verdict = crs_module.domain_check(emprise, details)

    erreur = crs_module.outside_domain_error(details, verdict, emprise, declaration_possible=False)

    assert "hors_domaine" not in str(erreur)


def test_le_debordement_maximal_est_chiffre() -> None:
    details = crs_module.crs_details(_TRAVAIL)
    emprise = (_DOMAINE["west"] - 0.5, _DOMAINE["south"] - 1.25, _MILIEU_LON, _MILIEU_LAT)

    verdict = crs_module.domain_check(emprise, details)

    assert verdict["max_overflow_deg"] == pytest.approx(1.25)
    assert verdict["overflow"] == ["ouest de 0.500 deg", "sud de 1.250 deg"]
