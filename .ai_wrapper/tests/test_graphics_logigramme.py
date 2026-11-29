"""Logigrammes : la grammaire fermee, et la disposition calculee.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* aucun parametre de coordonnee -- la disposition se **calcule** ;
* un cycle non declare est refuse **en nommant les noeuds** ;
* une branche de decision sans libelle est refusee ;
* un identifiant inconnu est refuse **en listant les vrais** ;
* les defauts de redaction sont rapportes sans bloquer : decision a une issue,
  noeud inatteignable, noeud sans sortie ;
* deux appels identiques rendent le meme SVG, a l'octet.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.config import GraphicsConfig
from aiw.controllers.graphics import AVAILABLE_FAMILIES, GraphicsController
from aiw.errors import FigureError
from aiw.graphics import flow
from aiw.security import ScratchGuard, WorkspaceGuard
from aiw.security.scratch import GRAPHICS_SCRATCH_HINT, GRAPHICS_SCRATCH_ZONE


@pytest.fixture
def figures(tmp_path: Path, workspace: Path) -> ScratchGuard:
    return ScratchGuard(
        tmp_path / "etat-aiw" / "graphics",
        workspace,
        zone=GRAPHICS_SCRATCH_ZONE,
        hint=GRAPHICS_SCRATCH_HINT,
    )


@pytest.fixture
def controller(figures: ScratchGuard, guard: WorkspaceGuard) -> GraphicsController:
    return GraphicsController(GraphicsConfig(), guard, figures)


#: Un processus de huit noeuds, deux branches et un retour. Sa forme est connue a
#: la main : c'est ce qui permet de verifier les rangs et les croisements plutot
#: que de constater qu'« un SVG est sorti ».
NOEUDS = [
    {"id": "debut", "type": "debut", "libelle": "Demande recue"},
    {"id": "verif", "type": "action", "libelle": "Verifier les pieces"},
    {"id": "complet", "type": "decision", "libelle": "Dossier complet ?"},
    {"id": "relance", "type": "document", "libelle": "Courrier de relance"},
    {"id": "instruire", "type": "action", "libelle": "Instruire la demande"},
    {"id": "avis", "type": "decision", "libelle": "Avis favorable ?"},
    {"id": "accord", "type": "entree_sortie", "libelle": "Notifier l'accord"},
    {"id": "fin", "type": "fin", "libelle": "Dossier clos"},
]

ARETES = [
    {"de": "debut", "vers": "verif"},
    {"de": "verif", "vers": "complet"},
    {"de": "complet", "vers": "relance", "libelle": "non"},
    {"de": "complet", "vers": "instruire", "libelle": "oui"},
    {"de": "relance", "vers": "verif", "retour": True},
    {"de": "instruire", "vers": "avis"},
    {"de": "avis", "vers": "accord", "libelle": "oui"},
    {"de": "avis", "vers": "fin", "libelle": "non"},
    {"de": "accord", "vers": "fin"},
]


def _build(**extra: object) -> tuple:
    return flow.build(
        titre="Instruction d'une demande",
        noeuds_bruts=extra.pop("noeuds", NOEUDS),
        aretes_brutes=extra.pop("aretes", ARETES),
        sens=str(extra.pop("sens", "haut_bas")),
        max_noeuds=120,
        max_aretes=300,
    )


# ------------------------------------------------------------------ grammaire


def test_un_type_de_noeud_hors_catalogue_est_refuse() -> None:
    with pytest.raises(FigureError, match="Forme de noeud"):
        _build(noeuds=[{"id": "a", "type": "nuage", "libelle": "x"}], aretes=[])


def test_un_identifiant_inconnu_liste_les_vrais() -> None:
    """Jamais de rapprochement au plus proche."""
    with pytest.raises(FigureError) as refus:
        _build(
            noeuds=[{"id": "a", "type": "action", "libelle": "x"}],
            aretes=[{"de": "a", "vers": "b"}],
        )
    assert "'b'" in refus.value.message
    assert "Identifiants reels : a" in refus.value.message


def test_un_identifiant_en_double_est_refuse() -> None:
    with pytest.raises(FigureError, match="en double"):
        _build(
            noeuds=[
                {"id": "a", "type": "action", "libelle": "x"},
                {"id": "a", "type": "fin", "libelle": "y"},
            ],
            aretes=[],
        )


def test_un_noeud_sans_libelle_est_refuse() -> None:
    with pytest.raises(FigureError, match="libelle"):
        _build(noeuds=[{"id": "a", "type": "action"}], aretes=[])


def test_une_branche_de_decision_sans_libelle_est_refusee() -> None:
    """Deviner laquelle est « oui » n'est pas le role de ce module."""
    aretes = [dict(a) for a in ARETES]
    aretes[2].pop("libelle")
    with pytest.raises(FigureError) as refus:
        _build(aretes=aretes)
    assert "complet -> relance" in refus.value.message
    assert "illisible" in refus.value.message


def test_le_plafond_de_noeuds_est_oppose() -> None:
    trop = [{"id": f"n{i}", "type": "action", "libelle": "x"} for i in range(10)]
    with pytest.raises(FigureError, match="plafond de 5"):
        flow.build(
            titre="T", noeuds_bruts=trop, aretes_brutes=[], sens="haut_bas",
            max_noeuds=5, max_aretes=10,
        )


# --------------------------------------------------------------------- cycles


def test_un_cycle_non_declare_est_refuse_en_nommant_les_noeuds() -> None:
    """Un logigramme qui boucle sans le dire n'a pas d'ordre a suivre."""
    aretes = [dict(a) for a in ARETES]
    aretes[4].pop("retour")  # relance -> verif redevient une arete ordinaire
    with pytest.raises(FigureError) as refus:
        _build(aretes=aretes)
    assert "Cycle non declare" in refus.value.message
    assert "verif" in refus.value.message
    assert "'retour': true" in refus.value.message


def test_un_retour_declare_ne_bloque_pas() -> None:
    _, rapport, _ = _build()
    assert rapport["retours"] == 1


# ------------------------------------------------------------------ disposition


def test_les_rangs_suivent_le_plus_long_chemin() -> None:
    noeuds, aretes = flow.check_graphe(NOEUDS, ARETES, max_noeuds=120, max_aretes=300)
    flow.assigner_rangs(noeuds, aretes)
    par_id = {n.identifiant: n.rang for n in noeuds}

    assert par_id["debut"] == 0
    assert par_id["verif"] == 1
    assert par_id["complet"] == 2
    # `fin` est atteignable par deux chemins ; le plus long doit gagner, sinon
    # une arete remonterait visuellement.
    assert par_id["fin"] > par_id["accord"]
    assert all(
        par_id[a["de"]] < par_id[a["vers"]] for a in ARETES if not a.get("retour")
    )


def test_le_rapport_donne_les_comptes_qui_rendent_le_schema_verifiable() -> None:
    _, rapport, _ = _build()
    assert rapport["noeuds"] == 8
    assert rapport["aretes"] == 9
    assert rapport["rangs"] >= 5
    assert isinstance(rapport["croisements"], int)
    assert rapport["regime_de_mesure"] == "estime"


def test_aucune_boite_ne_se_chevauche() -> None:
    """Le seul defaut qu'une disposition calculee doit rendre impossible."""
    noeuds, aretes = flow.check_graphe(NOEUDS, ARETES, max_noeuds=120, max_aretes=300)
    flow.assigner_rangs(noeuds, aretes)
    flow.ordonner(noeuds, aretes)
    flow.positionner(noeuds, "haut_bas")

    for i, premier in enumerate(noeuds):
        for second in noeuds[i + 1 :]:
            horizontal = (
                premier.x + premier.largeur <= second.x or second.x + second.largeur <= premier.x
            )
            vertical = (
                premier.y + premier.hauteur <= second.y or second.y + second.hauteur <= premier.y
            )
            assert horizontal or vertical, (
                f"{premier.identifiant} et {second.identifiant} se chevauchent"
            )


def test_le_sens_gauche_droite_pivote_la_disposition() -> None:
    _, haut_bas, _ = _build()
    _, gauche_droite, _ = _build(sens="gauche_droite")
    assert haut_bas["sens"] == "haut_bas"
    assert gauche_droite["sens"] == "gauche_droite"


def test_un_sens_inconnu_est_refuse() -> None:
    with pytest.raises(FigureError, match="Sens de lecture"):
        _build(sens="diagonale")


# --------------------------------------------------------------------- couloirs


def test_les_couloirs_decident_de_la_colonne() -> None:
    """Une responsabilite ne se deplace pas pour reduire des croisements."""
    noeuds = [
        {"id": "a", "type": "debut", "libelle": "Demande", "couloir": "Usager"},
        {"id": "b", "type": "action", "libelle": "Instruire", "couloir": "Service"},
        {"id": "c", "type": "fin", "libelle": "Reponse", "couloir": "Usager"},
    ]
    aretes = [{"de": "a", "vers": "b"}, {"de": "b", "vers": "c"}]
    _, rapport, _ = _build(noeuds=noeuds, aretes=aretes)
    assert rapport["couloirs"] == ["Service", "Usager"]


def test_un_noeud_sans_couloir_dans_un_schema_qui_en_declare_est_refuse() -> None:
    noeuds = [
        {"id": "a", "type": "debut", "libelle": "x", "couloir": "Usager"},
        {"id": "b", "type": "fin", "libelle": "y"},
    ]
    with pytest.raises(FigureError, match="appartient a quelqu'un"):
        _build(noeuds=noeuds, aretes=[{"de": "a", "vers": "b"}])


# ---------------------------------------------------------------------- defauts


def test_une_decision_a_une_seule_issue_est_signalee_sans_bloquer() -> None:
    noeuds = [
        {"id": "a", "type": "debut", "libelle": "x"},
        {"id": "d", "type": "decision", "libelle": "vraiment ?"},
        {"id": "z", "type": "fin", "libelle": "y"},
    ]
    aretes = [{"de": "a", "vers": "d"}, {"de": "d", "vers": "z", "libelle": "oui"}]
    _, _, messages = _build(noeuds=noeuds, aretes=aretes)
    assert any("sans alternative" in m for m in messages)


def test_un_noeud_inatteignable_est_nomme() -> None:
    noeuds = [
        {"id": "a", "type": "debut", "libelle": "x"},
        {"id": "z", "type": "fin", "libelle": "y"},
        {"id": "perdu", "type": "action", "libelle": "orphelin"},
    ]
    _, _, messages = _build(noeuds=noeuds, aretes=[{"de": "a", "vers": "z"}])
    assert any("perdu" in m and "inatteignables" in m for m in messages)


def test_une_impasse_est_nommee() -> None:
    noeuds = [
        {"id": "a", "type": "debut", "libelle": "x"},
        {"id": "b", "type": "action", "libelle": "sans suite"},
    ]
    _, _, messages = _build(noeuds=noeuds, aretes=[{"de": "a", "vers": "b"}])
    assert any("sans sortie" in m for m in messages)


# ------------------------------------------------------------------ la figure


def test_le_logigramme_traverse_toute_la_chaine(controller: GraphicsController) -> None:
    resultat = controller.build_flow(
        run_id="",
        figure_id="instruction",
        titre="Instruction d'une demande",
        texte_de_remplacement="Processus d'instruction, de la demande a la cloture.",
        noeuds=NOEUDS,
        aretes=ARETES,
    )
    chemins = controller._paths(resultat["run_id"], "instruction")
    assert chemins.svg.exists() and chemins.html.exists()
    svg = chemins.svg.read_text(encoding="utf-8")
    assert "Dossier complet ?" in svg
    assert "<desc>" in svg
    assert resultat["famille"] == "logigramme"


def test_le_svg_est_reproductible_a_l_octet(controller: GraphicsController) -> None:
    """La reference d'une figure est son dessin : il doit se comparer."""
    premier = controller.build_flow(
        run_id="",
        figure_id="a",
        titre="T",
        texte_de_remplacement="alt",
        noeuds=NOEUDS,
        aretes=ARETES,
    )
    controller.build_flow(
        run_id=premier["run_id"],
        figure_id="b",
        titre="T",
        texte_de_remplacement="alt",
        noeuds=NOEUDS,
        aretes=ARETES,
    )
    run_id = premier["run_id"]
    assert (
        controller._paths(run_id, "a").svg.read_bytes()
        == controller._paths(run_id, "b").svg.read_bytes()
    )


def test_la_lignee_dit_que_le_contenu_est_redige(controller: GraphicsController) -> None:
    """Honnete pour un logigramme ; ce ne le serait pas pour des nombres."""
    resultat = controller.build_flow(
        run_id="",
        figure_id="instruction",
        titre="T",
        texte_de_remplacement="alt",
        noeuds=NOEUDS,
        aretes=ARETES,
    )
    detail = controller.describe_figure(resultat["run_id"], "instruction")
    assert detail["lineage"]["sources"][0]["kind"] == "redaction"
    # Le bloc sources est grave dans le dessin : c'est la seule provenance qui
    # suit un PNG pose dans un diaporama. L'apostrophe y est echappee (`&apos;`),
    # comme tout ce qui entre dans un document XML.
    svg = controller._paths(resultat["run_id"], "instruction").svg.read_text(encoding="utf-8")
    assert "Contenu redige par l&apos;agent : logigramme" in svg
    assert "8 etapes, 9 liaisons" in svg


def test_le_texte_de_remplacement_est_obligatoire(controller: GraphicsController) -> None:
    with pytest.raises(FigureError, match="texte_de_remplacement"):
        controller.build_flow(
            run_id="",
            figure_id="x",
            titre="T",
            texte_de_remplacement="",
            noeuds=NOEUDS,
            aretes=ARETES,
        )


def test_la_famille_logigramme_est_annoncee(controller: GraphicsController) -> None:
    assert "logigramme" in AVAILABLE_FAMILIES
    assert "figure_flow" in controller.status()["available_tools"]
