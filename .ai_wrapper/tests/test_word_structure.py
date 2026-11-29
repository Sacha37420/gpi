"""Lecture d'un document Word long : plan, ordre reel du corps, tableaux.

Ce que ces tests protegent tient en une phrase : sur un document long, **la
lecture doit dire ce qu'elle ne montre pas**. Une reponse tronquee en silence
fait conclure a l'agent qu'il a tout vu, et c'est la seule erreur de lecture qui
ne se rattrape pas.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from aiw.config import Config
from aiw.controllers.word import WordController
from aiw.errors import DocumentError
from aiw.security import WorkspaceGuard


@pytest.fixture
def word(config: Config, guard: WorkspaceGuard) -> WordController:
    return WordController(config.word, guard)


@pytest.fixture
def rapport(workspace: Path) -> str:
    """Un document ou un tableau s'intercale entre deux sections."""
    doc = Document()
    doc.add_heading("Chapitre I", 1)
    doc.add_paragraph("Introduction du premier chapitre.")
    doc.add_heading("Section I.1", 2)
    doc.add_paragraph("Contenu.")
    table = doc.add_table(rows=4, cols=3)
    for ligne in range(4):
        for colonne in range(3):
            table.cell(ligne, colonne).text = f"c{ligne}{colonne}"
    doc.add_heading("Chapitre II", 1)
    doc.add_paragraph("Conclusion.")
    doc.save(str(workspace / "rapport.docx"))
    return "rapport.docx"


@pytest.fixture
def fiche(workspace: Path) -> str:
    """Un document dont tout le contenu vit dans un tableau -- un CV, une fiche."""
    doc = Document()
    table = doc.add_table(rows=12, cols=2)
    for ligne in range(12):
        table.cell(ligne, 0).text = f"intitule {ligne}"
        table.cell(ligne, 1).text = f"valeur {ligne}"
    doc.save(str(workspace / "fiche.docx"))
    return "fiche.docx"


# ------------------------------------------------------------------------ plan


def test_le_plan_donne_les_titres_et_leur_niveau(word: WordController, rapport: str) -> None:
    plan = word.outline(rapport)["plan"]
    assert [e["titre"] for e in plan] == ["Chapitre I", "Section I.1", "Chapitre II"]
    assert [e["niveau"] for e in plan] == [1, 2, 1]


def test_le_plan_donne_les_deux_numerotations(word: WordController, rapport: str) -> None:
    """`bloc` compte les tableaux, `index_paragraphe` non : la difference compte."""
    plan = word.outline(rapport)["plan"]
    chapitre2 = plan[-1]
    assert chapitre2["bloc"] > chapitre2["index_paragraphe"], (
        "le tableau intercale doit decaler l'index de bloc, pas celui de paragraphe"
    )
    lu = word.read(rapport)["paragraphs"]
    assert lu[chapitre2["index_paragraphe"]]["text"] == "Chapitre II"


def test_un_document_sans_titre_rend_un_plan_vide_et_le_dit(
    word: WordController, fiche: str
) -> None:
    resultat = word.outline(fiche)
    assert resultat["plan"] == []
    assert any("Aucun titre" in w for w in resultat["warnings"])


def test_le_niveau_de_plan_prime_sur_le_nom_du_style(
    word: WordController, workspace: Path
) -> None:
    """Un modele d'entreprise renomme ses styles : le plan doit tenir quand meme."""
    doc = Document()
    style = doc.styles.add_style("Chapitre maison", 1)
    style.base_style = doc.styles["Normal"]
    paragraphe = doc.add_paragraph("Une rubrique", style="Chapitre maison")
    ppr = paragraphe._p.get_or_add_pPr()
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn as wqn

    niveau = OxmlElement("w:outlineLvl")
    niveau.set(wqn("w:val"), "0")
    ppr.append(niveau)
    doc.save(str(workspace / "maison.docx"))

    plan = word.outline("maison.docx")["plan"]
    assert plan and plan[0]["titre"] == "Une rubrique"
    assert plan[0]["niveau"] == 1


# ----------------------------------------------------------- corps en ordre reel


def test_le_corps_rend_les_blocs_dans_leur_ordre(word: WordController, rapport: str) -> None:
    blocs = word.read_body(rapport)["blocs"]
    types = [b["type"] for b in blocs]
    assert types.index("tableau") > types.index("paragraphe")
    tableau = next(b for b in blocs if b["type"] == "tableau")
    suivant = blocs[tableau["index"] + 1]
    assert suivant["texte"] == "Chapitre II", "le tableau precede le second chapitre"


def test_chaque_bloc_porte_l_index_attendu_par_les_outils_d_edition(
    word: WordController, rapport: str
) -> None:
    blocs = word.read_body(rapport)["blocs"]
    paragraphes = word.read(rapport)["paragraphs"]
    for bloc in blocs:
        if bloc["type"] != "paragraphe":
            continue
        assert paragraphes[bloc["index_paragraphe"]]["text"] == bloc["texte"]


def test_un_tableau_n_est_montre_que_partiellement_et_le_dit(
    word: WordController, rapport: str
) -> None:
    resultat = word.read_body(rapport, table_rows=2)
    tableau = next(b for b in resultat["blocs"] if b["type"] == "tableau")
    assert len(tableau["apercu"]) == 2
    assert tableau["lignes_non_montrees"] == 2
    assert any("word_read_table" in w for w in resultat["warnings"])


def test_la_pagination_du_corps_annonce_ce_qui_reste(word: WordController, rapport: str) -> None:
    premier = word.read_body(rapport, start=0, limit=3)
    assert premier["bloc_suivant"] == 3
    second = word.read_body(rapport, start=premier["bloc_suivant"], limit=100)
    assert second["bloc_suivant"] is None
    assert premier["total_blocs"] == second["total_blocs"]


# --------------------------------------------------------------------- tableaux


def test_un_tableau_se_lit_par_sa_propre_fenetre(word: WordController, fiche: str) -> None:
    premier = word.read_table(fiche, 0, start=0, limit=5)
    assert premier["lignes"] == 12
    assert len(premier["cellules"]) == 5
    assert premier["ligne_suivante"] == 5
    dernier = word.read_table(fiche, 0, start=10, limit=5)
    assert dernier["ligne_suivante"] is None


def test_un_index_de_tableau_hors_limites_dit_combien_il_y_en_a(
    word: WordController, rapport: str
) -> None:
    with pytest.raises(DocumentError, match="1 tableau"):
        word.read_table(rapport, 7)


def test_un_document_sans_tableau_le_dit(word: WordController, workspace: Path) -> None:
    Document().save(str(workspace / "nu.docx"))
    with pytest.raises(DocumentError, match="aucun tableau"):
        word.read_table("nu.docx", 0)


def test_les_cellules_fusionnees_sont_comptees_plutot_que_masquees(
    word: WordController, workspace: Path
) -> None:
    doc = Document()
    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2))
    table.cell(0, 0).text = "titre fusionne"
    doc.save(str(workspace / "fusion.docx"))

    resultat = word.read_table("fusion.docx", 0)
    assert any("fusion" in w for w in resultat["warnings"])


# -------------------------------------------------------------- avertissements


def test_un_document_tout_en_tableau_est_signale(word: WordController, fiche: str) -> None:
    """Sinon la lecture par index de paragraphe rendrait presque rien, sans le dire."""
    resultat = word.describe(fiche)
    assert resultat["paragraphes_dans_les_tableaux"] > resultat["statistiques"]["paragraphes"]
    assert any("cellules de tableau" in w for w in resultat["warnings"])


def test_la_lecture_plate_previent_qu_elle_ne_situe_pas_les_tableaux(
    word: WordController, rapport: str
) -> None:
    warnings = word.read(rapport)["warnings"]
    assert any("word_read_body" in w for w in warnings)


def test_la_lecture_plate_annonce_les_paragraphes_restants(
    word: WordController, rapport: str
) -> None:
    warnings = word.read(rapport, start=0, limit=2)["warnings"]
    assert any("start=2" in w for w in warnings)


def test_les_statistiques_comptent_le_contenu_des_tableaux(
    word: WordController, fiche: str
) -> None:
    stats = word.describe(fiche)["statistiques"]
    assert stats["cellules_de_tableau"] == 24
    assert stats["mots"] >= 48


def test_un_document_long_oriente_vers_le_plan(word: WordController, workspace: Path) -> None:
    doc = Document()
    for numero in range(600):
        doc.add_paragraph(f"Paragraphe {numero}.")
    doc.save(str(workspace / "long.docx"))
    warnings = word.describe("long.docx")["warnings"]
    assert any("word_outline" in w for w in warnings)
