"""Grammaire fermee des expressions `derive`.

Ces tests ne demandent ni numpy ni pandas : la verification est du pur `ast`.
C'est voulu -- c'est la piece qui empeche une chaine ecrite par le modele de
devenir du code execute, et elle doit rester couverte meme dans une
installation sans l'extra `analysis`.
"""

from __future__ import annotations

from typing import Any

import pytest

from aiw.analysis import expressions
from aiw.analysis.expressions import ALLOWED_FUNCTIONS, validate_expression
from aiw.errors import DatasetError

COLONNES = ["debit", "temps", "site"]


class FauxFrame:
    """Le strict necessaire pour `validate_expression` : la liste des colonnes."""

    def __init__(self, colonnes: list[str]) -> None:
        self.columns = colonnes

    def __getitem__(self, cle: str) -> Any:  # pragma: no cover - jamais atteint ici
        raise AssertionError("aucune colonne ne doit etre lue par une expression refusee")


# ------------------------------------------------------------------ acceptations


@pytest.mark.parametrize(
    "expr",
    [
        "debit / 3600",
        "debit * 2 + temps",
        "debit ** 2",
        "temps % 60",
        "-temps",
        "+debit",
        "(debit + temps) / 2",
        "log(debit + 1)",
        "sqrt(abs(debit))",
        "clip(debit, 0, 100)",
        "where(debit > 0, debit, 0)",
        "min(debit, temps)",
        "round(debit, 2)",
        "3.5",
    ],
)
def test_expressions_acceptees(expr: str) -> None:
    assert validate_expression(expr, COLONNES) is not None


def test_toutes_les_fonctions_annoncees_sont_acceptees() -> None:
    """Le message d'erreur cite une liste : elle doit correspondre a la realite."""
    for nom in ALLOWED_FUNCTIONS:
        validate_expression(f"{nom}(debit, 1, 2)", COLONNES)


# --------------------------------------------------------------------- refus


@pytest.mark.parametrize(
    "expr",
    [
        '__import__("os")',
        '__import__("os").system("dir")',
        'open("/etc/passwd")',
        "df.to_csv('/tmp/fuite.csv')",
        "debit.values",
        "debit[0]",
        "lambda x: x",
        "[i for i in debit]",
        "{i for i in debit}",
        "{k: 1 for k in debit}",
        "(i for i in debit)",
        "debit if temps else 0",
        "debit and temps",
        "debit or temps",
        "f'{debit}'",
        "eval('1+1')",
        "exec('x=1')",
        "getattr(debit, 'values')",
        "globals()",
        "_secret",
        "debit + _cache",
        "'texte'",
        "True",
        "None",
        "debit @ temps",
        "debit << 2",
        "~debit",
        "[1, 2]",
        "",
        "   ",
        "debit +",
    ],
)
def test_expressions_refusees(expr: str) -> None:
    with pytest.raises(DatasetError):
        validate_expression(expr, COLONNES)


def test_colonne_inconnue_liste_les_colonnes_disponibles() -> None:
    with pytest.raises(DatasetError) as exc:
        validate_expression("debit / duree", COLONNES)
    assert "duree" in exc.value.message
    assert "debit, site, temps" in exc.value.message


def test_fonction_inconnue_liste_les_fonctions_autorisees() -> None:
    with pytest.raises(DatasetError) as exc:
        validate_expression("sqrtt(debit)", COLONNES)
    assert "sqrtt" in exc.value.message
    assert "sqrt" in exc.value.message


def test_comparaison_chainee_refusee() -> None:
    """Python la traduit par un `and` qui ne s'applique pas colonne par colonne."""
    with pytest.raises(DatasetError, match="chainees"):
        validate_expression("0 < debit < 100", COLONNES)


def test_argument_nomme_refuse() -> None:
    with pytest.raises(DatasetError, match="nommes"):
        validate_expression("round(debit, decimals=2)", COLONNES)


def test_appel_sans_argument_refuse() -> None:
    with pytest.raises(DatasetError, match="sans argument"):
        validate_expression("sqrt()", COLONNES)


def test_le_message_dit_toujours_quoi_ecrire() -> None:
    with pytest.raises(DatasetError) as exc:
        validate_expression("open('x')", COLONNES)
    assert "operateurs" in (exc.value.hint or "")
    assert exc.value.code == "dataset_error"


# ---------------------------------------------------- l'ordre verifier/evaluer


def test_refus_avant_toute_evaluation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Une expression refusee ne doit avoir *rien* execute, pas meme une lecture.

    On espionne la table des fonctions : elle n'est construite qu'apres la
    verification. Si elle est touchee, c'est que l'evaluation a commence.

    L'espion vise `aiw.expressions`, ou vit la grammaire depuis qu'elle est
    partagee avec le module cartographique. `aiw.analysis.expressions` n'en est
    plus que la facade -- elle fixe l'erreur metier et le vocabulaire, pas
    l'ordre verifier/evaluer, qui est ce que ce test garde.
    """
    from aiw import expressions as grammaire

    appels: list[int] = []

    def espion() -> dict[str, Any]:
        appels.append(1)
        return {}

    monkeypatch.setattr(grammaire, "_functions", espion)

    with pytest.raises(DatasetError):
        expressions.evaluate_expression('__import__("os").system("dir")', FauxFrame(COLONNES))

    assert appels == [], "la table des fonctions a ete construite malgre le refus"
