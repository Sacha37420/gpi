"""CodeEPSG : construction, origines, refus (to_do §3.2)."""

from __future__ import annotations

import pytest

from aiw.errors import MappingError
from aiw.mapping.crs import CodeEPSG


def test_depuis_lecture_normalise_le_code() -> None:
    code = CodeEPSG.depuis_lecture("epsg:2154")
    assert code.code == "EPSG:2154"
    assert code.origine == "lecture"


def test_travail_et_declare_portent_leur_propre_origine() -> None:
    assert CodeEPSG.travail("EPSG:2154").origine == "travail"
    assert CodeEPSG.declare("EPSG:4326").origine == "utilisateur"


def test_construction_sans_origine_echoue() -> None:
    """Critere de livraison du dossier B (synthese, garde G.3)."""
    with pytest.raises(TypeError):
        CodeEPSG("EPSG:2154")  # type: ignore[call-arg]


def test_origine_inconnue_est_refusee() -> None:
    with pytest.raises(MappingError):
        CodeEPSG(code="EPSG:2154", origine="invente")


def test_code_illisible_est_refuse() -> None:
    with pytest.raises(MappingError):
        CodeEPSG.declare("lambert93")


def test_deux_codes_egaux_sont_egaux() -> None:
    """Dataclass frozen : egalite et hachage par valeur, utile pour dedupliquer."""
    assert CodeEPSG.travail("EPSG:2154") == CodeEPSG.declare("EPSG:2154")
    assert len({CodeEPSG.travail("EPSG:2154"), CodeEPSG.declare("EPSG:2154")}) == 1


def test_str_rend_le_code_nu() -> None:
    assert str(CodeEPSG.travail("EPSG:2154")) == "EPSG:2154"


def test_details_interroge_reellement_pyproj() -> None:
    detail = CodeEPSG.travail("EPSG:2154").details()
    assert detail["kind"] == "projete"
    assert "metre" in str(detail["unit"]).lower()
