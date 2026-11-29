"""Le socle : la passerelle demarre avec et sans l'extra, et le dit.

Un module de calcul optionnel n'a pas le droit d'empecher le serveur de
demarrer, et un seul outil doit repondre quand rien n'est installe -- sur le
modele de `pdf_status`, qui repond meme sans cle et donne alors la marche a
suivre exacte.
"""

from __future__ import annotations

import pytest

from aiw.errors import FeatureDisabled
from aiw.pdfdoc import (
    INSTALL_COMMAND,
    PDFDOC_DEPENDENCIES,
    REGIMES,
    missing_pdfdoc_dependencies,
    require_pdfdoc_deps,
)
from aiw.runtime import Runtime
from aiw.server import build_server


def test_les_dependances_ne_sont_jamais_importees_pour_etre_constatees() -> None:
    """La sonde passe par `find_spec` : constater ne doit pas couter un import.

    Interroger la disponibilite de reportlab ne doit couter ni son temps
    d'import, ni sa presence en memoire dans un serveur qui ne s'en servira
    jamais.
    """
    import sys

    avant = set(sys.modules)
    missing_pdfdoc_dependencies()
    nouveaux = {m for m in set(sys.modules) - avant if m.split(".")[0] in {"reportlab", "pypdf"}}
    assert not nouveaux, f"la sonde a importe ce qu'elle devait seulement constater : {nouveaux}"


def test_le_refus_nomme_la_commande_exacte(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sans l'extra, un geste de fabrication refuse en disant quoi lancer.

    Et il rappelle ce qui continue de fonctionner : une famille indisponible ne
    doit pas laisser croire que la passerelle entiere est a terre.
    """
    monkeypatch.setattr("aiw.optional_deps.importlib.util.find_spec", lambda nom: None)

    with pytest.raises(FeatureDisabled) as refus:
        require_pdfdoc_deps()

    message = str(refus.value)
    assert INSTALL_COMMAND in message
    assert "reportlab" in message and "pypdf" in message


async def test_l_outil_d_etat_repond_meme_sans_l_extra(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le seul outil qui doit repondre quand rien n'est installe.

    C'est son role : un outil d'etat qui refuserait faute de dependances ne
    dirait plus rien a celui qui cherche precisement ce qui lui manque.
    """
    monkeypatch.setattr("aiw.optional_deps.importlib.util.find_spec", lambda nom: None)

    outils = {t.name for t in await build_server(runtime).list_tools()}
    assert "pdfdoc_status" in outils, "l'outil d'etat doit exister meme sans l'extra"

    manquantes = missing_pdfdoc_dependencies()
    assert manquantes == ["reportlab", "pypdf"]


def test_les_deux_dependances_sont_declarees_avec_leur_nom_de_distribution() -> None:
    """Le module importable et le nom a installer peuvent differer.

    Ils coincident ici, mais la forme du couple est celle qui evite d'envoyer
    l'utilisateur vers un `pip install` qui n'installe pas ce qu'il faut.
    """
    assert PDFDOC_DEPENDENCIES == (("reportlab", "reportlab"), ("pypdf", "pypdf"))


def test_les_regimes_viennent_de_la_source_partagee() -> None:
    """La liste n'est pas redeclaree ici : elle est **la meme objet** que celle de `aiw.typo`.

    Deux declarations, meme identiques le premier jour, divergent au premier
    ajout -- et une famille qui publierait un cinquieme regime publierait un
    regime dont personne ne connait l'incertitude. Ce test echoue si quelqu'un
    recree une liste locale « pour ne pas dependre de typo ».

    `indisponible` ne sera jamais produit par cette famille -- un `/Rect`, une
    cellule ou un cadre sont toujours connus -- mais la valeur reste dans la
    liste pour que la grammaire soit la meme partout. Le plancher garanti ici
    est `estime`.
    """
    from aiw.typo.regimes import REGIMES as SOURCE

    assert REGIMES is SOURCE, "la liste des regimes a ete redeclaree dans aiw/pdfdoc/"
    assert set(REGIMES) == {"mesure", "exact", "estime", "indisponible"}
