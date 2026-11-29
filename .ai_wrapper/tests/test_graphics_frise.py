"""Frises chronologiques : des dates qui ne se devinent pas, un axe qui ne ment pas.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* une date hors ISO 8601 est refusee **en listant les formes acceptees** ;
* `1943` reste `1943` : la precision annuelle ne devient pas un 1er janvier ;
* l'axe `reguliere` est **proportionnel a la duree** ; quand les etiquettes se
  serrent, l'outil le dit au lieu de comprimer ;
* `par_evenement` porte sa mention **sur la figure**, parce que ce n'est plus un
  axe du temps ;
* les evenements sans source sont comptes, sans etre refuses ;
* les periodes qui se chevauchent occupent des pistes distinctes.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from aiw.config import GraphicsConfig
from aiw.controllers.graphics import AVAILABLE_FAMILIES, GraphicsController
from aiw.errors import FigureError
from aiw.graphics import timeline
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


EVENEMENTS = [
    {
        "date": "2024-01-15",
        "titre": "Lancement",
        "description": "Reunion de cadrage",
        "source": "compte-rendu du 15 janvier",
    },
    {"date": "2024-06", "titre": "Etude", "description": "Diagnostic du parc", "fin": "2024-12"},
    {"date": "2025", "titre": "Travaux", "description": "Premiere tranche"},
    {"date": "2026-03-14", "titre": "Reception", "description": "Livraison du lot 1"},
]


def _build(**extra: object) -> tuple:
    return timeline.build(
        titre=str(extra.pop("titre", "Chronologie du projet")),
        evenements_bruts=extra.pop("evenements", EVENEMENTS),
        echelle=str(extra.pop("echelle", "reguliere")),
        max_evenements=int(extra.pop("max_evenements", 200)),
    )


# ---------------------------------------------------------------------- dates


@pytest.mark.parametrize(
    ("brut", "precision", "attendue"),
    [
        ("2026", "annee", date(2026, 1, 1)),
        ("2026-03", "mois", date(2026, 3, 1)),
        ("2026-03-14", "jour", date(2026, 3, 14)),
    ],
)
def test_les_trois_formes_iso_sont_acceptees(brut: str, precision: str, attendue: date) -> None:
    valeur, lue, texte = timeline.check_date(brut, quoi="test")
    assert (valeur, lue, texte) == (attendue, precision, brut)


@pytest.mark.parametrize(
    "brut", ["03/04/2026", "14 mars 2026", "printemps 1943", "2026/03/14", "mars", ""]
)
def test_une_date_en_clair_est_refusee_avec_les_formes(brut: str) -> None:
    """`03/04` est le 3 avril ici et le 4 mars ailleurs : ca ne se devine pas."""
    with pytest.raises(FigureError) as refus:
        timeline.check_date(brut, quoi="Evenement 1")
    assert "AAAA-MM-JJ" in refus.value.message
    assert "credible" in refus.value.message


def test_une_date_impossible_est_refusee() -> None:
    with pytest.raises(FigureError, match="date impossible"):
        timeline.check_date("2026-02-31", quoi="Evenement 1")


def test_l_annee_reste_l_annee() -> None:
    """`1943` ne doit pas devenir « 1er janvier 1943 » sur la figure."""
    _, rapport, _ = _build(evenements=[{"date": "1943", "titre": "x"}])
    assert rapport["etendue"][0] == "1943"


def test_une_fin_avant_le_debut_est_refusee() -> None:
    with pytest.raises(FigureError, match="precede le debut"):
        _build(evenements=[{"date": "2026-06", "titre": "x", "fin": "2026-01"}])


def test_un_evenement_sans_titre_est_refuse() -> None:
    with pytest.raises(FigureError, match="titre"):
        _build(evenements=[{"date": "2026"}])


def test_le_plafond_d_evenements_est_oppose() -> None:
    trop = [{"date": f"20{i:02d}", "titre": f"e{i}"} for i in range(10, 30)]
    with pytest.raises(FigureError, match="plafond de 5"):
        _build(evenements=trop, max_evenements=5)


def test_les_evenements_sont_ordonnes_dans_le_temps() -> None:
    """L'ordre de saisie n'est pas l'ordre chronologique, et c'est le second qui compte."""
    melanges = [
        {"date": "2026", "titre": "dernier"},
        {"date": "2024", "titre": "premier"},
        {"date": "2025", "titre": "milieu"},
    ]
    evenements = timeline.check_evenements(melanges, max_evenements=200)
    assert [e.titre for e in evenements] == ["premier", "milieu", "dernier"]


# ---------------------------------------------------------------------- l'axe


def test_l_axe_regulier_est_proportionnel_a_la_duree() -> None:
    """Deux ans font deux fois un an, ou l'axe n'est pas un axe du temps."""
    evenements = timeline.check_evenements(
        [
            {"date": "2020", "titre": "a"},
            {"date": "2021", "titre": "b"},
            {"date": "2023", "titre": "c"},
        ],
        max_evenements=200,
    )
    timeline.placer(evenements, "reguliere")
    ecart_court = evenements[1].x - evenements[0].x
    ecart_long = evenements[2].x - evenements[1].x
    assert ecart_long == pytest.approx(ecart_court * 2, rel=0.02)


def test_par_evenement_espace_regulierement() -> None:
    evenements = timeline.check_evenements(
        [
            {"date": "2020", "titre": "a"},
            {"date": "2021", "titre": "b"},
            {"date": "2023", "titre": "c"},
        ],
        max_evenements=200,
    )
    timeline.placer(evenements, "par_evenement")
    premier = evenements[1].x - evenements[0].x
    second = evenements[2].x - evenements[1].x
    assert premier == pytest.approx(second)


def test_par_evenement_porte_sa_mention_sur_la_figure() -> None:
    """C'est le meme mensonge qu'un axe tronque : il s'ecrit sur la figure."""
    toile, rapport, avertissements = _build(echelle="par_evenement")
    dessin = "".join(toile.elements)
    assert "non proportionnel au temps" in dessin
    assert rapport["echelle"] == "par_evenement"
    assert any("n'est plus un axe du temps" in a for a in avertissements)


def test_une_echelle_inconnue_est_refusee() -> None:
    with pytest.raises(FigureError, match="Echelle de frise"):
        _build(echelle="logarithmique")


def test_des_evenements_serres_sont_signales_sans_compression() -> None:
    """L'outil le dit plutot que de comprimer : l'axe reste metrique."""
    serres = [{"date": f"2026-03-{jour:02d}", "titre": f"e{jour}"} for jour in range(1, 13)]
    serres.append({"date": "2066", "titre": "lointain"})
    _, rapport, avertissements = _build(evenements=serres)
    assert rapport["echelle"] == "reguliere"
    assert any("chevauchent" in a and "n'a pas ete comprime" in a for a in avertissements)


# --------------------------------------------------------------- disposition


def test_les_etiquettes_voisines_occupent_des_pistes_distinctes() -> None:
    """Deux etiquettes sur la meme piste se recouvriraient.

    Le cas doit etre reellement serre pour prouver quelque chose : douze
    evenements repartis sur toute la largeur ne se genent pas, et l'empilement ne
    se declencherait pas. On les groupe donc sur un mois, avec un evenement
    lointain qui etire l'axe -- c'est la situation ou la frise devient dense.
    """
    serres = [{"date": f"2026-03-{jour:02d}", "titre": f"e{jour}"} for jour in range(1, 13)]
    serres.append({"date": "2066", "titre": "lointain"})
    evenements = timeline.check_evenements(serres, max_evenements=200)
    timeline.placer(evenements, "reguliere")
    pistes = timeline.empiler(evenements)
    assert pistes > 1

    occupation: dict[tuple[bool, int], list[tuple[float, float]]] = {}
    for evenement in evenements:
        cle = (evenement.dessus, evenement.piste)
        boite = (
            evenement.x - timeline.LARGEUR_ETIQUETTE / 2,
            evenement.x + timeline.LARGEUR_ETIQUETTE / 2,
        )
        for autre in occupation.get(cle, []):
            assert boite[0] >= autre[1] or boite[1] <= autre[0], "etiquettes superposees"
        occupation.setdefault(cle, []).append(boite)


def test_une_periode_est_comptee_comme_telle() -> None:
    _, rapport, _ = _build()
    assert rapport["periodes"] == 1
    assert rapport["evenements"] == 4


# -------------------------------------------------------------------- sources


def test_les_evenements_sans_source_sont_comptes_sans_etre_refuses() -> None:
    """Une chronologie de projet interne n'a pas de bibliographie."""
    _, rapport, avertissements = _build()
    assert rapport["sans_source"] == 3
    assert any("sans source" in a and "pas un refus" in a for a in avertissements)


def test_une_frise_entierement_sourcee_ne_declenche_rien() -> None:
    sourcee = [
        {"date": "2024", "titre": "a", "source": "rapport A"},
        {"date": "2025", "titre": "b", "source": "rapport B"},
    ]
    _, rapport, avertissements = _build(evenements=sourcee)
    assert rapport["sans_source"] == 0
    assert not any("sans source" in a for a in avertissements)


# ------------------------------------------------------------------ la figure


def test_la_frise_traverse_toute_la_chaine(controller: GraphicsController) -> None:
    resultat = controller.build_timeline(
        run_id="",
        figure_id="chronologie",
        titre="Chronologie du projet",
        texte_de_remplacement="Chronologie du projet, de janvier 2024 a mars 2026.",
        evenements=EVENEMENTS,
    )
    chemins = controller._paths(resultat["run_id"], "chronologie")
    assert chemins.svg.exists() and chemins.html.exists()
    svg = chemins.svg.read_text(encoding="utf-8")
    assert "Lancement" in svg
    # La date s'affiche telle qu'elle a ete ecrite.
    assert "2024-06" in svg and "2025" in svg
    assert resultat["famille"] == "frise"


def test_les_sources_des_evenements_entrent_dans_la_lignee(
    controller: GraphicsController,
) -> None:
    resultat = controller.build_timeline(
        run_id="",
        figure_id="chronologie",
        titre="T",
        texte_de_remplacement="alt",
        evenements=EVENEMENTS,
    )
    detail = controller.describe_figure(resultat["run_id"], "chronologie")
    references = [source["reference"] for source in detail["lineage"]["sources"]]
    assert "compte-rendu du 15 janvier" in references
    assert any("sans source" in source.get("detail", "") for source in detail["lineage"]["sources"])


def test_le_svg_de_la_frise_est_reproductible(controller: GraphicsController) -> None:
    premier = controller.build_timeline(
        run_id="", figure_id="a", titre="T", texte_de_remplacement="alt", evenements=EVENEMENTS
    )
    controller.build_timeline(
        run_id=premier["run_id"],
        figure_id="b",
        titre="T",
        texte_de_remplacement="alt",
        evenements=EVENEMENTS,
    )
    run_id = premier["run_id"]
    assert (
        controller._paths(run_id, "a").svg.read_bytes()
        == controller._paths(run_id, "b").svg.read_bytes()
    )


def test_le_texte_de_remplacement_est_obligatoire(controller: GraphicsController) -> None:
    with pytest.raises(FigureError, match="texte_de_remplacement"):
        controller.build_timeline(
            run_id="", figure_id="x", titre="T", texte_de_remplacement="", evenements=EVENEMENTS
        )


def test_les_trois_familles_sont_livrees(controller: GraphicsController) -> None:
    assert set(AVAILABLE_FAMILIES) == {"graphique", "logigramme", "frise"}
    etat = controller.status()
    assert etat["families"]["livrees"] == list(AVAILABLE_FAMILIES)
    # Plus aucune famille manquante a annoncer.
    assert not any("pas encore livrees" in a for a in etat["warnings"])
