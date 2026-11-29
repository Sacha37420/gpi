"""Lecture des dates sans `format` declare : ISO 8601 d'abord, jour-mois ensuite.

Regression trouvee sur le jeu d'exemple `thermique` : avec `dayfirst=True`
seul, pandas deduisait `%Y-%d-%m` de `2016-01-11`, perdait tout jour au-dela
du 12 et -- sans rien dire -- datait le 11 janvier au 1er novembre.
"""

from __future__ import annotations

import pytest

pd = pytest.importorskip("pandas")

from aiw.analysis.dataset import _autodetect_type, _convert  # noqa: E402


def _dates(valeurs: list[str]) -> list[str]:
    serie = pd.Series(valeurs, dtype="object")
    assert _autodetect_type(serie, ".", None) == "datetime"
    converties = _convert(serie, "datetime", {}, ".", None)
    return [d.strftime("%Y-%m-%d %H:%M") for d in converties]


def test_une_date_iso_n_est_jamais_lue_jour_mois() -> None:
    lues = _dates(["2016-01-11 17:00:00", "2016-01-12 00:00:00", "2016-01-13 00:00:00"])
    assert lues == ["2016-01-11 17:00", "2016-01-12 00:00", "2016-01-13 00:00"]


def test_une_date_iso_ambigue_reste_iso() -> None:
    """Jours <= 12 partout : les deux lectures convertissent tout, l'ISO l'emporte."""
    assert _dates(["2016-01-05", "2016-02-06"]) == ["2016-01-05 00:00", "2016-02-06 00:00"]


def test_la_convention_francaise_reste_jour_mois() -> None:
    assert _dates(["03/04/2016", "13/04/2016"]) == ["2016-04-03 00:00", "2016-04-13 00:00"]
