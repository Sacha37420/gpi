"""Domaine transverse (to_do_analysis_refonte.md §3.6, etape 4b du §8).

Ce que ces tests garantissent :

* **un seul rendu par domaine** -- une fonction `rapporter_*` par domaine,
  appelee par l'etape du plan ; seules les rubriques changent. Les documents
  autonomes des anciens outils (rapports solo, rapport composite) ont ete
  retires avec eux ;
* **une seule verification de taille** -- aucune comparaison a un plafond
  d'octets hors de `Document.rendre_verifie()` ;
* **un budget partage** -- `max_plotted_models: 0` se mesure a ce qui
  **reste** dans le document, pas au plafond entier qu'un plan a peut-etre
  deja entame.
"""

from __future__ import annotations

import ast
import html
import inspect
import re
from pathlib import Path

import pytest

import aiw
from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)


def _regression(workspace: Path, *, max_plotted_models: int = 20):
    from aiw.analysis.regression import OperationRegression
    from test_analysis_regression_refonte import REGLAGES, _jeu

    frame, schema = _jeu(workspace, lacunaire=False)
    return OperationRegression(
        target="y",
        inputs=("x1", "x2", "x1bis", "drapeau"),
        options={"functions": ["id"]},
        reglages=REGLAGES,
    ).executer(frame, schema, nom="reg", max_plotted_models=max_plotted_models)


def _titres(rendu: str) -> list[str]:
    return [
        html.unescape(t)
        for t in re.findall(r"<section id=\"[^\"]*\">(?:<h2>|<details><summary>)(.*?)<", rendu)
    ]


# ================================================================ un seul rendu


def test_seules_les_rubriques_changent_d_un_document_a_l_autre(workspace) -> None:
    """La meme fonction de rendu, numerotee ou sous le nom de l'etape : memes
    sections, memes intitules, seuls le prefixe et l'ancre changent."""
    from aiw.analysis.report import Document, Rubriques, rapporter_regression

    operation = _regression(workspace)
    numerote = Document(titre="numerote")
    rapporter_regression(
        numerote, operation.resultat, rubriques=Rubriques(), theme="auto", plotly_js="cdn"
    )
    etape = Document(titre="plan")
    operation.rapporter(etape, theme="auto", plotly_js="cdn")

    titres_numerotes = [re.sub(r"^\d+\. ", "", t) for t in _titres(numerote.rendre())]
    titres_etape = [s.titre.removeprefix("reg — ") for s in etape.sections]
    assert titres_numerotes == titres_etape
    assert len(titres_etape) == 7
    assert all(s.ancre.startswith("etape-reg-") for s in etape.sections)


def test_le_plan_est_la_seule_voie_vers_un_document() -> None:
    """Les documents autonomes des anciens outils -- rapport solo de chaque
    domaine, rapport composite, fichier de figure -- sont partis avec eux : il
    ne reste que les `rapporter_*`, appeles par les etapes du plan."""
    from aiw.analysis import figures, report

    for nom in (
        "regression_report",
        "clustering_report",
        "automaton_report",
        "full_report",
        "section_resume",
        "_section_clustering",
    ):
        assert not hasattr(report, nom), nom
    assert not hasattr(figures, "write_figure")
    rendus = {nom for nom in dir(report) if nom.startswith("rapporter_")}
    assert rendus == {
        "rapporter_regression",
        "rapporter_partition",
        "rapporter_automate",
        "rapporter_transformee",
        "rapporter_transfert",
        "rapporter_comparaison",
    }
    # Et chacun a son appelant dans un objet de domaine, pas ailleurs.
    paquet = Path(aiw.__file__).parent / "analysis"
    sources = "".join(
        f.read_text(encoding="utf-8") for f in paquet.glob("*.py") if f.name != "report.py"
    )
    for nom in rendus:
        assert f"{nom}(" in sources, nom
    assert inspect.getsource(report).count("def rendre_verifie") == 1


# ================================================================ taille


def _comparaisons_a_un_plafond(racine: Path) -> set[tuple[str, str]]:
    """Les fonctions qui **mesurent** un texte en octets et comparent -- la
    forme d'une verification de taille, quel que soit le nom des variables --
    et celles qui comparent directement a un seuil `*_html_bytes`."""
    trouvees: set[tuple[str, str]] = set()
    for fichier in racine.glob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"))
        for fonction in ast.walk(arbre):
            if not isinstance(fonction, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            # Les fonctions imbriquees sont parcourues pour leur propre compte.
            noeuds = list(ast.walk(fonction))
            mesure = any(
                isinstance(n, ast.Call)
                and getattr(n.func, "id", "") == "len"
                and n.args
                and isinstance(n.args[0], ast.Call)
                and getattr(n.args[0].func, "attr", "") == "encode"
                for n in noeuds
            )
            for noeud in noeuds:
                if not isinstance(noeud, ast.Compare):
                    continue
                if not all(isinstance(op, ast.Gt | ast.GtE | ast.Lt | ast.LtE) for op in noeud.ops):
                    continue
                if mesure or "html_bytes" in ast.unparse(noeud):
                    trouvees.add((fichier.name, fonction.name))
    return trouvees


def test_une_seule_verification_de_taille() -> None:
    paquet = Path(aiw.__file__).parent
    assert _comparaisons_a_un_plafond(paquet / "analysis") == {("report.py", "rendre_verifie")}
    controleurs = {
        c for c in _comparaisons_a_un_plafond(paquet / "controllers") if "analysis" in c[0]
    }
    # Les seuils d'avertissement des figures autonomes des anciens
    # `analysis_transform` / `analysis_transfer_function` sont partis avec eux.
    assert controleurs == set()


def test_le_plafond_refuse_avec_le_conseil_recu() -> None:
    from aiw.analysis.report import Document

    document = Document(titre="t", plafond_octets=10)
    with pytest.raises(AnalysisError) as refus:
        document.rendre_verifie(theme="auto", warn_html_bytes=1, hint="baisse ceci")
    assert refus.value.hint == "baisse ceci"


# ================================================================ budget


def test_reserver_se_mesure_a_ce_qui_reste() -> None:
    from aiw.analysis.report import Document

    document = Document(titre="t", plafond_octets=1000)
    document.reserver(900, "essai")
    document.ajouter("a", "a", "x" * 200)
    assert document.octets == 200
    assert document.octets_restants() == 800
    with pytest.raises(AnalysisError, match="essai"):
        document.reserver(900, "essai")
    # Sans plafond, rien n'est refuse.
    Document(titre="t").reserver(10**12, "essai")


def test_tous_les_graphiques_refuses_quand_le_plan_a_deja_entame_le_budget(workspace) -> None:
    from aiw.analysis.report import FIGURE_BLOCK_BYTES, Document

    operation = _regression(workspace, max_plotted_models=0)
    suivants = [m for m in operation.resultat["survivors"] if m is not operation.resultat["best"]]
    assert suivants, "le jeu doit laisser au moins un modele suivant"
    marge = 5 * 1024 * 1024
    plafond = len(suivants) * FIGURE_BLOCK_BYTES + marge

    # Un document neuf a la place : les graphiques de tous les modeles passent.
    operation.rapporter(Document(titre="t", plafond_octets=plafond), theme="auto", plotly_js="cdn")

    # Le meme plafond, deja entame par une etape precedente : refus avant de
    # produire, en nommant le reglage.
    entame = Document(titre="t", plafond_octets=plafond)
    entame.ajouter("etape-avant", "avant", "x" * marge)
    with pytest.raises(AnalysisError, match="max_plotted_models: 0"):
        operation.rapporter(entame, theme="auto", plotly_js="cdn")
